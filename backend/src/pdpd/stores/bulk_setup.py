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

**The exemplar is a reference, never a copy.** ``exemplar_version_id`` is a foreign key into the
append-only ``pdp_version``; nothing here copies version content, so the saved action can neither
drift from nor outlive the evidence it names.

**``collection`` and honesty.** pdpd stores no per-page collection membership (the platform double
surfaces none, so ``catalog_dimensions.taxonomy['collections']`` is empty). Rather than resolve a
collection rule to an empty set — a fabricated *zero* dressed as a measurement — resolution
**refuses**: :class:`SelectionRuleUnresolvable` says pdpd has not measured this store's collection
membership. When a platform does surface it, the caller passes ``collection_members`` (the
adapter-backed membership read) and the same code path resolves it for real.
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

from pdpd.db.models.bulk import BulkRun, SavedBulkAction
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
    "SelectionRule",
    "SelectionRuleInvalid",
    "SelectionRuleUnresolvable",
    "SavedActionError",
    "resolve_selection",
    "autosave_setup",
    "get_autosave",
    "promote_to_named",
    "list_saved_actions",
    "delete_saved_action",
    "Resolution",
    "resolve_at_run_time",
    "ResolutionSummary",
    "summarize_at_run_time",
    "create_run",
]

CATALOG = "catalog"
COLLECTION = "collection"
URL_PATTERN = "url_pattern"
TITLE_PATTERN = "title_pattern"
SELECTION_KINDS = (CATALOG, COLLECTION, URL_PATTERN, TITLE_PATTERN)

AUTOSAVE = "autosave"
NAMED = "named"


class SelectionRuleInvalid(ValueError):
    """The rule is malformed — an unknown kind, or a kind missing its parameter."""


class SelectionRuleUnresolvable(RuntimeError):
    """pdpd cannot evaluate this rule against data it has measured.

    Raised rather than returning an empty set: an unmeasurable selection is a *reason*, never a
    zero (a fabricated count is the same defect as a fabricated 0%).
    """


class SavedActionError(RuntimeError):
    """A saved-bulk-action operation the setup rules forbid."""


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
    def from_row(cls, row: SavedBulkAction) -> SelectionRule:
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


def list_saved_actions(
    db: DbSession, *, store_id: uuid.UUID, include_autosave: bool = True
) -> list[SavedBulkAction]:
    stmt = select(SavedBulkAction).where(SavedBulkAction.store_id == store_id)
    if not include_autosave:
        stmt = stmt.where(SavedBulkAction.status == NAMED)
    return list(db.execute(stmt.order_by(SavedBulkAction.saved_at.desc())).scalars().all())


def delete_saved_action(db: DbSession, *, store_id: uuid.UUID, action_id: uuid.UUID) -> None:
    """Delete a **named** saved action. The autosave is never deletable — there is always one."""
    row = db.get(SavedBulkAction, action_id)
    if row is None or row.store_id != store_id:
        raise SavedActionError("saved bulk action not found in this store")
    if row.status == AUTOSAVE:
        raise SavedActionError("the autosave is the last bulk setup and is never deleted")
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


def resolve_at_run_time(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    action: SavedBulkAction,
    collection_members: Callable[[str], Iterable[uuid.UUID]] | None = None,
) -> Resolution:
    """Re-run the saved rule against the catalog as it is now — *the* run-time behavior.

    A saved bulk action is an intention. What it fans out over is this result, never
    ``resolved_snapshot``; the snapshot is kept only so the user can be shown what moved.
    """
    rule = SelectionRule.from_row(action)
    current = resolve_selection(
        db, store_id=store_id, rule=rule, collection_members=collection_members
    )
    snapshot_ids = tuple(uuid.UUID(x) for x in (action.resolved_snapshot or {}).get("pdp_ids", []))
    current_set, snapshot_set = set(current), set(snapshot_ids)
    return Resolution(
        pdp_ids=current,
        snapshot_pdp_ids=snapshot_ids,
        added=tuple(p for p in current if p not in snapshot_set),
        removed=tuple(p for p in snapshot_ids if p not in current_set),
        resolved_at=dt.datetime.now(dt.UTC),
    )


@dataclass(frozen=True)
class ResolutionSummary:
    """The same three numbers as :class:`Resolution`, counted in SQL — the interactive read.

    The run report is polled while a run is watched, and a whole-catalog rule's id list is
    proportional to the catalog (millions of rows, spec 02 §4). These counts are aggregates the
    database computes; the id list is materialized only where it is actually needed — when the
    buckets are derived and when pages are fanned out to. The numbers are identical either way:
    counted rows, never estimates.
    """

    size: int
    snapshot_size: int
    added: int
    removed: int
    resolved_at: dt.datetime

    @property
    def changed(self) -> bool:
        return bool(self.added or self.removed)


def summarize_at_run_time(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    action: SavedBulkAction,
    collection_members: Callable[[str], Iterable[uuid.UUID]] | None = None,
) -> ResolutionSummary:
    """Re-resolve the rule as *counts* — what the run report shows without loading the id list."""
    rule = SelectionRule.from_row(action)
    snapshot_ids = tuple(uuid.UUID(x) for x in (action.resolved_snapshot or {}).get("pdp_ids", []))

    if rule.kind == COLLECTION:
        # Collection membership comes from outside the index, so it has no aggregate form; fall
        # back to the full resolution rather than report a number pdpd did not compute.
        full = resolve_at_run_time(
            db, store_id=store_id, action=action, collection_members=collection_members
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


def create_run(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    action: SavedBulkAction,
    user_id: uuid.UUID | None = None,
) -> BulkRun:
    """Open a bulk run for a saved action — always in ``pending_evidence``.

    There is no parameter here that could open a run in any other state: the evidence gate is
    entered, never skipped (:mod:`pdpd.stores.bulk_evidence` is the only way out of it).
    """
    if action.store_id != store_id:
        raise SavedActionError("saved bulk action not found in this store")
    run = BulkRun(
        store_id=store_id,
        saved_bulk_action_id=action.id,
        state="pending_evidence",
        created_by=user_id,
    )
    db.add(run)
    db.flush()
    return run
