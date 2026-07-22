"""Revert — a **re-push**, never a mutation (FR-5, spec 01 §11; issue #56).

Reverting to an older version does not rewind history and does not edit a row. It takes the
stored version's content, sends it back through the *same* publish pipeline every other write
goes through (:func:`pdpd.stores.publish.publish_pdp`), and **appends** a new version whose
``provenance`` is ``revert_of`` and whose ``revert_of_version_id`` points at what was restored.
History only ever grows; the version you reverted *from* is still there, still immutable, still
in the dropdown. That is the git-revert shape spec 01 §11 rules.

Five properties this module exists to guarantee:

* **It only restores what was live.** The target must be a ``baseline`` or a ``published``
  version (:data:`pdpd.stores.versions.LIVE_KINDS`); a ``draft`` is refused with
  :class:`RevertTargetNotLive`. This is load-bearing twice over, because revert is entitled on
  *every* tier and bills nothing: without it, reverting to a draft would be an ungated,
  unmetered way to publish brand-new copy to a live storefront — a free store publishing at
  will, and a published page with zero credit events.
* **It is the same pipeline.** Pre-read → conflict check → judge → field-scoped write →
  read-back → append. A revert therefore cannot bypass the deterministic veto, cannot skip the
  read-back, and cannot leave a half-written field set. The only thing revert supplies is a
  :class:`~pdpd.stores.publish.PublishIntent`.
* **It costs nothing.** No ``publish`` meter event is recorded — the one write path that bills
  nothing (FR-5). The intent's ``meter=False`` is what enforces it, in the commit itself.
* **It never strips media pdpd added.** Removal is always its own act (FR-5). Revert is
  content-only: the write set is the mapped *text* fields, and the intent switches media handling
  off **entirely** — a revert does not publish pending draft assets, and it does not even grey out
  a merchant-deleted one it happens to notice on the pre-read. Recording a removal is still
  changing an asset's state, and a revert may not do that as a side effect; the next publish
  reconciles it.
* **It is confirmed.** *Are you sure* is a precondition of the service, not a courtesy of the
  UI — :class:`RevertConfirmationRequired` is raised before a single adapter call, so no caller
  can revert a live storefront without an explicit act.

**The judge runs invisibly, and a failure surfaces.** Revert does not show a Preservation Report
up front — there is no analysis to do before a re-push (spec 01 §11) — but the safety judges do
run, on the stored version against *today's* page. A hard fail comes back as a
``judge_blocked`` outcome carrying its report: the revert is blocked pending the user's call,
never silently proceeded with. Note what this means for coverage: the candidate here is a
**stored** body, not a freshly fenced proposal, so it never passed through
``fence_and_mask`` — the manifest has to key every load-bearing entity in it on its own
(issue #53). That is asserted directly in this unit's tests.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.interface import PlatformAdapter
from pdpd.db.models.versions import PdpVersion
from pdpd.seams.blobstore import BlobStore
from pdpd.seams.model_gateway import ModelGateway
from pdpd.stores import publish as publish_service
from pdpd.stores import versions as version_service
from pdpd.stores.publish import PublishIntent, PublishOutcome

__all__ = [
    "ALREADY_REVERTED",
    "RevertError",
    "RevertConfirmationRequired",
    "RevertTargetError",
    "RevertTargetNotLive",
    "RevertOutcome",
    "revert_intent",
    "revert_target_for_run_version",
    "bulk_run_revert_plan",
    "revert_pdp_to_version",
]

#: A non-error outcome status: the page already carries the target content, so nothing was
#: pushed. This is what makes a bulk revert **per-item idempotent** — a resumed run that
#: re-reaches a page it already reverted reports this instead of appending a second version.
ALREADY_REVERTED = "already_reverted"


class RevertError(Exception):
    """Base class for revert precondition failures."""


class RevertConfirmationRequired(RevertError):
    """A revert attempted without the *are you sure* confirmation (spec 01 §11).

    Revert writes to a live storefront, so consent is a service-level precondition: the check
    lives here rather than only at the HTTP edge, and every caller gets it.
    """


class RevertTargetError(RevertError):
    """The target cannot be reverted to — wrong PDP, wrong store, or not a real version."""


class RevertTargetNotLive(RevertTargetError):
    """The version exists, but it was **never live on the storefront** — a draft.

    Reverting is a *return to something that was live*. A ``draft`` is a saved direction the
    merchant has not published; pushing one is not an undo, it is a first publish. Allowing it
    would make revert a second, ungated, unmetered way to publish brand-new content — which is
    both a hole in the entitlement boundary (revert is entitled on every tier while
    :data:`~pdpd.entitlements.catalog.PLATFORM_PUBLISH` is not) and a breach of *exactly one
    credit event per published page* (a revert bills nothing, by rule). So the target set is
    :data:`pdpd.stores.versions.LIVE_KINDS`, checked here in the service, where every caller —
    HTTP, bulk worker, or a future one — passes through it.
    """


@dataclass(frozen=True)
class RevertOutcome:
    """One page's revert result: the publish outcome, plus what was being restored.

    ``publish`` is ``None`` only for :data:`ALREADY_REVERTED`, where no push was attempted.
    """

    status: str
    message: str
    pdp_id: uuid.UUID
    target_version_id: uuid.UUID
    publish: PublishOutcome | None = None

    @property
    def committed(self) -> bool:
        """True when the revert appended a version — an idempotent no-op did not."""
        return self.publish is not None and self.publish.committed

    @property
    def settled(self) -> bool:
        """True when this page needs no further attention: it reverted, or it already had.

        The bulk job's per-item ledger keys on this: a settled page is never re-pushed on a
        resume, an unsettled one (a judge block, a conflict, a push failure) is reported as a
        failure and left for the user's call.
        """
        return self.committed or self.status == ALREADY_REVERTED

    def as_record(self) -> dict:
        """The JSON-safe per-page record the bulk job persists in ``job.progress``."""
        return {
            "pdp_id": str(self.pdp_id),
            "target_version_id": str(self.target_version_id),
            "status": self.status,
            "message": self.message,
            "settled": self.settled,
            "version_id": (
                str(self.publish.version.id)
                if self.publish is not None and self.publish.version is not None
                else None
            ),
        }


def revert_intent(target: PdpVersion, *, bulk_run_id: uuid.UUID | None = None) -> PublishIntent:
    """The :class:`PublishIntent` a revert of ``target`` pushes under.

    Split out so the guarantees are readable in one place *and* assertable in a unit test without
    a cluster: ``meter=False`` (costs no credits), ``touches_media=False`` (never adds, strips,
    or re-states an asset), and the destination *shape* heuristics off — a revert to a shorter
    version is the literal intent, while the merchant-edited-underneath-us check still applies.
    """
    return PublishIntent(
        provenance="revert_of",
        revert_of_version_id=target.id,
        bulk_run_id=bulk_run_id,
        meter=False,
        touches_media=False,
        shape_conflict_checks=False,
    )


def _live_version(db: DbSession, pdp_id: uuid.UUID) -> PdpVersion | None:
    """The version currently open on the temporal chain for this PDP."""
    return db.scalar(
        select(PdpVersion)
        .where(
            PdpVersion.pdp_id == pdp_id,
            PdpVersion.kind.in_(("baseline", "published")),
            PdpVersion.live_until.is_(None),
        )
        .order_by(PdpVersion.live_from.desc())
        .limit(1)
    )


def revert_pdp_to_version(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    version_id: uuid.UUID,
    user_id: uuid.UUID,
    adapter: PlatformAdapter,
    blobs: BlobStore,
    gateway: ModelGateway,
    confirmed: bool = False,
    bulk_run_id: uuid.UUID | None = None,
    pdp_id: uuid.UUID | None = None,
) -> RevertOutcome:
    """Revert one PDP to the stored version ``version_id`` by re-pushing it.

    Raises :class:`RevertConfirmationRequired` unless ``confirmed``,
    :class:`RevertTargetError` if the version is not this store's (or not the named PDP's), and
    :class:`RevertTargetNotLive` if it is a draft — a revert restores a version that was live. The
    push's own outcomes — a judge block, a your-page-changed conflict, a read-back auto-revert —
    come back *in* the :class:`RevertOutcome`, re-presented rather than raised, exactly as they
    do for a publish.

    **Idempotent by content.** If the page's live version already carries the target's content
    hash, nothing is pushed and the status is :data:`ALREADY_REVERTED`. This is what lets a
    crashed bulk run be resumed without double-pushing a page it had already finished, and it
    holds even if the job's own ledger were lost — the check is against the version store, which
    is the durable record.
    """
    if not confirmed:
        raise RevertConfirmationRequired(
            "Reverting rewrites your live page — confirm the revert before pdpd pushes it."
        )

    try:
        target = version_service.get_version(db, store_id=store_id, version_id=version_id)
    except version_service.VersionNotFoundError as exc:
        raise RevertTargetError(str(exc)) from exc
    if pdp_id is not None and target.pdp_id != pdp_id:
        raise RevertTargetError("that version belongs to another PDP")
    if target.kind not in version_service.LIVE_KINDS:
        # A draft was never on the storefront, so re-pushing it is a publish, not an undo. See
        # :class:`RevertTargetNotLive` for why this is the entitlement and metering boundary and
        # not a mere validation nicety.
        raise RevertTargetNotLive("a revert restores a version that was live; that one never was")

    # Idempotency: the live version already *is* the target content — a second push would append
    # a version identical to the one on the page, which is exactly the double-push a resumed run
    # must not do.
    live = _live_version(db, target.pdp_id)
    if live is not None and live.content_hash == target.content_hash:
        return RevertOutcome(
            status=ALREADY_REVERTED,
            message="This page already shows that version — nothing to revert.",
            pdp_id=target.pdp_id,
            target_version_id=target.id,
        )

    # The stored version's content *is* the candidate. A spilled body is pulled back inline by
    # the version store's one read path, so the pushed bytes are the stored bytes.
    candidate_fields = version_service.rehydrate_fields(target, blobs)

    outcome = publish_service.publish_pdp(
        db,
        store_id=store_id,
        pdp_id=target.pdp_id,
        user_id=user_id,
        adapter=adapter,
        blobs=blobs,
        gateway=gateway,
        candidate_fields=candidate_fields,
        intent=revert_intent(target, bulk_run_id=bulk_run_id),
    )
    return RevertOutcome(
        status=outcome.status,
        message=outcome.message,
        pdp_id=target.pdp_id,
        target_version_id=target.id,
        publish=outcome,
    )


# --- bulk-run planning -------------------------------------------------------------------------
def revert_target_for_run_version(db: DbSession, run_version: PdpVersion) -> PdpVersion | None:
    """The version a bulk run's version *replaced* — what reverting that page restores.

    A run's version opened at ``live_from = T`` and closed its predecessor at ``live_until = T``,
    so the predecessor is found by that exact instant. Falling back to "the newest live-kind
    version that opened before T" covers a page whose predecessor's closure is not the same
    instant. ``None`` means the run's version was this page's first — there is nothing behind it
    to restore, which the plan reports rather than guessing at.
    """
    exact = db.scalar(
        select(PdpVersion)
        .where(
            PdpVersion.pdp_id == run_version.pdp_id,
            PdpVersion.id != run_version.id,
            PdpVersion.kind.in_(("baseline", "published")),
            PdpVersion.live_until == run_version.live_from,
        )
        .order_by(PdpVersion.live_from.desc())
        .limit(1)
    )
    if exact is not None:
        return exact
    return db.scalar(
        select(PdpVersion)
        .where(
            PdpVersion.pdp_id == run_version.pdp_id,
            PdpVersion.id != run_version.id,
            PdpVersion.kind.in_(("baseline", "published")),
            PdpVersion.live_from < run_version.live_from,
        )
        .order_by(PdpVersion.live_from.desc())
        .limit(1)
    )


@dataclass(frozen=True)
class RevertPlanItem:
    """One page of a bulk-run revert: which PDP, and which stored version to restore."""

    pdp_id: uuid.UUID
    target_version_id: uuid.UUID | None
    run_version_id: uuid.UUID

    @property
    def revertable(self) -> bool:
        return self.target_version_id is not None


def bulk_run_revert_plan(
    db: DbSession, *, store_id: uuid.UUID, bulk_run_id: uuid.UUID
) -> list[RevertPlanItem]:
    """The full, ordered plan for reverting a bulk run — one item per page the run touched.

    Ordered by ``pdp_id`` so the plan is **stable across resumes**: the job's cursor is a position
    in this order, and a re-derived plan must put the same page at the same place or a resume
    could skip one. A page whose run version had no predecessor comes back with
    ``target_version_id=None`` and is reported as unrevertable rather than silently dropped.

    ``bulk_run_id`` is a first-class column precisely so a run is one revertable unit (ADR 0002);
    this is the query that cashes that in.
    """
    run_versions = list(
        db.scalars(
            select(PdpVersion)
            .where(PdpVersion.store_id == store_id, PdpVersion.bulk_run_id == bulk_run_id)
            .order_by(PdpVersion.pdp_id, PdpVersion.live_from.desc())
        )
    )
    plan: list[RevertPlanItem] = []
    seen: set[uuid.UUID] = set()
    for version in run_versions:
        # One item per page: if a run somehow wrote a page twice, the newest is what to undo.
        if version.pdp_id in seen:
            continue
        seen.add(version.pdp_id)
        target = revert_target_for_run_version(db, version)
        plan.append(
            RevertPlanItem(
                pdp_id=version.pdp_id,
                target_version_id=target.id if target is not None else None,
                run_version_id=version.id,
            )
        )
    plan.sort(key=lambda i: str(i.pdp_id))
    return plan
