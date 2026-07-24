"""Bulk setup — target selection, the always-present autosave, and run-time re-resolution.

Spec 01 §12.1–12.2, spec 03 §4 (issue #75). Three things live here:

* **The selection rule** — whole catalog | collection | URL pattern | title pattern — and its
  resolution against the store's ``pdp`` index. Resolution is always a *measurement*: it reads the
  rows that exist right now and returns their ids. It never estimates, never extrapolates from a
  snapshot, and never answers a rule it cannot actually evaluate (see ``collection`` below).

* **The autosave** — the setup auto-saves as it is built, so there is always a *last bulk action
  setup*, and there is **exactly one** ``autosave`` row per store/user. That uniqueness is a
  partial unique index in the database; :func:`autosave_setup` upserts onto it, so concurrent
  saves converge on one row instead of racing two into existence.

* **Re-resolution at run time** — a saved bulk action is *an intention, not a work order*. The
  saved ``resolved_snapshot`` is what the rule matched when it was saved;
  :func:`resolve_at_run_time` re-runs the rule and reports the difference. A run fans out over
  the re-resolution, never the snapshot: a catalog that grew by 400 products since the save must
  not be published to a 400-product-old list, and a catalog that lost products must not be
  published to ghosts.

* **The run owns the scope it was approved against.** Re-resolution is only honest if there is a
  fixed thing to re-resolve *against*. :func:`create_run` therefore copies the rule and a freshly
  measured page-id list **onto the run** (and freezes the autosave into its own ``run_snapshot``
  record, because the autosave row is upserted on every keystroke of the setup). The run never
  reads scope out of ``saved_bulk_action`` again, so editing a saved action cannot move an open
  run's target set, and the added/removed diff is a diff against what a human actually approved.
  :func:`assert_scope_confirmed` refuses fan-out when the re-resolution contains a page that
  approval never covered; :func:`confirm_run_scope` is how the user signs off on the new set.

* **The bucket plan is part of that approved record, not a derived convenience.** What a fan-out
  walks is the persisted ``bulk_bucket_member`` rows, which are written once at derivation and then
  locked — so re-resolving the *rule* at start time says nothing about the *plan*. Two guards make
  the promise above ("must not be published to ghosts") true rather than nearly true:
  :func:`scope_for_planning` derives only over ``approved_scope ∩ re-resolution``, so an unapproved
  page cannot enter a plan even while it is transiently selected; and
  :func:`assert_plan_within_scope` re-checks the persisted rows at fan-out. Subset, never equality
  — a plan smaller than the approval is inside the sign-off and is not blocked. And a run must
  **have** a plan to start at all (:func:`assert_plan_exists`, issue #81): without one it would go
  ``running`` with nothing to walk and, because the plan locks at ``running``, could never be
  planned again.

* **The evidence page is one of the pages the run covers.** An exemplar outside the approved set
  proves the treatment somewhere the run will never go, and the bucket order is measured against
  its template — so :func:`assert_exemplar_in_scope` refuses at fan-out, the evidence gate refuses
  it at the moment it is supplied, and :func:`confirm_run_scope` refuses a confirmation that would
  drop it out.

**The exemplar is a reference, never a copy.** ``exemplar_version_id`` is a foreign key into the
append-only ``pdp_version``; nothing here copies version content, so the saved action can neither
drift from nor outlive the evidence it names.

**``collection`` and honesty.** Ingest now enumerates the store's collections into
``catalog_dimensions.taxonomy['collections']`` (issue #80), so a collection rule can name a
collection pdpd has actually measured. Resolving *which pages* belong to it still needs a
membership read, which the caller supplies as ``collection_members`` (the adapter-backed lookup):
absent it — or for a collection not in the measured taxonomy — resolution **refuses** with
:class:`SelectionRuleUnresolvable` rather than returning an empty set (a fabricated *zero* dressed
as a measurement). The same code path resolves it for real once the membership read is passed in.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.bulk import (
    APPROVED,
    PENDING_EVIDENCE,
    BulkBucket,
    BulkBucketMember,
    BulkRun,
    SavedBulkAction,
)
from pdpd.db.models.catalog import CatalogDimensions, Pdp
from pdpd.db.models.versions import PdpVersion

__all__ = [
    "CATALOG",
    "COLLECTION",
    "URL_PATTERN",
    "TITLE_PATTERN",
    "SELECTION_KINDS",
    "AUTOSAVE",
    "NAMED",
    "RUN_SNAPSHOT",
    "USER_SAVED_STATUSES",
    "SelectionRule",
    "SelectionRuleInvalid",
    "SelectionRuleUnresolvable",
    "SavedActionError",
    "ScopeChanged",
    "resolve_selection",
    "autosave_setup",
    "get_autosave",
    "promote_to_named",
    "list_saved_actions",
    "delete_saved_action",
    "save_remainder_action",
    "Resolution",
    "resolve_at_run_time",
    "ResolutionSummary",
    "summarize_at_run_time",
    "create_run",
    "run_rule",
    "approved_scope",
    "resolve_run_scope",
    "summarize_run_scope",
    "assert_scope_confirmed",
    "confirm_run_scope",
    "SCOPE_CONFIRMABLE_STATES",
    "PlanOutOfScope",
    "PlanMissing",
    "ExemplarOutOfScope",
    "SELECTION_UNRESOLVABLE",
    "SCOPE_GREW",
    "PLAN_COVERS_UNAPPROVED",
    "PLAN_STALE",
    "PLAN_ABSENT",
    "CHECKED_PAGE_OUT_OF_SCOPE",
    "scope_for_planning",
    "planned_scope",
    "assert_plan_within_scope",
    "assert_plan_exists",
    "assert_exemplar_in_scope",
]

CATALOG = "catalog"
COLLECTION = "collection"
URL_PATTERN = "url_pattern"
TITLE_PATTERN = "title_pattern"
SELECTION_KINDS = (CATALOG, COLLECTION, URL_PATTERN, TITLE_PATTERN)

AUTOSAVE = "autosave"
NAMED = "named"
#: The frozen copy a run is opened against — see :func:`create_run`. Not a thing the user saves,
#: and never listed on the saved-actions surface.
RUN_SNAPSHOT = "run_snapshot"
#: The statuses that are somebody's *saved setup* — what the saved-actions list is about.
USER_SAVED_STATUSES = (AUTOSAVE, NAMED)

#: The run states in which the approved scope may still be re-confirmed: before anything has
#: touched a page. Past them the scope is the record of work in flight.
SCOPE_CONFIRMABLE_STATES = (PENDING_EVIDENCE, APPROVED)


class SelectionRuleInvalid(ValueError):
    """The rule is malformed — an unknown kind, or a kind missing its parameter."""


#: Machine-readable refusal codes — the contract a merchant-facing surface renders from.
#:
#: The exception *messages* below are written for a log: they say "exemplar", "fan out", "bucket",
#: because that is what the code calls those things. A surface that renders the message verbatim
#: therefore hands a merchant pdpd's machinery vocabulary, and names objects the interface does not
#: have. The code says *which* refusal this is and nothing about how to word it; the wording belongs
#: to whoever is doing the talking.
SELECTION_UNRESOLVABLE = "selection_unresolvable"
SCOPE_GREW = "scope_grew"
PLAN_COVERS_UNAPPROVED = "plan_covers_unapproved_pages"
PLAN_STALE = "plan_stale"
PLAN_ABSENT = "plan_absent"
CHECKED_PAGE_OUT_OF_SCOPE = "checked_page_out_of_scope"


class SelectionRuleUnresolvable(RuntimeError):
    """pdpd cannot evaluate this rule against data it has measured.

    Raised rather than returning an empty set: an unmeasurable selection is a *reason*, never a
    zero (a fabricated count is the same defect as a fabricated 0%).
    """

    code = SELECTION_UNRESOLVABLE


class SavedActionError(RuntimeError):
    """A saved-bulk-action operation the setup rules forbid."""


class ScopeChanged(RuntimeError):
    """The rule now resolves to pages the run's approved scope never covered.

    Raised rather than quietly widening: the human signed off on a *set*, and a different set
    needs a fresh look. Satisfiable — :func:`confirm_run_scope` is the re-confirmation.

    :attr:`code` names which refusal this is; subclasses override it. It is what the API reports
    beside the message, and what a surface writes its own sentence from.
    """

    code: str = SCOPE_GREW

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code


class PlanOutOfScope(ScopeChanged):
    """The **persisted bucket plan** covers a page the run's approved scope does not.

    A subclass of :class:`ScopeChanged` because it is the same class of refusal — pdpd will not
    touch a page on the strength of an approval given for a different set — but it is about the
    other half of the record: what the *plan* says, not what the *rule* re-resolves to. The plan is
    what a fan-out actually walks, so it is the set that has to be inside the sign-off.
    Satisfiable — re-deriving the buckets is the fresh plan (see
    :func:`assert_plan_within_scope`).
    """

    code = PLAN_COVERS_UNAPPROVED


class PlanMissing(ScopeChanged):
    """The run has **no** bucket plan, so there is nothing for a fan-out to walk (issue #81).

    Unit 1 left "must a run have a plan?" open, and the open question had a reachable cost: a run
    whose scope was re-confirmed loses its plan (the buckets described the old set), and starting
    it then produced a ``running`` run with zero ``bulk_bucket_member`` rows — unplannable, because
    the plan lock closes at ``running``, and therefore unable ever to publish anything.

    **The answer is yes: a run must have a plan before it starts, and Start refuses without one.**
    The alternative — deriving the plan implicitly at Start — was rejected because bucket *order*
    is the user's one decision about the plan (spec 01 §12.5: pdpd defines the buckets, the user
    orders them), and a plan derived by the Start click would be published in pdpd's default order
    without the human ever seeing it. Refusing keeps the staged rollout something a person agreed
    to bucket by bucket.

    Satisfiable, always: a run that has not started is in a plannable state, so ``POST
    …/buckets`` derives the plan the refusal asks for. That is the same door #81 requires the
    refusal to point at.
    """

    code = PLAN_ABSENT


class ExemplarOutOfScope(ScopeChanged):
    """The hand-verified evidence page is not one of the pages this run's scope covers.

    The evidence gate's whole claim is *"this transformation worked on a page from this set, live,
    and a human looked at it"*. An exemplar outside the selection weakens that to "it worked on
    some page", and the buckets' default order — rising uncertainty measured against the
    exemplar's template — is then anchored to a page the run will never touch. Satisfiable: verify
    a page inside the selection, or widen/confirm the scope so the verified page is in it.
    """

    code = CHECKED_PAGE_OUT_OF_SCOPE


@dataclass(frozen=True)
class SelectionRule:
    """A bulk target selection (spec 01 §12.1) — the thing that survives a save and re-resolves."""

    kind: str
    value: str | None = None

    def __post_init__(self) -> None:
        if self.kind not in SELECTION_KINDS:
            raise SelectionRuleInvalid(
                f"unknown selection kind {self.kind!r}; expected one of {SELECTION_KINDS}"
            )
        if self.kind == CATALOG:
            return
        if self.value is None or not self.value.strip():
            raise SelectionRuleInvalid(f"selection kind {self.kind!r} requires a value")

    # --- persistence shape ---------------------------------------------------------------
    @property
    def params(self) -> dict:
        return {} if self.kind == CATALOG else {"value": self.value}

    @classmethod
    def from_row(cls, row: SavedBulkAction | BulkRun) -> SelectionRule:
        """The rule a row carries — a saved action's, or **a run's own copy** of one."""
        params = row.selection_rule_params or {}
        return cls(kind=row.selection_rule_kind, value=params.get("value"))


def _like_pattern(value: str) -> str:
    """Translate a user glob (``*``/``?``) into a SQL ``LIKE`` pattern, escaping the rest.

    A bare substring (no wildcard) is treated as *contains* — the pattern shapes a merchant types
    are ``/collections/sale/*`` and ``winter``, and both must mean what they look like.
    """
    escaped = re.sub(r"([%_\\])", r"\\\1", value)
    if "*" in value or "?" in value:
        return escaped.replace("*", "%").replace("?", "_")
    return f"%{escaped}%"


def resolve_selection(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    rule: SelectionRule,
    collection_members: Callable[[str], Iterable[uuid.UUID]] | None = None,
) -> tuple[uuid.UUID, ...]:
    """The PDP ids the rule matches **right now**, store-scoped and ordered deterministically.

    Every kind but ``collection`` is answered by the ``pdp`` identifier index — the same index the
    omnibox rides — so resolution is an index scan over measured rows. ``collection`` is answered
    only when the store's catalog dimensions actually enumerate collections *and* the caller
    supplies the membership read; otherwise it raises (see the module docstring).
    """
    if rule.kind == COLLECTION:
        return _resolve_collection(
            db, store_id=store_id, value=rule.value or "", collection_members=collection_members
        )
    stmt = _selection_where(select(Pdp.id), store_id=store_id, rule=rule).order_by(Pdp.id)
    return tuple(db.execute(stmt).scalars().all())


def _selection_where(stmt, *, store_id: uuid.UUID, rule: SelectionRule):
    """Apply the rule's predicate to a store-scoped ``pdp`` query — the one place it is written.

    Shared by the id-list resolution and the counting summary so the two can never disagree about
    what the rule means. ``collection`` is not expressible here (its membership lives outside the
    index) and is handled by :func:`_resolve_collection`.
    """
    stmt = stmt.where(Pdp.store_id == store_id)
    if rule.kind == CATALOG:
        return stmt
    if rule.kind == URL_PATTERN:
        return stmt.where(Pdp.url.ilike(_like_pattern(rule.value or ""), escape="\\"))
    if rule.kind == TITLE_PATTERN:
        return stmt.where(Pdp.title.ilike(_like_pattern(rule.value or ""), escape="\\"))
    # pragma: no cover — SelectionRule validates the kind at construction
    raise SelectionRuleInvalid(rule.kind)


def _resolve_collection(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    value: str,
    collection_members: Callable[[str], Iterable[uuid.UUID]] | None,
) -> tuple[uuid.UUID, ...]:
    dims = db.execute(
        select(CatalogDimensions).where(CatalogDimensions.store_id == store_id)
    ).scalar_one_or_none()
    known = list((dims.taxonomy or {}).get("collections") or []) if dims is not None else []
    if not known:
        raise SelectionRuleUnresolvable(
            "pdpd has not measured this store's collection membership — the catalog dimensions "
            "enumerate no collections, so a collection rule cannot be resolved. Re-learn the "
            "catalog dimensions, or select by URL or title pattern."
        )
    if value not in known:
        raise SelectionRuleUnresolvable(
            f"{value!r} is not a collection pdpd has measured on this store"
        )
    if collection_members is None:
        raise SelectionRuleUnresolvable(
            "collection membership is not available on this connection — pdpd will not guess "
            "which pages belong to a collection"
        )
    members = {m for m in collection_members(value)}
    if not members:
        return ()
    stmt = select(Pdp.id).where(Pdp.store_id == store_id, Pdp.id.in_(members)).order_by(Pdp.id)
    return tuple(db.execute(stmt).scalars().all())


def _snapshot(pdp_ids: Sequence[uuid.UUID], *, at: dt.datetime | None = None) -> dict:
    at = at or dt.datetime.now(dt.UTC)
    return {
        "pdp_ids": [str(p) for p in pdp_ids],
        "size": len(pdp_ids),
        "resolved_at": at.isoformat(),
    }


def _assert_exemplar(
    db: DbSession, *, store_id: uuid.UUID, exemplar_version_id: uuid.UUID | None
) -> PdpVersion | None:
    """The exemplar must be a *published* version of this store — the only evidence that counts."""
    if exemplar_version_id is None:
        return None
    version = db.get(PdpVersion, exemplar_version_id)
    if version is None or version.store_id != store_id:
        raise SavedActionError("exemplar version not found in this store")
    if version.kind != "published":
        raise SavedActionError(
            "the exemplar must be a published version — evidence is a page that went to the live "
            "site, never a draft"
        )
    return version


# --- the always-present autosave -------------------------------------------------------------
def autosave_setup(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    user_id: uuid.UUID,
    rule: SelectionRule,
    exemplar_version_id: uuid.UUID | None = None,
    cost_estimate: dict | None = None,
    collection_members: Callable[[str], Iterable[uuid.UUID]] | None = None,
) -> SavedBulkAction:
    """Upsert *the* autosave row for this store/user — the setup as it is being built.

    Resolves the rule so the snapshot is a measurement taken at save time, then upserts onto the
    partial unique index, which is what makes "there is always exactly one autosave" true under
    concurrency rather than merely usual. Does not commit — the caller owns the transaction.
    """
    _assert_exemplar(db, store_id=store_id, exemplar_version_id=exemplar_version_id)
    pdp_ids = resolve_selection(
        db, store_id=store_id, rule=rule, collection_members=collection_members
    )
    now = dt.datetime.now(dt.UTC)
    values = {
        "store_id": store_id,
        "created_by": user_id,
        "status": AUTOSAVE,
        "label": None,
        "exemplar_version_id": exemplar_version_id,
        "selection_rule_kind": rule.kind,
        "selection_rule_params": rule.params,
        "resolved_snapshot": _snapshot(pdp_ids, at=now),
        "cost_estimate_at_save": cost_estimate,
        "saved_at": now,
    }
    stmt = (
        pg_insert(SavedBulkAction)
        .values(**values)
        .on_conflict_do_update(
            index_elements=[SavedBulkAction.store_id, SavedBulkAction.created_by],
            index_where=sa.text("status = 'autosave'"),
            set_={k: v for k, v in values.items() if k not in ("store_id", "created_by", "status")},
        )
        .returning(SavedBulkAction.id)
    )
    action_id = db.execute(stmt).scalar_one()
    db.flush()
    db.expire_all()
    return db.get(SavedBulkAction, action_id)


def get_autosave(
    db: DbSession, *, store_id: uuid.UUID, user_id: uuid.UUID
) -> SavedBulkAction | None:
    """The one autosave row for this store/user, or ``None`` before any setup has been built."""
    return db.execute(
        select(SavedBulkAction).where(
            SavedBulkAction.store_id == store_id,
            SavedBulkAction.created_by == user_id,
            SavedBulkAction.status == AUTOSAVE,
        )
    ).scalar_one_or_none()


def promote_to_named(
    db: DbSession, *, store_id: uuid.UUID, user_id: uuid.UUID, label: str
) -> SavedBulkAction:
    """Save the current autosave under a name — a **copy of the setup**, never a move.

    The autosave stays exactly where it is (it is the *last setup*, and the user is still editing
    it); the named row is a new saved action carrying the same rule, the same exemplar
    **reference**, the same save-time snapshot and cost estimate.
    """
    label = (label or "").strip()
    if not label:
        raise SavedActionError("a named bulk action needs a label")
    current = get_autosave(db, store_id=store_id, user_id=user_id)
    if current is None:
        raise SavedActionError("there is no bulk setup to save yet")
    named = SavedBulkAction(
        store_id=store_id,
        created_by=user_id,
        status=NAMED,
        label=label,
        # The exemplar travels as an id. Nothing here copies the version's content.
        exemplar_version_id=current.exemplar_version_id,
        selection_rule_kind=current.selection_rule_kind,
        selection_rule_params=dict(current.selection_rule_params or {}),
        resolved_snapshot=dict(current.resolved_snapshot or {}),
        cost_estimate_at_save=(
            dict(current.cost_estimate_at_save) if current.cost_estimate_at_save else None
        ),
        saved_at=dt.datetime.now(dt.UTC),
    )
    db.add(named)
    db.flush()
    return named


def save_remainder_action(
    db: DbSession,
    *,
    run: BulkRun,
    pdp_ids: Sequence[uuid.UUID],
    label: str,
    cost_estimate: dict | None = None,
) -> SavedBulkAction:
    """The pages a run did not reach, handed back as a **named saved bulk action** (§12.4/§12.7).

    Spec 01 §12.4 promises the remainder of a cap-halted run *"returned as a saved bulk action"*,
    and this is that return. It carries the **run's own** selection rule — the one the human
    approved — so re-running it re-resolves against the catalog exactly as any saved action does
    (an intention, not a work order). Its ``resolved_snapshot`` is the measured remainder: the
    pages that were in the approved plan and had no outcome row when the cap stopped the run.

    The exemplar reference travels too, so the remainder arrives at the evidence gate already
    pointing at the page the user verified by hand rather than sending them back to find it.
    Flushed, not committed — the halt owns the transaction.
    """
    label = (label or "").strip()
    if not label:
        raise SavedActionError("a named bulk action needs a label")
    action = SavedBulkAction(
        store_id=run.store_id,
        created_by=run.created_by or run.approved_by,
        status=NAMED,
        label=label,
        exemplar_version_id=run.exemplar_version_id,
        selection_rule_kind=run.selection_rule_kind,
        selection_rule_params=dict(run.selection_rule_params or {}),
        resolved_snapshot=_snapshot(list(pdp_ids)),
        cost_estimate_at_save=cost_estimate,
        saved_at=dt.datetime.now(dt.UTC),
    )
    db.add(action)
    db.flush()
    return action


def list_saved_actions(
    db: DbSession, *, store_id: uuid.UUID, include_autosave: bool = True
) -> list[SavedBulkAction]:
    """The store's saved setups. ``run_snapshot`` rows are never listed — they are not saves."""
    stmt = select(SavedBulkAction).where(
        SavedBulkAction.store_id == store_id,
        SavedBulkAction.status.in_(USER_SAVED_STATUSES if include_autosave else (NAMED,)),
    )
    return list(db.execute(stmt.order_by(SavedBulkAction.saved_at.desc())).scalars().all())


def delete_saved_action(db: DbSession, *, store_id: uuid.UUID, action_id: uuid.UUID) -> None:
    """Delete a **named** saved action. The autosave is never deletable — there is always one."""
    row = db.get(SavedBulkAction, action_id)
    if row is None or row.store_id != store_id:
        raise SavedActionError("saved bulk action not found in this store")
    if row.status == AUTOSAVE:
        raise SavedActionError("the autosave is the last bulk setup and is never deleted")
    if row.status == RUN_SNAPSHOT:
        raise SavedActionError(
            "this is the frozen setup a bulk run was opened against and is part of the record"
        )
    if db.execute(
        select(sa.func.count()).select_from(BulkRun).where(BulkRun.saved_bulk_action_id == row.id)
    ).scalar_one():
        raise SavedActionError("this saved bulk action has runs and is part of the record")
    db.delete(row)
    db.flush()


# --- re-resolution at run time -----------------------------------------------------------------
@dataclass(frozen=True)
class Resolution:
    """A rule re-resolved *now*, against the snapshot it was saved with.

    ``added`` / ``removed`` are the honest diff — every number here is a count of rows that were
    actually read, never an estimate.
    """

    pdp_ids: tuple[uuid.UUID, ...]
    snapshot_pdp_ids: tuple[uuid.UUID, ...]
    added: tuple[uuid.UUID, ...]
    removed: tuple[uuid.UUID, ...]
    resolved_at: dt.datetime

    @property
    def size(self) -> int:
        return len(self.pdp_ids)

    @property
    def snapshot_size(self) -> int:
        return len(self.snapshot_pdp_ids)

    @property
    def changed(self) -> bool:
        return bool(self.added or self.removed)


def _pages(count: int) -> str:
    return f"{count} page" if count == 1 else f"{count} pages"


def _ids_from_snapshot(snapshot: dict | None) -> tuple[uuid.UUID, ...]:
    return tuple(uuid.UUID(x) for x in (snapshot or {}).get("pdp_ids", []))


def _resolve_against(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    rule: SelectionRule,
    baseline_ids: Sequence[uuid.UUID],
    collection_members: Callable[[str], Iterable[uuid.UUID]] | None,
) -> Resolution:
    """Re-run a rule now and diff it against a baseline set — the one place the diff is computed."""
    current = resolve_selection(
        db, store_id=store_id, rule=rule, collection_members=collection_members
    )
    baseline = tuple(baseline_ids)
    current_set, baseline_set = set(current), set(baseline)
    return Resolution(
        pdp_ids=current,
        snapshot_pdp_ids=baseline,
        added=tuple(p for p in current if p not in baseline_set),
        removed=tuple(p for p in baseline if p not in current_set),
        resolved_at=dt.datetime.now(dt.UTC),
    )


def resolve_at_run_time(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    action: SavedBulkAction,
    collection_members: Callable[[str], Iterable[uuid.UUID]] | None = None,
) -> Resolution:
    """Re-run a **saved action's** rule against the catalog now, vs. its save-time snapshot.

    This is the *setup* view: what the saved action would match if a run were opened on it. A run
    that is already open diffs against its own approved scope instead — see
    :func:`resolve_run_scope` — because the row underneath this one is still editable.
    """
    return _resolve_against(
        db,
        store_id=store_id,
        rule=SelectionRule.from_row(action),
        baseline_ids=_ids_from_snapshot(action.resolved_snapshot),
        collection_members=collection_members,
    )


@dataclass(frozen=True)
class ResolutionSummary:
    """The same three numbers as :class:`Resolution`, counted in SQL — the interactive read.

    The run report is polled while a run is watched, and a whole-catalog rule's id list is
    proportional to the catalog (millions of rows, spec 02 §4). The *current* set is therefore
    counted by an aggregate rather than materialized; the approved baseline is still read out of
    JSONB, so this is cheaper than the full resolution but not free — the honest scale fix is
    storing the approved set relationally, which is M6/M7 work. The numbers are identical to
    :class:`Resolution`'s either way: counted rows, never estimates.
    """

    size: int
    snapshot_size: int
    added: int
    removed: int
    resolved_at: dt.datetime

    @property
    def changed(self) -> bool:
        return bool(self.added or self.removed)


def _summarize_against(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    rule: SelectionRule,
    baseline_ids: Sequence[uuid.UUID],
    collection_members: Callable[[str], Iterable[uuid.UUID]] | None,
) -> ResolutionSummary:
    """Re-resolve the rule as *counts* — what the run report shows without loading the id list."""
    snapshot_ids = tuple(baseline_ids)

    if rule.kind == COLLECTION:
        # Collection membership comes from outside the index, so it has no aggregate form; fall
        # back to the full resolution rather than report a number pdpd did not compute.
        full = _resolve_against(
            db,
            store_id=store_id,
            rule=rule,
            baseline_ids=snapshot_ids,
            collection_members=collection_members,
        )
        return ResolutionSummary(
            size=full.size,
            snapshot_size=full.snapshot_size,
            added=len(full.added),
            removed=len(full.removed),
            resolved_at=full.resolved_at,
        )

    base = _selection_where(select(Pdp.id), store_id=store_id, rule=rule).subquery()
    size = db.execute(select(sa.func.count()).select_from(base)).scalar_one()
    still_matching = 0
    if snapshot_ids:
        still_matching = db.execute(
            select(sa.func.count()).select_from(
                _selection_where(select(Pdp.id), store_id=store_id, rule=rule)
                .where(Pdp.id.in_(snapshot_ids))
                .subquery()
            )
        ).scalar_one()
    return ResolutionSummary(
        size=size,
        snapshot_size=len(snapshot_ids),
        added=size - still_matching,
        removed=len(snapshot_ids) - still_matching,
        resolved_at=dt.datetime.now(dt.UTC),
    )


def summarize_at_run_time(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    action: SavedBulkAction,
    collection_members: Callable[[str], Iterable[uuid.UUID]] | None = None,
) -> ResolutionSummary:
    """The counting form of :func:`resolve_at_run_time` — a **saved action's** setup view."""
    return _summarize_against(
        db,
        store_id=store_id,
        rule=SelectionRule.from_row(action),
        baseline_ids=_ids_from_snapshot(action.resolved_snapshot),
        collection_members=collection_members,
    )


# --- a run's own approved scope ------------------------------------------------------------------
def _freeze_for_run(db: DbSession, *, action: SavedBulkAction) -> SavedBulkAction:
    """The immutable saved action a run may be opened against.

    A **named** save is already immutable — no route updates one, and it cannot be deleted while a
    run references it. The **autosave** is not: it is upserted every time the setup changes, which
    is the normal flow, not an exotic one. So opening a run off the autosave takes a frozen copy
    (``status='run_snapshot'``) and points the run at that. This is invisible to the user — the
    setup keeps auto-saving exactly as spec 01 §12.2 describes — and it is the same principle
    :func:`delete_saved_action` already enforces: a run's inputs are part of the record.
    """
    if action.status != AUTOSAVE:
        return action
    frozen = SavedBulkAction(
        store_id=action.store_id,
        created_by=action.created_by,
        status=RUN_SNAPSHOT,
        label=action.label,
        # Still a reference. Freezing the setup does not copy any version content.
        exemplar_version_id=action.exemplar_version_id,
        selection_rule_kind=action.selection_rule_kind,
        selection_rule_params=dict(action.selection_rule_params or {}),
        resolved_snapshot=dict(action.resolved_snapshot or {}),
        cost_estimate_at_save=(
            dict(action.cost_estimate_at_save) if action.cost_estimate_at_save else None
        ),
        saved_at=dt.datetime.now(dt.UTC),
    )
    db.add(frozen)
    db.flush()
    return frozen


def create_run(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    action: SavedBulkAction,
    user_id: uuid.UUID | None = None,
    collection_members: Callable[[str], Iterable[uuid.UUID]] | None = None,
) -> BulkRun:
    """Open a bulk run for a saved action — always in ``pending_evidence``.

    There is no parameter here that could open a run in any other state: the evidence gate is
    entered, never skipped (:mod:`pdpd.stores.bulk_evidence` is the only way out of it).

    **The run takes its own copy of the scope.** The rule is copied onto the run and resolved
    *now*, and that resolution is the run's ``approved_snapshot`` — the set the human is opening a
    run over. Everything the run later says about added/removed pages is measured against this
    copy, so no later edit of a saved action (or of the autosave, which the setup rewrites
    constantly) can move the target set or fabricate a "nothing changed".
    """
    if action.store_id != store_id:
        raise SavedActionError("saved bulk action not found in this store")
    frozen = _freeze_for_run(db, action=action)
    rule = SelectionRule.from_row(frozen)
    pdp_ids = resolve_selection(
        db, store_id=store_id, rule=rule, collection_members=collection_members
    )
    now = dt.datetime.now(dt.UTC)
    run = BulkRun(
        store_id=store_id,
        saved_bulk_action_id=frozen.id,
        state=PENDING_EVIDENCE,
        selection_rule_kind=rule.kind,
        selection_rule_params=rule.params,
        approved_snapshot=_snapshot(pdp_ids, at=now),
        scope_confirmed_at=now,
        scope_confirmed_by=user_id,
        created_by=user_id,
    )
    db.add(run)
    db.flush()
    return run


def run_rule(run: BulkRun) -> SelectionRule:
    """The selection rule **this run** was approved with — its own copy, not a lookup."""
    return SelectionRule.from_row(run)


def approved_scope(run: BulkRun) -> tuple[uuid.UUID, ...]:
    """The page ids the run's scope was last confirmed over."""
    return _ids_from_snapshot(run.approved_snapshot)


def resolve_run_scope(
    db: DbSession,
    *,
    run: BulkRun,
    collection_members: Callable[[str], Iterable[uuid.UUID]] | None = None,
) -> Resolution:
    """Re-resolve **the run's own rule** now, diffed against **the run's own approved scope**."""
    return _resolve_against(
        db,
        store_id=run.store_id,
        rule=run_rule(run),
        baseline_ids=approved_scope(run),
        collection_members=collection_members,
    )


def summarize_run_scope(
    db: DbSession,
    *,
    run: BulkRun,
    collection_members: Callable[[str], Iterable[uuid.UUID]] | None = None,
) -> ResolutionSummary:
    """The counting form of :func:`resolve_run_scope` — what the run report polls."""
    return _summarize_against(
        db,
        store_id=run.store_id,
        rule=run_rule(run),
        baseline_ids=approved_scope(run),
        collection_members=collection_members,
    )


def assert_scope_confirmed(
    db: DbSession,
    *,
    run: BulkRun,
    collection_members: Callable[[str], Iterable[uuid.UUID]] | None = None,
) -> Resolution:
    """Raise unless the re-resolved set is still inside what this run's scope was approved over.

    **What counts as a material change: any addition.** A page in the re-resolution that is not in
    ``approved_snapshot`` is a page nobody signed off on — pdpd would be publishing to it on the
    strength of an approval given for a different set, and the evidence gate (one hand-verified
    exemplar) says nothing about it. Additions therefore refuse until the user re-confirms.

    **Removals alone are not material.** A page that has left the selection is a page pdpd simply
    will not touch; the run stays strictly inside the set the human approved, so there is nothing
    to re-authorise. The removal is still *reported* (:attr:`Resolution.removed`) — the user is
    told, they are just not blocked.

    **Only before the run starts.** Past the planning states the run publishes the bucket plan it
    locked, not a fresh resolution, so a selection that moves underneath it changes nothing it will
    touch — there is nothing to re-approve, and pdpd does not demand a confirmation it would then
    refuse (:func:`confirm_run_scope` is closed to a run in flight for the same reason).

    The refusal is satisfiable: :func:`confirm_run_scope` is the fresh look.
    """
    resolution = resolve_run_scope(db, run=run, collection_members=collection_members)
    if run.state not in SCOPE_CONFIRMABLE_STATES:
        return resolution
    if resolution.added:
        raise ScopeChanged(
            f"this run was approved over {_pages(resolution.snapshot_size)}; the selection now "
            f"matches {_pages(resolution.size)}, including {len(resolution.added)} this run has no "
            "approval for. Confirm the new scope before fanning out."
        )
    return resolution


def scope_for_planning(run: BulkRun, resolution: Resolution) -> tuple[uuid.UUID, ...]:
    """The pages a bucket plan may be derived over: ``approved_scope(run) ∩ re-resolution``.

    Derivation reads the selection *now*, so between approval and the click on *derive buckets* a
    page can drift into the rule's selection. Deriving over the raw re-resolution would write that
    page into ``bulk_bucket_member`` — and the plan, not the rule, is what a fan-out walks — so an
    unapproved page could ride into a started run on a plan derived while it was transiently
    selected. Intersecting first means an unapproved page cannot enter the plan at all.

    The intersection also drops pages that have *left* the selection: a plan is a description of
    what pdpd will publish to, and a page the rule no longer selects is not that. Order follows the
    re-resolution, which is deterministic.
    """
    approved = set(approved_scope(run))
    return tuple(pdp_id for pdp_id in resolution.pdp_ids if pdp_id in approved)


def _replan_hint(run: BulkRun) -> str:
    """The way out of a plan refusal, named for the state the run is actually in.

    A refusal a user cannot act on is a dead end, and a dead end is what makes a guard something
    people route around. Before the run starts, re-deriving the buckets *is* the way out. Past that
    the plan is locked (:data:`pdpd.stores.bulk_buckets.PLANNABLE_STATES`), so pdpd says the true
    thing — this run cannot go on — instead of asking for a re-derivation it would refuse.
    """
    if run.state in SCOPE_CONFIRMABLE_STATES:
        return "Re-derive your buckets before fanning out."
    return (
        "This run's plan is locked and cannot be re-derived, so it cannot go on; open a new run "
        "over the scope you want."
    )


def planned_scope(db: DbSession, *, run: BulkRun) -> tuple[uuid.UUID, ...]:
    """The pages this run's **persisted** bucket plan covers — read from ``bulk_bucket_member``.

    Read from the rows rather than re-derived: this is the set a fan-out would actually walk, so it
    is the set the guards have to be about.
    """
    return tuple(
        db.execute(
            select(BulkBucketMember.pdp_id)
            .where(BulkBucketMember.bulk_run_id == run.id)
            .order_by(BulkBucketMember.pdp_id)
        )
        .scalars()
        .all()
    )


def assert_plan_within_scope(
    db: DbSession,
    *,
    run: BulkRun,
    resolution: Resolution | None = None,
    collection_members: Callable[[str], Iterable[uuid.UUID]] | None = None,
) -> tuple[uuid.UUID, ...]:
    """Raise unless the persisted bucket plan is inside what this run was approved over.

    The scope gate (:func:`assert_scope_confirmed`) compares the *rule's re-resolution* against the
    approval. That is not the same set as the plan: ``bulk_bucket_member`` is written once, at
    derivation, and then locked, so a page that was in the selection at derivation time stays in
    the plan even after the rule stops selecting it. The plan is the record of what will be
    published to — so it gets its own check, and the two together are what makes "pdpd only
    publishes to pages a human approved" true rather than nearly true.

    Two refusals, both satisfiable by re-deriving the buckets (a run that has not started may
    always re-derive):

    * **a planned page outside ``approved_snapshot``** — nobody signed off on it. Blocking always,
      in every state: there is no reading of the record under which pdpd may publish to it.
    * **a planned page the rule no longer selects** (a *ghost*) — the plan has gone stale against
      the catalog, and publishing to it would be publishing to a page that has left the selection.
      Checked only while the run has not started, because that is where re-deriving is possible;
      past it the plan is the record of work in flight and a refusal would be a dead end pdpd
      cannot offer a way out of.

    This is a **subset** rule, not equality: a plan smaller than the approved scope is inside the
    human's sign-off (the removals-only case), and is not blocked. A run with **no** plan is not
    blocked here either — nothing can be out of a scope it does not describe — and that is a
    different question, answered next door: :func:`assert_plan_exists` refuses to start a run with
    no plan at all (issue #81).
    """
    planned = planned_scope(db, run=run)
    if not planned:
        return planned
    approved = set(approved_scope(run))
    unapproved = tuple(pdp_id for pdp_id in planned if pdp_id not in approved)
    if unapproved:
        raise PlanOutOfScope(
            f"this run's bucket plan covers {_pages(len(planned))}, including "
            f"{len(unapproved)} this run has no approval for — the buckets were derived over a "
            f"selection that has since moved. {_replan_hint(run)}"
        )
    if run.state not in SCOPE_CONFIRMABLE_STATES:
        return planned
    if resolution is None:
        resolution = resolve_run_scope(db, run=run, collection_members=collection_members)
    selected = set(resolution.pdp_ids)
    ghosts = tuple(pdp_id for pdp_id in planned if pdp_id not in selected)
    if ghosts:
        raise PlanOutOfScope(
            f"this run's bucket plan covers {_pages(len(planned))}, but {len(ghosts)} of them are "
            f"no longer in the selection — the plan is stale. {_replan_hint(run)}",
            code=PLAN_STALE,
        )
    return planned


def assert_plan_exists(db: DbSession, *, run: BulkRun) -> tuple[uuid.UUID, ...]:
    """Raise :class:`PlanMissing` unless this run has a persisted bucket plan (issue #81).

    The companion to :func:`assert_plan_within_scope`, which answers *is the plan inside the
    approval?* and deliberately passes an empty plan (nothing can be out of scope). This one
    answers the question unit 1 left open — *must there be a plan at all?* — and the answer is yes,
    checked at the fan-out chokepoint (:func:`pdpd.stores.bulk_evidence.begin_fan_out`) rather than
    in a route, so no future caller can start a run that cannot publish.
    """
    planned = planned_scope(db, run=run)
    if planned:
        return planned
    raise PlanMissing(
        "this run has no buckets, so there is nothing for it to publish — derive its buckets "
        "(and order them) before starting it."
    )


def assert_exemplar_in_scope(db: DbSession, *, run: BulkRun) -> uuid.UUID | None:
    """Raise :class:`ExemplarOutOfScope` unless the evidence page is inside the approved scope.

    Returns the exemplar's page id, or ``None`` when the run has no exemplar yet — *that* refusal
    belongs to the evidence gate, which states it far better than this check could
    (:func:`pdpd.stores.bulk_evidence.assert_fan_out_allowed`).
    """
    if run.exemplar_pdp_id is None:
        return None
    if run.exemplar_pdp_id in set(approved_scope(run)):
        return run.exemplar_pdp_id
    raise ExemplarOutOfScope(
        "the page this run's evidence was verified on is not in the selection this run covers — "
        "the exemplar has to be one of the pages the run will publish to. Verify a page inside "
        "the selection, or confirm a scope that includes the page you verified."
    )


def confirm_run_scope(
    db: DbSession,
    *,
    run: BulkRun,
    user_id: uuid.UUID | None = None,
    expected_size: int | None = None,
    collection_members: Callable[[str], Iterable[uuid.UUID]] | None = None,
) -> Resolution:
    """Re-approve a run's scope over the selection **as it resolves now**.

    ``expected_size`` is the number the user was shown when they confirmed; when it is supplied and
    the catalog has moved again in between, the confirmation is refused rather than applied to a
    set the user never saw.

    A confirmation that would drop the run's **evidence page** out of the approved set is refused
    (:class:`ExemplarOutOfScope`) rather than applied: the exemplar is the sign-off the whole run
    rides on, and a set it is not in is a set nobody's hand-verification covers.

    Confirming a scope that has actually moved discards the run's bucket plan: those buckets were
    derived over the old set, and a plan that does not cover the approved set would be a stale
    description of the work. Only a run that has not started may do this at all — past that, the
    scope and the plan are the record of work in flight.
    """
    if run.state not in SCOPE_CONFIRMABLE_STATES:
        raise SavedActionError(
            f"this run is {run.state!r}: its scope is the record of a run in flight and cannot be "
            f"re-confirmed (confirmable states: {', '.join(SCOPE_CONFIRMABLE_STATES)})"
        )
    resolution = resolve_run_scope(db, run=run, collection_members=collection_members)
    if expected_size is not None and expected_size != resolution.size:
        raise ScopeChanged(
            f"the selection now matches {_pages(resolution.size)}, not the {expected_size} you "
            "were shown — look again before confirming"
        )
    if run.exemplar_pdp_id is not None and run.exemplar_pdp_id not in set(resolution.pdp_ids):
        # Confirming here would leave the run approved over a set its evidence page is not in —
        # exactly the state `assert_exemplar_in_scope` refuses at fan-out. Refusing at the
        # confirmation is the same rule stated where the user can still act on it.
        raise ExemplarOutOfScope(
            "the selection no longer includes the page this run's evidence was verified on, so "
            "confirming it would leave this run approved over pages its evidence says nothing "
            "about. Adjust the selection so the verified page is in it, or open a new run and "
            "verify a page inside the new selection."
        )
    moved = resolution.changed
    run.approved_snapshot = _snapshot(resolution.pdp_ids, at=resolution.resolved_at)
    run.scope_confirmed_at = dt.datetime.now(dt.UTC)
    run.scope_confirmed_by = user_id
    if moved:
        # The plan described the old set. Drop it rather than leave buckets that no longer say
        # anything true about what will be published; the user re-derives.
        members = BulkBucketMember.__table__.delete()
        db.execute(members.where(BulkBucketMember.bulk_run_id == run.id))
        db.execute(BulkBucket.__table__.delete().where(BulkBucket.bulk_run_id == run.id))
    db.flush()
    return resolution
