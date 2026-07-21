"""Bulk setup, evidence, and bucket endpoints (spec 06 §1 *bulk*; spec 01 §12.1–12.3, §12.5).

The surface for building a bulk action, getting past the evidence gate, and looking at the buckets
pdpd derived. Everything that could move a run toward pages goes through
:func:`pdpd.stores.bulk_evidence.assert_fan_out_allowed` — the gate is a chokepoint, not a habit,
and the database's ``ck_bulk_run_evidence_gate`` backs it up if a future route forgets.

* ``GET/PUT  /stores/{id}/bulk/autosave`` — the always-present last setup (spec 01 §12.2).
* ``POST     /stores/{id}/bulk/saved-actions`` — promote the autosave to a named saved action.
* ``GET      /stores/{id}/bulk/saved-actions`` · ``DELETE …/{action_id}``.
* ``POST     /stores/{id}/bulk-runs`` — open a run; it starts in ``pending_evidence``, always.
* ``GET      /stores/{id}/bulk-runs/{run_id}`` — state, evidence status, and the **re-resolved**
  target set beside **the scope the run was approved over** (the rule re-resolves at run time; the
  run's copy of what was approved is what the diff is measured against).
* ``POST     /stores/{id}/bulk-runs/{run_id}/scope`` — re-confirm a scope that has since grown, the
  satisfiable half of ``start``'s refusal.
* ``POST     /stores/{id}/bulk-runs/{run_id}/evidence`` — the exemplar + approval + verified-at, and
  the **re-verification** path for a run whose evidence has since gone stale.
* ``POST/GET /stores/{id}/bulk-runs/{run_id}/buckets`` — derive / read the buckets.
* ``POST     /stores/{id}/bulk-runs/{run_id}/buckets/order`` — the user's reorder, before the run
  starts; once it is in flight the order is the work queue and the route refuses with 409.
* ``POST     /stores/{id}/bulk-runs/{run_id}/start`` — the gate chokepoint into ``running``.

Publishing at catalog scale is a desktop action, so the mutating routes are ``desktop_only`` in the
same spirit as publish (spec 01 §18) — reads are not, so the mobile activity view can watch a run.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.registry import UnsupportedPlatformError, build_adapter
from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    desktop_only,
    get_db,
    require_csrf,
    require_membership,
)
from pdpd.db.models.bulk import BulkRun, SavedBulkAction
from pdpd.db.models.identity import Store, StoreUser
from pdpd.stores import bulk_buckets as buckets_service
from pdpd.stores import bulk_evidence as evidence_service
from pdpd.stores import bulk_setup as setup_service

router = APIRouter(prefix="/stores", tags=["bulk"])


# --- schemas -----------------------------------------------------------------------------------
class SelectionRuleIn(BaseModel):
    kind: str = Field(description="catalog | collection | url_pattern | title_pattern")
    value: str | None = None


class AutosaveIn(BaseModel):
    rule: SelectionRuleIn
    exemplar_version_id: uuid.UUID | None = None


class SavedActionOut(BaseModel):
    id: str
    status: str
    label: str | None
    #: The exemplar as a **reference** — the version id, never its content.
    exemplar_version_id: str | None
    rule: SelectionRuleIn
    snapshot_size: int
    saved_at: str
    cost_estimate_at_save: dict | None = None


class PromoteIn(BaseModel):
    label: str


class RunCreateIn(BaseModel):
    saved_bulk_action_id: uuid.UUID


class EvidenceIn(BaseModel):
    exemplar_version_id: uuid.UUID
    approved: bool = Field(
        default=False,
        description="Must be true — you are attesting you looked at the live page yourself.",
    )


class EvidenceOut(BaseModel):
    complete: bool
    stale: bool
    exemplar_version_id: str | None
    exemplar_pdp_id: str | None
    verified_at: str | None
    approved_by: str | None
    live_version_id: str | None
    reason: str | None


class ResolutionOut(BaseModel):
    """The rule re-resolved now, beside **the scope this run was approved over**.

    ``snapshot_size`` is the size of the run's own approved set, not of the saved action's row —
    editing the saved action cannot move it, so ``added``/``removed`` are a truthful statement
    about this run. Counts, never estimates.
    """

    size: int
    snapshot_size: int
    added: int
    removed: int
    changed: bool
    resolved_at: str


class RunOut(BaseModel):
    id: str
    state: str
    saved_bulk_action_id: str
    evidence: EvidenceOut
    resolution: ResolutionOut | None = None
    can_fan_out: bool = False
    blocked_reason: str | None = None
    #: True when the re-resolved set contains pages this run's approval never covered — fan-out is
    #: refused until the user confirms the new scope.
    scope_confirmation_required: bool = False
    scope_confirmed_at: str | None = None


class ScopeConfirmIn(BaseModel):
    confirmed: bool = Field(
        default=False,
        description="Must be true — you are approving the selection as it resolves now.",
    )
    expected_size: int | None = Field(
        default=None,
        description="The page count you were shown. Supplied, it is checked before confirming.",
    )


class BucketOut(BaseModel):
    id: str
    derivation: str
    value: str
    user_order: int
    size: int
    uncertainty: float | None
    state: str


class BucketPlanOut(BaseModel):
    derivation: str
    #: True when these are size-based tranches — the UI must say so (spec 01 §12.5).
    size_fallback: bool
    announcement: str
    notes: list[str] = []
    #: The dimensions pdpd had measured values for here — the only ones the announcement may state
    #: a finding about.
    examined_dimensions: list[str] = []
    #: The dimensions pdpd holds no data for on these pages. Collection membership is always here
    #: today: pdpd ingests none (issue #80).
    unavailable_dimensions: list[str] = []
    total_pages: int
    buckets: list[BucketOut]


class BucketOrderIn(BaseModel):
    bucket_ids: list[uuid.UUID]


# --- helpers -----------------------------------------------------------------------------------
def _rule(payload: SelectionRuleIn) -> setup_service.SelectionRule:
    try:
        return setup_service.SelectionRule(kind=payload.kind, value=payload.value)
    except setup_service.SelectionRuleInvalid as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


def _action_out(row: SavedBulkAction) -> SavedActionOut:
    rule = setup_service.SelectionRule.from_row(row)
    return SavedActionOut(
        id=str(row.id),
        status=row.status,
        label=row.label,
        exemplar_version_id=(str(row.exemplar_version_id) if row.exemplar_version_id else None),
        rule=SelectionRuleIn(kind=rule.kind, value=rule.value),
        snapshot_size=int((row.resolved_snapshot or {}).get("size", 0)),
        saved_at=row.saved_at.isoformat(),
        cost_estimate_at_save=row.cost_estimate_at_save,
    )


def _evidence_out(status_: evidence_service.EvidenceStatus) -> EvidenceOut:
    return EvidenceOut(
        complete=status_.complete,
        stale=status_.stale,
        exemplar_version_id=(
            str(status_.exemplar_version_id) if status_.exemplar_version_id else None
        ),
        exemplar_pdp_id=str(status_.exemplar_pdp_id) if status_.exemplar_pdp_id else None,
        verified_at=status_.verified_at.isoformat() if status_.verified_at else None,
        approved_by=str(status_.approved_by) if status_.approved_by else None,
        live_version_id=str(status_.live_version_id) if status_.live_version_id else None,
        reason=status_.reason,
    )


def _load_run(db: DbSession, store_id: uuid.UUID, run_id: uuid.UUID) -> BulkRun:
    run = db.get(BulkRun, run_id)
    if run is None or run.store_id != store_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="bulk run not found")
    return run


def _load_action(db: DbSession, store_id: uuid.UUID, action_id: uuid.UUID) -> SavedBulkAction:
    row = db.get(SavedBulkAction, action_id)
    if row is None or row.store_id != store_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="saved bulk action not found"
        )
    return row


def _adapter_for_store(db: DbSession, store_id: uuid.UUID):
    """The store's platform adapter, or ``None`` when the platform is not supported here.

    Bucket derivation degrades honestly without it: the index-only facts (URL, template) still
    partition many catalogs, and a dimension pdpd could not measure is simply not usable.
    """
    store = db.get(Store, store_id)
    if store is None:
        return None
    try:
        return build_adapter(store.platform)
    except UnsupportedPlatformError:
        return None


def _resolution_out(res: setup_service.ResolutionSummary) -> ResolutionOut:
    return ResolutionOut(
        size=res.size,
        snapshot_size=res.snapshot_size,
        added=res.added,
        removed=res.removed,
        changed=res.changed,
        resolved_at=res.resolved_at.isoformat(),
    )


def _run_out(db: DbSession, run: BulkRun) -> RunOut:
    """The run report — resolved against **the run's own** approved scope, never the saved row."""
    try:
        resolution = _resolution_out(setup_service.summarize_run_scope(db, run=run))
    except setup_service.SelectionRuleUnresolvable:
        resolution = None
    try:
        evidence_service.assert_fan_out_allowed(db, run=run)
        can_fan_out, blocked = True, None
    except evidence_service.EvidenceGateError as exc:
        can_fan_out, blocked = False, str(exc)
    # The scope gate is reported whether or not the evidence gate is already refusing: the user is
    # owed both reasons, not whichever one happens to be checked first.
    scope_required = False
    resolved: setup_service.Resolution | None = None
    try:
        resolved = setup_service.assert_scope_confirmed(db, run=run)
    except setup_service.ScopeChanged as exc:
        can_fan_out, scope_required = False, True
        blocked = blocked or str(exc)
    except setup_service.SelectionRuleUnresolvable as exc:
        can_fan_out = False
        blocked = blocked or str(exc)
    # The plan gate is its own reason: it is satisfied by re-deriving the buckets, not by
    # confirming a scope, so it never sets `scope_confirmation_required`. It is reported even when
    # the scope gate is already refusing, for the same reason the scope gate is reported when the
    # evidence gate is: the user is owed every reason, not the first one found.
    try:
        setup_service.assert_plan_within_scope(db, run=run, resolution=resolved)
    except setup_service.PlanOutOfScope as exc:
        can_fan_out = False
        blocked = blocked or str(exc)
    except setup_service.SelectionRuleUnresolvable as exc:
        can_fan_out = False
        blocked = blocked or str(exc)
    return RunOut(
        id=str(run.id),
        state=run.state,
        saved_bulk_action_id=str(run.saved_bulk_action_id),
        evidence=_evidence_out(evidence_service.evidence_status(db, run=run)),
        resolution=resolution,
        can_fan_out=can_fan_out,
        blocked_reason=blocked,
        scope_confirmation_required=scope_required,
        scope_confirmed_at=(
            run.scope_confirmed_at.isoformat() if run.scope_confirmed_at is not None else None
        ),
    )


# --- the autosave ------------------------------------------------------------------------------
@router.get("/{store_id}/bulk/autosave", response_model=SavedActionOut | None)
def read_autosave(
    store_id: uuid.UUID,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
):
    """The always-present last bulk setup for this user, or ``null`` before one exists."""
    row = setup_service.get_autosave(db, store_id=store_id, user_id=ctx.user.id)
    return _action_out(row) if row is not None else None


@router.put("/{store_id}/bulk/autosave", response_model=SavedActionOut)
def write_autosave(
    store_id: uuid.UUID,
    payload: AutosaveIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """Save the setup as it is being built — upserts *the* one autosave row for this store/user."""
    try:
        row = setup_service.autosave_setup(
            db,
            store_id=store_id,
            user_id=ctx.user.id,
            rule=_rule(payload.rule),
            exemplar_version_id=payload.exemplar_version_id,
        )
    except setup_service.SelectionRuleUnresolvable as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except setup_service.SavedActionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    db.commit()
    return _action_out(row)


# --- named saved actions -----------------------------------------------------------------------
@router.get("/{store_id}/bulk/saved-actions", response_model=list[SavedActionOut])
def list_saved_actions(
    store_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
):
    return [_action_out(r) for r in setup_service.list_saved_actions(db, store_id=store_id)]


@router.post(
    "/{store_id}/bulk/saved-actions",
    response_model=SavedActionOut,
    status_code=status.HTTP_201_CREATED,
)
def promote_autosave(
    store_id: uuid.UUID,
    payload: PromoteIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """Save the current setup under a name. The autosave stays — there is always a last setup."""
    try:
        row = setup_service.promote_to_named(
            db, store_id=store_id, user_id=ctx.user.id, label=payload.label
        )
    except setup_service.SavedActionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    db.commit()
    return _action_out(row)


@router.delete("/{store_id}/bulk/saved-actions/{action_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_saved_action(
    store_id: uuid.UUID,
    action_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    try:
        setup_service.delete_saved_action(db, store_id=store_id, action_id=action_id)
    except setup_service.SavedActionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    db.commit()


# --- runs --------------------------------------------------------------------------------------
@router.post("/{store_id}/bulk-runs", response_model=RunOut, status_code=status.HTTP_201_CREATED)
def open_run(
    store_id: uuid.UUID,
    payload: RunCreateIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """Open a run for a saved action — it starts, and only starts, in ``pending_evidence``.

    The run takes **its own copy** of the selection rule and of the set it resolves to right now.
    Opening a run off the autosave freezes that autosave into its own record first, so the setup
    can keep auto-saving (spec 01 §12.2) without moving the scope of a run already open.
    """
    action = _load_action(db, store_id, payload.saved_bulk_action_id)
    if action.status == setup_service.RUN_SNAPSHOT:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="saved bulk action not found"
        )
    try:
        run = setup_service.create_run(db, store_id=store_id, action=action, user_id=ctx.user.id)
    except setup_service.SelectionRuleUnresolvable as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    db.commit()
    return _run_out(db, run)


@router.post("/{store_id}/bulk-runs/{run_id}/scope", response_model=RunOut)
def confirm_run_scope(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    payload: ScopeConfirmIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """Re-approve this run's target set after the selection has grown — the satisfiable half.

    ``start`` refuses a run whose re-resolved selection contains pages the approval never covered.
    This is how the user takes the fresh look: the set as it resolves **now** becomes the run's
    approved scope, and any bucket plan derived over the old set is discarded so nothing describes
    the run with a page list that no longer applies.
    """
    run = _load_run(db, store_id, run_id)
    if not payload.confirmed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "confirming a changed scope is an approval: say so explicitly, the way you did "
                "when you opened the run"
            ),
        )
    try:
        setup_service.confirm_run_scope(
            db, run=run, user_id=ctx.user.id, expected_size=payload.expected_size
        )
    except setup_service.ScopeChanged as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except setup_service.SavedActionError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except setup_service.SelectionRuleUnresolvable as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    db.commit()
    return _run_out(db, run)


@router.get("/{store_id}/bulk-runs/{run_id}", response_model=RunOut)
def read_run(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
):
    """The run's state, its evidence status, and the rule **re-resolved now** vs. its snapshot."""
    return _run_out(db, _load_run(db, store_id, run_id))


@router.post("/{store_id}/bulk-runs/{run_id}/evidence", response_model=RunOut)
def submit_evidence(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    payload: EvidenceIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """Supply the exemplar and approve it — the only way out of ``pending_evidence``.

    The same route is how a run whose evidence has gone **stale** is re-verified: post the version
    that is live on the exemplar page now. The run keeps whatever state it was in and fans out
    again. A run whose evidence is still current has nothing to re-verify and gets a 409.
    """
    run = _load_run(db, store_id, run_id)
    if not payload.approved:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "the evidence gate needs your explicit approval: confirm you looked at the live "
                "page yourself"
            ),
        )
    try:
        evidence_service.approve_evidence(
            db,
            run=run,
            exemplar_version_id=payload.exemplar_version_id,
            approved_by=ctx.user.id,
        )
    except evidence_service.EvidenceGateError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    db.commit()
    return _run_out(db, run)


@router.post("/{store_id}/bulk-runs/{run_id}/start", response_model=RunOut)
def start_run(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """Move a run into ``running`` — through the gates, which are the only door.

    Three approvals are checked, all 409 when they refuse: the **evidence** (a hand-verified
    exemplar that still describes the live page), the **scope** (the selection has not grown past
    the set this run was approved over — ``POST …/scope`` is how that one is satisfied), and the
    **plan** (the persisted buckets cover only approved pages the rule still selects —
    ``POST …/buckets`` re-derives, which is how that one is satisfied).
    """
    run = _load_run(db, store_id, run_id)
    try:
        evidence_service.begin_fan_out(db, run=run)
    except (evidence_service.EvidenceGateError, setup_service.ScopeChanged) as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except setup_service.SelectionRuleUnresolvable as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    db.commit()
    return _run_out(db, run)


# --- buckets -----------------------------------------------------------------------------------
def _plan_out(plan: buckets_service.BucketPlan, rows) -> BucketPlanOut:
    return BucketPlanOut(
        derivation=plan.derivation,
        size_fallback=plan.announced,
        announcement=plan.announcement,
        notes=list(plan.notes),
        examined_dimensions=list(plan.examined_dimensions),
        unavailable_dimensions=list(plan.unavailable_dimensions),
        total_pages=sum(r.size for r in rows),
        buckets=[
            BucketOut(
                id=str(r.id),
                derivation=r.derivation,
                value=r.derivation_value,
                user_order=r.user_order,
                size=r.size,
                uncertainty=r.uncertainty,
                state=r.state,
            )
            for r in rows
        ],
    )


@router.post("/{store_id}/bulk-runs/{run_id}/buckets", response_model=BucketPlanOut)
def derive_run_buckets(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """Derive buckets over the approved scope as it resolves now — pdpd defines them, you order.

    The rule re-resolved is the **run's own copy** of it, so a plan is always a plan for the run
    that asked, not for whatever the saved action has since been edited into. The plan is then
    derived over ``approved_scope(run) ∩ re-resolution``
    (:func:`pdpd.stores.bulk_setup.scope_for_planning`): the plan is the durable list of pages a
    fan-out walks, so a page the human never approved must not be able to enter it even while it
    is transiently in the selection.
    """
    run = _load_run(db, store_id, run_id)
    try:
        resolution = setup_service.resolve_run_scope(db, run=run)
    except setup_service.SelectionRuleUnresolvable as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    facts = buckets_service.collect_page_facts(
        db,
        store_id=store_id,
        # No `collections_by_pdp`: pdpd ingests no collection membership yet (issue #80), which is
        # why the plan's announcement reports collections as unavailable rather than as a break
        # that failed.
        pdp_ids=setup_service.scope_for_planning(run, resolution),
        adapter=_adapter_for_store(db, store_id),
    )
    plan = buckets_service.derive_buckets(facts, exemplar_pdp_id=run.exemplar_pdp_id)
    try:
        rows = buckets_service.persist_plan(db, bulk_run_id=run.id, plan=plan)
    except buckets_service.BucketPlanLocked as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    db.commit()
    return _plan_out(plan, rows)


@router.get("/{store_id}/bulk-runs/{run_id}/buckets", response_model=list[BucketOut])
def read_run_buckets(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
):
    run = _load_run(db, store_id, run_id)
    return [
        BucketOut(
            id=str(r.id),
            derivation=r.derivation,
            value=r.derivation_value,
            user_order=r.user_order,
            size=r.size,
            uncertainty=r.uncertainty,
            state=r.state,
        )
        for r in buckets_service.list_buckets(db, bulk_run_id=run.id)
    ]


@router.post("/{store_id}/bulk-runs/{run_id}/buckets/order", response_model=list[BucketOut])
def reorder_run_buckets(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    payload: BucketOrderIn,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """Reorder the buckets — the one thing the user may change about them, before the run starts."""
    run = _load_run(db, store_id, run_id)
    try:
        rows = buckets_service.reorder_buckets(db, bulk_run_id=run.id, ordering=payload.bucket_ids)
    except buckets_service.BucketPlanLocked as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except buckets_service.BucketOrderError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    db.commit()
    return [
        BucketOut(
            id=str(r.id),
            derivation=r.derivation,
            value=r.derivation_value,
            user_order=r.user_order,
            size=r.size,
            uncertainty=r.uncertainty,
            state=r.state,
        )
        for r in rows
    ]
