"""The group-rule, needs-review, and add-on merchant surfaces (ADR 0003, issue #99).

Spec 01 §16.6–16.7. Store-scoped (``require_membership``); every mutation carries the CSRF token,
like the ingest / binding / watch routes. Refusals are machine-readable (D-023): a **422** (or
**403** for the add-on gate) with a ``reason``/``error`` code, never a server-authored sentence.

* ``PUT/GET/DELETE /stores/{id}/sources/{sid}/group-rule`` — the platform-neutral group rule pdpd
  owns (a predicate that pdpd re-evaluates against the platform filter API).
* ``POST /stores/{id}/group-rules/{rid}/resolve`` — re-resolve membership now; a newly-matching
  product auto-inherits the source.
* ``GET /stores/{id}/relevance/reviews`` + ``POST …/{rid}/resolve`` — the needs-review queue an
  uncertain relevance verdict lands in, and the human's accept/reject that closes it.
* ``GET /stores/{id}/addons/external-sources`` + ``POST …/subscribe`` / ``…/cancel`` — the per-store
  add-on that gates the feature. The price rides as data behind ``price.is_placeholder`` — the
  client renders "not finalized", never the number as decided (D-024).

The one endpoint that touches the platform is ``resolve``; it builds the store's adapter exactly as
the publish path does. Nothing else here reaches an adapter.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.registry import UnsupportedPlatformError, build_adapter
from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    get_db,
    require_csrf,
    require_membership,
)
from pdpd.db.models.identity import Store, StoreUser
from pdpd.entitlements import addons as addon_entitlements
from pdpd.sources import group_rule as group_rule_service
from pdpd.sources import relevance as relevance_service
from pdpd.stores import addon as addon_service

router = APIRouter(prefix="/stores", tags=["source-group-rules"])


def _store(db: DbSession, store_id: uuid.UUID) -> Store:
    store = db.get(Store, store_id)
    if store is None:  # pragma: no cover - require_membership already proved the store exists
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="store not found")
    return store


def _adapter_for(platform: str):
    try:
        return build_adapter(platform)
    except UnsupportedPlatformError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def _rule_error(exc: group_rule_service.GroupRuleError) -> HTTPException:
    code = status.HTTP_422_UNPROCESSABLE_ENTITY
    if exc.reason in (
        group_rule_service.GroupRuleReason.SOURCE_NOT_FOUND,
        group_rule_service.GroupRuleReason.RULE_NOT_FOUND,
    ):
        code = status.HTTP_404_NOT_FOUND
    return HTTPException(status_code=code, detail={"reason": exc.reason.value})


# --- schemas ---------------------------------------------------------------------------------
class GroupRuleIn(BaseModel):
    predicate_kind: str
    predicate_value: str


class GroupRuleOut(BaseModel):
    id: str
    source_id: str
    predicate_kind: str
    predicate_value: str
    enabled: bool
    last_resolved_at: str | None


class GroupRulesOut(BaseModel):
    rules: list[GroupRuleOut]


class MembershipEntryOut(BaseModel):
    platform_product_id: str
    outcome: str
    pdp_id: str | None


class MembershipOut(BaseModel):
    rule_id: str
    source_id: str
    matched_product_ids: list[str]
    entries: list[MembershipEntryOut]
    member_pdp_ids: list[str]


class ReviewOut(BaseModel):
    id: str
    source_id: str
    pdp_id: str
    status: str
    reason_code: str
    resolution: str | None
    features: dict


class ReviewsOut(BaseModel):
    open_count: int
    reviews: list[ReviewOut]


class ResolveReviewIn(BaseModel):
    resolution: str  # "accept" | "reject"


class AddonOut(BaseModel):
    addon: str
    held: bool
    included_in_tier: bool
    subscribed: bool
    tier: str
    price: dict


def _rule_out(row) -> GroupRuleOut:
    return GroupRuleOut(
        id=str(row.id),
        source_id=str(row.source_id),
        predicate_kind=row.predicate_kind,
        predicate_value=row.predicate_value,
        enabled=row.enabled,
        last_resolved_at=row.last_resolved_at.isoformat() if row.last_resolved_at else None,
    )


def _review_out(row) -> ReviewOut:
    return ReviewOut(
        id=str(row.id),
        source_id=str(row.source_id),
        pdp_id=str(row.pdp_id),
        status=row.status,
        reason_code=row.reason_code,
        resolution=row.resolution,
        features=row.features or {},
    )


# --- group rules ------------------------------------------------------------------------------
@router.put("/{store_id}/sources/{source_id}/group-rule", response_model=GroupRuleOut)
def put_group_rule(
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    payload: GroupRuleIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> GroupRuleOut:
    """Create (or re-place) the group rule on a source — one rule per source, the add-on gated."""
    try:
        addon_entitlements.assert_addon(db, store_id=store_id)
    except addon_entitlements.AddonRequired as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=exc.payload()) from exc
    try:
        row = group_rule_service.create_group_rule(
            db,
            store_id=store_id,
            source_id=source_id,
            user_id=ctx.user.id,
            predicate_kind=payload.predicate_kind,
            predicate_value=payload.predicate_value,
        )
    except group_rule_service.GroupRuleError as exc:
        raise _rule_error(exc) from exc
    return _rule_out(row)


@router.get("/{store_id}/group-rules", response_model=GroupRulesOut)
def list_group_rules(
    store_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> GroupRulesOut:
    """This store's group rules."""
    return GroupRulesOut(
        rules=[_rule_out(r) for r in group_rule_service.list_group_rules(db, store_id=store_id)]
    )


@router.delete("/{store_id}/group-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_group_rule(
    store_id: uuid.UUID,
    rule_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> None:
    """Remove a group rule. Existing source↔PDP links survive it."""
    try:
        group_rule_service.delete_group_rule(db, store_id=store_id, rule_id=rule_id)
    except group_rule_service.GroupRuleError as exc:
        raise _rule_error(exc) from exc


@router.post("/{store_id}/group-rules/{rule_id}/resolve", response_model=MembershipOut)
def resolve_group_rule(
    store_id: uuid.UUID,
    rule_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> MembershipOut:
    """Re-evaluate the rule against the platform filter API now — a new match auto-inherits."""
    try:
        addon_entitlements.assert_addon(db, store_id=store_id)
    except addon_entitlements.AddonRequired as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=exc.payload()) from exc
    try:
        rule = group_rule_service.get_group_rule(db, store_id=store_id, rule_id=rule_id)
    except group_rule_service.GroupRuleError as exc:
        raise _rule_error(exc) from exc
    store = _store(db, store_id)
    adapter = _adapter_for(store.platform)
    result = group_rule_service.resolve_group_membership(
        db, store_id=store_id, rule=rule, adapter=adapter
    )
    return MembershipOut(
        rule_id=str(result.rule_id),
        source_id=str(result.source_id),
        matched_product_ids=list(result.matched_product_ids),
        entries=[
            MembershipEntryOut(
                platform_product_id=e.platform_product_id,
                outcome=e.outcome.value,
                pdp_id=str(e.pdp_id) if e.pdp_id else None,
            )
            for e in result.entries
        ],
        member_pdp_ids=[str(i) for i in result.member_pdp_ids],
    )


# --- needs-review queue -----------------------------------------------------------------------
@router.get("/{store_id}/relevance/reviews", response_model=ReviewsOut)
def list_reviews(
    store_id: uuid.UUID,
    open_only: bool = True,
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> ReviewsOut:
    """The needs-review queue an uncertain relevance verdict lands in (never silently skipped)."""
    rows = relevance_service.list_reviews(db, store_id=store_id, open_only=open_only)
    open_rows = relevance_service.list_reviews(db, store_id=store_id, open_only=True)
    return ReviewsOut(open_count=len(open_rows), reviews=[_review_out(r) for r in rows])


@router.post("/{store_id}/relevance/reviews/{review_id}/resolve", response_model=ReviewOut)
def resolve_review(
    store_id: uuid.UUID,
    review_id: uuid.UUID,
    payload: ResolveReviewIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> ReviewOut:
    """Resolve one review with a human's accept/reject — the authority the model lacked."""
    try:
        resolution = relevance_service.Outcome(payload.resolution)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"reason": "unknown_resolution"},
        ) from exc
    try:
        row = relevance_service.resolve_review(
            db,
            store_id=store_id,
            review_id=review_id,
            resolution=resolution,
            user_id=ctx.user.id,
        )
    except relevance_service.ReviewNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail={"reason": "review_not_found"}
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"reason": "invalid_resolution"},
        ) from exc
    return _review_out(row)


# --- the add-on subscription ------------------------------------------------------------------
@router.get("/{store_id}/addons/external-sources", response_model=AddonOut)
def get_addon(
    store_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> AddonOut:
    """The add-on's state — held?, bundled?, subscribed?, and the price behind its flag."""
    return AddonOut(**addon_entitlements.addon_view(db, store_id=store_id))


@router.post("/{store_id}/addons/external-sources/subscribe", response_model=AddonOut)
def subscribe_addon(
    store_id: uuid.UUID,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> AddonOut:
    """Subscribe this store to the external-source add-on (idempotent; no card taken)."""
    addon_service.subscribe_addon(db, store_id=store_id, user_id=ctx.user.id)
    return AddonOut(**addon_entitlements.addon_view(db, store_id=store_id))


@router.post("/{store_id}/addons/external-sources/cancel", response_model=AddonOut)
def cancel_addon(
    store_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> AddonOut:
    """Cancel the store's add-on subscription (idempotent; the row is kept, flagged cancelled)."""
    addon_service.cancel_addon(db, store_id=store_id)
    return AddonOut(**addon_entitlements.addon_view(db, store_id=store_id))


__all__ = ["router"]
