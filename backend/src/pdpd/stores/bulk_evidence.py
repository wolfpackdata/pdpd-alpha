"""The evidence gate — fan-out is gated on a published, hand-verified exemplar (spec 01 §12.3).

The rule bulk exists under: **one representative PDP goes all the way to the live site and is
verified by the user by hand before anything fans out.** A bulk run therefore starts in
``pending_evidence`` and leaves it only through :func:`approve_evidence`, which requires all three
of the evidence triple:

1. an **exemplar published version** — a ``pdp_version`` of this store with ``kind='published'``
   that is *currently live* (``live_until IS NULL``): evidence is a page a human can go look at,
   not a draft and not a version that has since been superseded;
2. the **user's explicit approval** — a real user id, recorded;
3. a **verified-at timestamp** — when the human said they had looked.

The gate is enforced in three places, deliberately redundant:

* here, in :func:`assert_fan_out_allowed`, which every path toward pages must call;
* in :func:`begin_fan_out`, the **single chokepoint** that moves a run to ``running`` — there is no
  other way to set that state in the codebase;
* in the database, by ``ck_bulk_run_evidence_gate``: any state but ``pending_evidence`` requires the
  triple, so a route that forgot the gate, a future worker, or a hand-written ``UPDATE`` all fail.

**Staleness (spec 01 §12 failure modes).** Evidence is a claim about a page at a moment. If the
exemplar page has changed since it was verified — a newer published version is live, or the live
version's content hash differs from the one that was verified — the evidence no longer describes
what is live, and :func:`assert_fan_out_allowed` refuses with :class:`EvidenceStale` until the user
re-verifies. That comparison is measured against the recorded ``evidence_content_hash``; pdpd does
not assume freshness it has not checked.

**Re-verification is the other half of staleness, and it is a real path.** A refusal the user cannot
satisfy would brick the run, so :func:`approve_evidence` also accepts a run that has already left
``pending_evidence`` — but *only* when pdpd has measured its evidence as stale, and only from a
fan-out state (a ``done`` or ``stopped_at_cap`` run is finished; re-verifying it does not restart
it). Re-verification rewrites the whole triple against the page **as it stands now** and leaves the
run in the state it was already in: a stale ``running`` run resumes running, it does not rewind to
``approved``. A run whose evidence is current has nothing to re-verify and is refused, and a
re-verification must name a version **of the page that was already verified** — so this is not a
back door for swapping the exemplar mid-run. Both halves of that are load-bearing: the exemplar is
the audit record of the human sign-off the fan-out meters from, and it is also the anchor the
bucket order was derived against, so a run that changed pages mid-flight would be describing itself
with a page nobody signed off on.

**Evidence is not the only approval.** The exemplar is a sign-off on a *page*; the run's
``approved_snapshot`` is the sign-off on a *set*. :func:`begin_fan_out` checks both, because a
selection rule that has since grown covers pages the hand-verified page says nothing about.

**And the plan is part of the record, not a derived convenience.** What a fan-out walks is the
persisted ``bulk_bucket_member`` rows, not a fresh resolution of the rule, so a scope check that
only compares the rule's re-resolution against the approval leaves the actual target set
unchecked: a page that drifted into the selection long enough to be derived into the plan, and
then back out, would be published to with the gate quiet. :func:`begin_fan_out` therefore also
asserts the persisted plan against the approved scope
(:func:`pdpd.stores.bulk_setup.assert_plan_within_scope`).
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.bulk import (
    APPROVED,
    DONE,
    PAUSED_BETWEEN_BUCKETS,
    PENDING_EVIDENCE,
    RUNNING,
    STOPPED_AT_CAP,
    BulkRun,
)
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.versions import PdpVersion
from pdpd.stores.bulk_setup import (
    approved_scope,
    assert_exemplar_in_scope,
    assert_plan_exists,
    assert_plan_within_scope,
    assert_scope_confirmed,
)

__all__ = [
    "PENDING_EVIDENCE",
    "APPROVED",
    "RUNNING",
    "PAUSED_BETWEEN_BUCKETS",
    "STOPPED_AT_CAP",
    "DONE",
    "FAN_OUT_STATES",
    "EVIDENCE_MISSING",
    "EVIDENCE_NO_LIVE_VERSION",
    "EVIDENCE_CHANGED",
    "RUN_NOT_RUNNABLE",
    "EvidenceGateError",
    "EvidenceStale",
    "EvidenceStatus",
    "approve_evidence",
    "evidence_status",
    "exemplar_candidates",
    "ExemplarCandidate",
    "assert_fan_out_allowed",
    "begin_fan_out",
]

#: The states from which a run may touch pages. ``pending_evidence`` is not one of them, and
#: neither is ``done`` or ``stopped_at_cap`` (a stopped remainder becomes a saved bulk action).
FAN_OUT_STATES = (APPROVED, RUNNING, PAUSED_BETWEEN_BUCKETS)


#: Machine-readable refusal codes.
#:
#: A refusal crosses the wire twice: as a **message**, which is written for a developer reading a
#: log and is full of pdpd's own machinery words (*exemplar*, *fan out*), and as a **code**, which
#: is what a merchant-facing surface renders from — in its own vocabulary, and with the numbers it
#: already holds. Before these existed the SPA rendered the message verbatim, so the one sentence a
#: blocked merchant was given named objects and actions the interface does not have. The code is the
#: contract; the message is not.
EVIDENCE_MISSING = "evidence_missing"
EVIDENCE_NO_LIVE_VERSION = "evidence_no_live_version"
EVIDENCE_CHANGED = "evidence_changed"
RUN_NOT_RUNNABLE = "run_not_runnable"


class EvidenceGateError(RuntimeError):
    """The gate refused: no exemplar, no approval, or the run is not in a runnable state.

    Carries a :attr:`code` — the stable, renderable name of *which* refusal this is. The message
    stays free to be as technical as a log needs.
    """

    #: Overridden per raise site; this is the "some gate refused" fallback.
    code: str = "evidence_gate"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code


class EvidenceStale(EvidenceGateError):
    """The evidence page has changed since it was verified — re-verify before fan-out."""

    code = EVIDENCE_CHANGED


@dataclass(frozen=True)
class EvidenceStatus:
    """A measured statement about a run's evidence — every field read, none assumed."""

    complete: bool
    stale: bool
    exemplar_version_id: uuid.UUID | None
    exemplar_pdp_id: uuid.UUID | None
    verified_at: dt.datetime | None
    approved_by: uuid.UUID | None
    #: The version currently live on the exemplar page, if any — the staleness comparison's right
    #: side. ``None`` when the page has no live published version at all.
    live_version_id: uuid.UUID | None
    reason: str | None
    #: Which refusal ``reason`` is, as a stable name a surface can render its own sentence from.
    #: ``None`` exactly when ``reason`` is.
    reason_code: str | None = None


def _live_published_version(db: DbSession, *, pdp_id: uuid.UUID) -> PdpVersion | None:
    """The published version currently live on a page (``live_until IS NULL``), if any."""
    return db.execute(
        select(PdpVersion)
        .where(
            PdpVersion.pdp_id == pdp_id,
            PdpVersion.kind == "published",
            PdpVersion.live_until.is_(None),
        )
        .order_by(PdpVersion.live_from.desc())
        .limit(1)
    ).scalar_one_or_none()


def approve_evidence(
    db: DbSession,
    *,
    run: BulkRun,
    exemplar_version_id: uuid.UUID,
    approved_by: uuid.UUID,
    verified_at: dt.datetime | None = None,
) -> BulkRun:
    """Record the evidence triple — ``pending_evidence`` → ``approved``, or a re-verification.

    This is the **only** function that fills the triple. It validates the exemplar rather than
    trusting the caller: same store, ``kind='published'``, and currently live — the three things
    that make the version a page a human could have gone and looked at.

    Two callers are legitimate. A run in ``pending_evidence`` is being verified for the first time
    and moves to ``approved``. A run already past the gate whose evidence pdpd has **measured** as
    stale is being *re*-verified: the triple is rewritten against what is live now, on **the same
    page**, and the run keeps its current state. Anything else — a run whose evidence is still
    current, one that names a different page, or one that has finished
    (``done``/``stopped_at_cap``) — is refused.
    """
    re_verifying = run.state != PENDING_EVIDENCE
    if re_verifying:
        if run.state not in FAN_OUT_STATES:
            raise EvidenceGateError(
                f"a run in state {run.state!r} does not take evidence: it is finished, and "
                "re-verifying it would not restart it"
            )
        if not evidence_status(db, run=run).stale:
            raise EvidenceGateError(
                f"this run is {run.state!r} and its evidence still describes the live page — "
                "there is nothing to re-verify"
            )
    version = db.get(PdpVersion, exemplar_version_id)
    if version is None or version.store_id != run.store_id:
        raise EvidenceGateError("exemplar version not found in this store")
    if version.kind != "published":
        raise EvidenceGateError(
            "the exemplar must be a published version — the evidence gate wants a page that went "
            "to the live site, not a draft"
        )
    if version.live_until is not None:
        raise EvidenceGateError(
            "that exemplar version is no longer live — verify the page as it stands now"
        )
    if re_verifying and version.pdp_id != run.exemplar_pdp_id:
        raise EvidenceGateError(
            "re-verification is for the page you already verified — this version is on a "
            "different page; to change the exemplar, open a new run"
        )
    # The evidence must be a page **this run will publish to**. An exemplar outside the run's
    # approved set proves the transformation somewhere else: the buckets' default order is measured
    # against its template, and the human's "I looked at it and it's fine" is about a page the run
    # would never touch. Refused here, at the moment the evidence is supplied, because that is
    # where the user can just pick another page.
    if version.pdp_id not in set(approved_scope(run)):
        raise EvidenceGateError(
            "that page is not in this run's selection — the evidence has to be one of the pages "
            "the run will publish to. Publish and verify a page inside the selection, or change "
            "the selection so this page is in it."
        )

    run.exemplar_version_id = version.id
    run.exemplar_pdp_id = version.pdp_id
    run.evidence_content_hash = version.content_hash
    run.approved_by = approved_by
    run.verified_at = verified_at or dt.datetime.now(dt.UTC)
    if run.state == PENDING_EVIDENCE:
        run.state = APPROVED
    db.flush()
    return run


@dataclass(frozen=True)
class ExemplarCandidate:
    """A page this run's gate would accept as the checked page, and how to recognise it."""

    version_id: uuid.UUID
    pdp_id: uuid.UUID
    title: str | None
    url: str | None
    #: When this version went live — the merchant's cue for *which* of their pages this is.
    published_at: dt.datetime


def exemplar_candidates(
    db: DbSession, *, run: BulkRun, limit: int = 50
) -> tuple[ExemplarCandidate, ...]:
    """The versions :func:`approve_evidence` would accept for this run, newest first.

    The gate takes a version that is of this store, ``kind='published'``, currently live, and on a
    page **inside the run's approved scope**. Those are exactly the four conditions below, read
    from the same rows the gate reads — so this list cannot offer a page the gate would then
    refuse, and it cannot hide one the gate would take.

    An **empty result is a fact about the store**, not an error: it means pdpd has published
    nothing that is still live on any page in this selection, so the merchant has to go publish one
    before the gate can be satisfied. A run that is re-verifying is narrower still — the gate only
    takes another version of the page already verified — so that case is filtered to that page.
    """
    scope = approved_scope(run)
    if not scope:
        return ()
    pdp_ids: tuple[uuid.UUID, ...] = scope
    if run.state != PENDING_EVIDENCE and run.exemplar_pdp_id is not None:
        pdp_ids = (run.exemplar_pdp_id,) if run.exemplar_pdp_id in set(scope) else ()
        if not pdp_ids:
            return ()
    rows = db.execute(
        select(PdpVersion, Pdp.title, Pdp.url)
        .join(Pdp, Pdp.id == PdpVersion.pdp_id)
        .where(
            PdpVersion.store_id == run.store_id,
            PdpVersion.kind == "published",
            PdpVersion.live_until.is_(None),
            PdpVersion.pdp_id.in_(pdp_ids),
        )
        .order_by(PdpVersion.live_from.desc(), PdpVersion.id)
        .limit(limit)
    ).all()
    return tuple(
        ExemplarCandidate(
            version_id=version.id,
            pdp_id=version.pdp_id,
            title=title,
            url=url,
            published_at=version.live_from,
        )
        for version, title, url in rows
    )


def evidence_status(db: DbSession, *, run: BulkRun) -> EvidenceStatus:
    """Whether this run's evidence is complete and still describes the live exemplar page."""
    complete = (
        run.exemplar_version_id is not None
        and run.approved_by is not None
        and run.verified_at is not None
    )
    if not complete:
        return EvidenceStatus(
            complete=False,
            stale=False,
            exemplar_version_id=run.exemplar_version_id,
            exemplar_pdp_id=run.exemplar_pdp_id,
            verified_at=run.verified_at,
            approved_by=run.approved_by,
            live_version_id=None,
            reason=(
                "this run has no verified exemplar: one representative page must be published to "
                "the live site and verified by hand before anything fans out"
            ),
            reason_code=EVIDENCE_MISSING,
        )

    live = (
        _live_published_version(db, pdp_id=run.exemplar_pdp_id)
        if run.exemplar_pdp_id is not None
        else None
    )
    live_id = live.id if live is not None else None
    stale = False
    reason: str | None = None
    reason_code: str | None = None
    if live is None:
        stale = True
        reason = (
            "the evidence page has no live published version any more — re-publish and re-verify "
            "before fanning out"
        )
        reason_code = EVIDENCE_NO_LIVE_VERSION
    elif live.id != run.exemplar_version_id or live.content_hash != run.evidence_content_hash:
        stale = True
        reason = (
            "the evidence page has changed since it was verified — look at it again and re-verify "
            "before fanning out"
        )
        reason_code = EVIDENCE_CHANGED
    return EvidenceStatus(
        complete=True,
        stale=stale,
        exemplar_version_id=run.exemplar_version_id,
        exemplar_pdp_id=run.exemplar_pdp_id,
        verified_at=run.verified_at,
        approved_by=run.approved_by,
        live_version_id=live_id,
        reason=reason,
        reason_code=reason_code,
    )


def assert_fan_out_allowed(db: DbSession, *, run: BulkRun) -> EvidenceStatus:
    """Raise unless this run may touch pages. **Every path toward a page calls this.**

    Refuses on three grounds, each with its own message: the run is not in a fan-out state, the
    evidence triple is incomplete, or the evidence has gone stale.
    """
    status = evidence_status(db, run=run)
    if not status.complete:
        raise EvidenceGateError(
            status.reason or "the evidence gate is not satisfied",
            code=status.reason_code or EVIDENCE_MISSING,
        )
    if run.state not in FAN_OUT_STATES:
        raise EvidenceGateError(
            f"a run in state {run.state!r} does not fan out "
            f"(runnable states: {', '.join(FAN_OUT_STATES)})",
            code=RUN_NOT_RUNNABLE,
        )
    if status.stale:
        raise EvidenceStale(
            status.reason or "the evidence page has changed since verification",
            code=status.reason_code or EVIDENCE_CHANGED,
        )
    return status


def begin_fan_out(db: DbSession, *, run: BulkRun) -> BulkRun:
    """The single chokepoint into ``running`` — gates first, state second.

    Nothing else in the codebase sets ``bulk_run.state = 'running'``; the fan-out worker (next
    unit) starts here, so "no path may fan out without evidence" is one function, not a habit.

    Three things are approved before a run touches pages, and all three are checked here: the
    **evidence** (a hand-verified exemplar that still describes the live page **and is one of the
    pages this run covers**), the **scope** (the run's re-resolved target set is still inside what
    the human signed off on — see :func:`pdpd.stores.bulk_setup.assert_scope_confirmed`), and the
    **plan** (the persisted ``bulk_bucket_member`` rows the fan-out will actually walk — see
    :func:`pdpd.stores.bulk_setup.assert_plan_within_scope`). Approving a page says nothing about a
    set that has grown since, and a re-resolution that has settled back says nothing about a plan
    written while it had not.

    **And there must be a plan** (:func:`pdpd.stores.bulk_setup.assert_plan_exists`, issue #81).
    Unit 1 left that question open, which let a run whose scope had been re-confirmed — the plan
    is dropped with the old set — start ``running`` with zero buckets and then never be plannable,
    because the plan lock closes at ``running``. Start refuses instead, and the refusal is
    satisfiable: the run has not started, so its buckets can still be derived and ordered.
    """
    assert_fan_out_allowed(db, run=run)
    assert_exemplar_in_scope(db, run=run)
    resolution = assert_scope_confirmed(db, run=run)
    assert_plan_exists(db, run=run)
    assert_plan_within_scope(db, run=run, resolution=resolution)
    if run.state == APPROVED:
        run.started_at = run.started_at or dt.datetime.now(dt.UTC)
    run.state = RUNNING
    db.flush()
    return run
