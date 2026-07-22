"""Tier and entitlement endpoints (spec 01 §19, spec 06 §1/§2).

Three routes, all store-scoped, because the tier is on the **store** (spec 01 §19):

* ``GET  /stores/{id}/entitlements`` — what this store may do, as codes and counts. Any member may
  read it; it is what the client renders from. It is **not** what stops anything: every gated
  route asks :func:`pdpd.entitlements.authority.assert_entitled` on the request itself, so a client
  that lied about this payload would draw itself a button that still gets a 403.
* ``POST /stores/{id}/tier`` — move this store between tiers. Admin-only, CSRF-gated. Upgrade and
  downgrade are the same call, and a downgrade **deletes nothing**: the record stays and the
  abilities go (spec 01 §19). Binding a paid tier to a subscription is later M7 work; this is the
  mechanism the ladder stands on, and it is deliberately separable from the payment.
* ``POST /stores/{id}/tier/trial`` — pull the 30-day trial. Once per **account**, forever; no card.

Every refusal here is the authority's, carried as codes (D-023): the payload names the fact, the
numbers behind it and the remedies that would satisfy it, and the client writes the sentence.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    entitlement_error,
    get_db,
    require_admin,
    require_csrf,
    require_membership,
)
from pdpd.db.models.identity import StoreUser
from pdpd.entitlements import authority, catalog

router = APIRouter(prefix="/stores", tags=["tiers"])


class EntitlementsOut(BaseModel):
    """What this store may do — codes and counts, never copy."""

    store_id: str
    #: The tier in force right now (an expired trial reads ``free`` here).
    tier: str
    #: The tier the row holds, before expiry is applied — so "trial that ran out" is visible
    #: rather than inferred.
    recorded_tier: str
    paid: bool
    capabilities: list[str]
    #: ``null`` means pdpd holds no ruled limit for this tier — not "infinite by policy".
    seat_limit: int | None
    seats_used: int
    store_limit: int | None
    trial_ends_at: str | None
    trial_available: bool


class TierChangeIn(BaseModel):
    tier: str


@router.get("/{store_id}/entitlements", response_model=EntitlementsOut)
def get_entitlements(
    store_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> EntitlementsOut:
    """This store's entitlements. Any member may read them — knowing what you hold is not a
    privilege, and the payload is codes, not copy."""
    return EntitlementsOut(**authority.store_entitlement_view(db, store_id=store_id))


@router.post("/{store_id}/tier", response_model=EntitlementsOut)
def set_tier(
    store_id: uuid.UUID,
    payload: TierChangeIn,
    ctx: AuthContext = Depends(current_session),
    _admin: StoreUser = Depends(require_admin),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> EntitlementsOut:
    """Move this store to another tier — **the same call in both directions**.

    A downgrade is not a special case here and has no cleanup branch: the handler changes a column
    and writes an audit row. The store keeps every version, every metric and every ledger row it
    had a moment ago; what it loses is what :mod:`pdpd.entitlements.catalog` no longer grants.
    """
    try:
        authority.change_tier(db, store_id=store_id, tier=payload.tier, user_id=ctx.user.id)
    except authority.UnknownTier as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": authority.UNKNOWN_TIER, "known_tiers": list(catalog.KNOWN_TIERS)},
        ) from exc
    db.flush()
    return EntitlementsOut(**authority.store_entitlement_view(db, store_id=store_id))


@router.post(
    "/{store_id}/tier/trial",
    response_model=EntitlementsOut,
    status_code=status.HTTP_201_CREATED,
)
def start_trial(
    store_id: uuid.UUID,
    ctx: AuthContext = Depends(current_session),
    _admin: StoreUser = Depends(require_admin),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> EntitlementsOut:
    """Pull the 30-day trial for this store. Once per account, forever; no card (spec 01 §19)."""
    try:
        authority.start_trial(db, store_id=store_id, user_id=ctx.user.id)
    except authority.EntitlementDenied as exc:
        raise entitlement_error(exc) from exc
    db.flush()
    return EntitlementsOut(**authority.store_entitlement_view(db, store_id=store_id))
