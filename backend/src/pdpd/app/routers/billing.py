"""Spend controls, usage, and credit purchase (spec 01 §15, spec 06 §1 *settings/usage*).

The product surface of §15: *"today's spend always visible; a Usage section in settings (spend
today / month-to-date, against which caps, on what)"*, plus the pre-buy that funds it.

* ``GET  /stores/{id}/billing/usage`` — balance, both caps, spend in both windows, the unit price,
  and how many pages the remaining headroom pays for. Every field is summed or counted from
  ``credit_ledger``; there is no stored balance to disagree with it.
* ``PUT  /stores/{id}/billing/caps`` — the merchant's brake. Zero is refused (never zero, never
  unset — planning 05 §6), and so is a monthly cap below the daily one.
* ``POST /stores/{id}/billing/caps/remove`` — the *deliberate act* of spec 03 §5, recorded with
  who and when. Admin-only, because turning off a store's brake is not a per-seat decision.
* ``POST /stores/{id}/billing/credits/checkout`` — start a credit pre-buy at 25% off.
* ``POST /billing/webhooks/stripe`` — the provider's completion. **Not session-authenticated**: as
  with the platform webhook (spec 06 §4), the signature *is* the authentication. A bad signature
  is 401 and stores nothing; a replay is an idempotent 200.

Caps and purchases are **admin** surfaces; usage is readable by any member of the store, because
"today's spend always visible" is a promise to the person spending it.
"""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session as DbSession

from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    desktop_only,
    get_db,
    require_admin,
    require_capability,
    require_csrf,
    require_membership,
)
from pdpd.billing import rebate_config, stripe
from pdpd.billing.money import format_usd
from pdpd.db.models.identity import Store
from pdpd.entitlements import catalog as entitlements
from pdpd.stores import credit_purchase as purchase_service
from pdpd.stores import credits as credit_service

router = APIRouter(prefix="", tags=["billing"])

#: The keyring entry holding the endpoint signing secret. Created on first use so a fresh
#: instance has a working (test-mode) webhook without a manual setup step.
WEBHOOK_SECRET_KEY = "stripe_webhook_secret"

#: The Stripe event types that mean "the money moved". Anything else is acknowledged and ignored —
#: an unknown event is not an error, and it is certainly not a reason to credit a balance.
_COMPLETION_EVENTS = ("checkout.session.completed", "checkout.session.async_payment_succeeded")


# --- schemas -----------------------------------------------------------------------------------
class CapWindowOut(BaseModel):
    window: str
    cap_micros: int
    cap_display: str
    spent_micros: int
    spent_display: str
    #: Credit pre-bought inside this window, which raises the window's ceiling by that amount
    #: (:class:`pdpd.stores.credits.CapStatus`). Shown because ``headroom`` below is measured
    #: against ``cap + funded``, so a merchant seeing headroom above ``cap − spent`` can see why.
    funded_micros: int
    funded_display: str
    headroom_micros: int


class UsageOut(BaseModel):
    """The Usage section of settings — spend today, month to date, against which caps."""

    store_id: str
    tier: str | None
    unit_price_micros: int
    unit_price_display: str
    balance_micros: int
    balance_display: str
    caps_removed: bool
    daily: CapWindowOut
    monthly: CapWindowOut
    #: Whole pages the tighter cap's headroom still pays for. ``None`` when caps are removed —
    #: absent because there is no limit to state, never a large number pdpd made up.
    pages_affordable: int | None


class RebateOut(BaseModel):
    """The usage-rebate program for this store — **codes and measured numbers, no placeholder**.

    When ``configured`` is ``false`` there is no ``rate_bps`` and no projected amount: pdpd was told
    of no rate, so it states none, and the client says *"no rebate program is configured"* rather
    than render the spec's placeholder as a decided price (D-023, spec 01 §15). When it is ``true``
    the rate is Ry's decided number and the projection is measured against this month's real spend.
    """

    store_id: str
    configured: bool
    #: The current (in-progress) UTC month the projection measures, ``YYYY-MM``.
    month: str
    measured_spend_micros: int
    measured_spend_display: str
    #: Present only when ``configured`` — the decided rate the current spend qualifies for.
    rate_bps: int | None = None
    #: Present only when ``configured`` — what this month's spend would earn back at today's total.
    projected_rebate_micros: int | None = None
    projected_rebate_display: str | None = None


class CapsIn(BaseModel):
    daily_micros: int | None = Field(default=None, ge=1)
    monthly_micros: int | None = Field(default=None, ge=1)


class CheckoutIn(BaseModel):
    #: How much *credit* to buy, in micro-USD. The price is 25% less (planning 05 §4).
    credit_micros: int = Field(gt=0)


class CheckoutOut(BaseModel):
    purchase_id: str
    provider: str
    provider_session_id: str
    checkout_url: str | None
    credit_micros: int
    credit_display: str
    amount_micros: int
    amount_display: str
    status: str


# --- helpers ----------------------------------------------------------------------------------
def _cap_out(status_: credit_service.CapStatus) -> CapWindowOut:
    return CapWindowOut(
        window=status_.window,
        cap_micros=status_.cap_micros,
        cap_display=format_usd(status_.cap_micros),
        spent_micros=status_.spent_micros,
        spent_display=format_usd(status_.spent_micros),
        funded_micros=status_.funded_micros,
        funded_display=format_usd(status_.funded_micros),
        headroom_micros=status_.headroom_micros,
    )


def _usage_out(spend: credit_service.StoreSpend) -> UsageOut:
    return UsageOut(
        store_id=str(spend.store_id),
        tier=spend.tier,
        unit_price_micros=spend.unit_price_micros,
        unit_price_display=format_usd(spend.unit_price_micros),
        balance_micros=spend.balance_micros,
        balance_display=format_usd(spend.balance_micros),
        caps_removed=spend.caps_removed,
        daily=_cap_out(spend.daily),
        monthly=_cap_out(spend.monthly),
        pages_affordable=spend.pages_affordable(),
    )


def _gateway(request: Request) -> stripe.PaymentGateway:
    """The instance's payment gateway.

    The stub until the go-live batch — pdpd holds no live key and this seam is the one place that
    would change when it does.
    """
    gateway = getattr(request.app.state, "payment_gateway", None)
    if gateway is None:
        gateway = stripe.StubPaymentGateway()
        request.app.state.payment_gateway = gateway
    return gateway


def _webhook_secret(request: Request) -> str:
    """The endpoint signing secret, from the data directory's keyring (spec 02 §7)."""
    return request.app.state.seams.secrets.get_or_create(WEBHOOK_SECRET_KEY)


def _ladders(request: Request) -> rebate_config.BillingLadders:
    """This instance's Ry-editable rebate + bundle ladders (empty by default)."""
    ladders = getattr(request.app.state, "billing_ladders", None)
    if ladders is None:
        ladders = rebate_config.BillingLadders()
        request.app.state.billing_ladders = ladders
    return ladders


# --- usage & caps ------------------------------------------------------------------------------
@router.get("/stores/{store_id}/billing/usage", response_model=UsageOut)
def read_usage(
    store_id: uuid.UUID,
    _membership=Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> UsageOut:
    """Spend today, month to date, against which caps, and what is left (spec 01 §15)."""
    if db.get(Store, store_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="unknown store")
    spend = credit_service.store_spend(db, store_id=store_id)
    db.commit()  # the caps row is created on first read; it is not a read-only fact
    return _usage_out(spend)


@router.get("/stores/{store_id}/billing/rebate", response_model=RebateOut)
def read_rebate(
    store_id: uuid.UUID,
    request: Request,
    _membership=Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> RebateOut:
    """The usage-rebate program and this month's projection (spec 01 §15).

    A read-only preview: it measures the store's month-to-date metered spend and, **only if Ry has
    configured a ladder**, states the rate and the projected rebate. With no ladder it returns
    ``configured=false`` and no rate — the placeholder in the spec is never materialised here.
    """
    if db.get(Store, store_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="unknown store")
    ladders = _ladders(request)
    start, end = credit_service.month_window()
    spend = credit_service.metered_spend_micros(db, store_id=store_id, since=start, until=end)
    body = RebateOut(
        store_id=str(store_id),
        configured=ladders.rebate_configured,
        month=start.strftime("%Y-%m"),
        measured_spend_micros=spend,
        measured_spend_display=format_usd(spend),
    )
    if ladders.rebate_configured:
        rate = rebate_config.rebate_rate_bps(ladders, spend_micros=spend)
        projected = rebate_config.rebate_micros(ladders, spend_micros=spend)
        body = body.model_copy(
            update={
                "rate_bps": rate,
                "projected_rebate_micros": projected,
                "projected_rebate_display": format_usd(projected),
            }
        )
    return body


@router.put(
    "/stores/{store_id}/billing/caps",
    response_model=UsageOut,
    dependencies=[Depends(require_csrf), Depends(desktop_only)],
)
def set_caps(
    store_id: uuid.UUID,
    payload: CapsIn,
    _admin=Depends(require_admin),
    ctx: AuthContext = Depends(current_session),
    db: DbSession = Depends(get_db),
) -> UsageOut:
    """Adjust the daily/monthly caps. Never zero, never unset (planning 05 §6)."""
    try:
        credit_service.set_spend_caps(
            db,
            store_id=store_id,
            daily_micros=payload.daily_micros,
            monthly_micros=payload.monthly_micros,
            user_id=ctx.user.id,
        )
    except credit_service.CapError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    spend = credit_service.store_spend(db, store_id=store_id)
    db.commit()
    return _usage_out(spend)


@router.post(
    "/stores/{store_id}/billing/caps/remove",
    response_model=UsageOut,
    dependencies=[Depends(require_csrf), Depends(desktop_only)],
)
def remove_caps(
    store_id: uuid.UUID,
    _admin=Depends(require_admin),
    ctx: AuthContext = Depends(current_session),
    db: DbSession = Depends(get_db),
) -> UsageOut:
    """Turn the brake off — the deliberate, recorded act of spec 03 §5."""
    credit_service.remove_spend_caps(db, store_id=store_id, user_id=ctx.user.id)
    spend = credit_service.store_spend(db, store_id=store_id)
    db.commit()
    return _usage_out(spend)


# --- credit purchase ---------------------------------------------------------------------------
@router.post(
    "/stores/{store_id}/billing/credits/checkout",
    response_model=CheckoutOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(require_csrf),
        Depends(desktop_only),
        # Credit funds the meter, and nothing on the free tier meters — so the pre-buy door is
        # closed there rather than opening onto a balance that could never be spent.
        Depends(require_capability(entitlements.CREDIT_PREBUY)),
    ],
)
def start_credit_checkout(
    store_id: uuid.UUID,
    payload: CheckoutIn,
    request: Request,
    _admin=Depends(require_admin),
    ctx: AuthContext = Depends(current_session),
    db: DbSession = Depends(get_db),
) -> CheckoutOut:
    """Start a credit pre-buy. Nothing is credited until the provider says the money moved."""
    try:
        purchase = purchase_service.start_checkout(
            db,
            store_id=store_id,
            user_id=ctx.user.id,
            gateway=_gateway(request),
            credit_micros=payload.credit_micros,
            # A larger bundle earns a deeper discount only where Ry configured a rung; otherwise
            # this resolves to the ruled 25% floor and prices exactly as M6 did (issue #89).
            discount_bps=rebate_config.prebuy_discount_bps(
                _ladders(request), credit_micros=payload.credit_micros
            ),
        )
    except stripe.LiveModeRefused as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except purchase_service.PurchaseError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    out = CheckoutOut(
        purchase_id=str(purchase.id),
        provider=purchase.provider,
        provider_session_id=purchase.provider_session_id,
        checkout_url=purchase.checkout_url,
        credit_micros=purchase.credit_micros,
        credit_display=format_usd(purchase.credit_micros),
        amount_micros=purchase.amount_micros,
        amount_display=format_usd(purchase.amount_micros),
        status=purchase.status,
    )
    db.commit()
    return out


@router.post("/billing/webhooks/stripe")
async def stripe_webhook(
    request: Request,
    db: DbSession = Depends(get_db),
) -> dict:
    """Apply a provider completion — signature-verified, idempotent (planning 05 §1).

    * bad or stale signature → **401**, nothing stored;
    * an event type pdpd does not act on → **200**, ``ignored``;
    * first delivery of a completion → **200**, ``credited``;
    * a replay (the provider retries by design) → **200**, ``duplicate``, balance unchanged.
    """
    # The signature is over the **raw bytes** the provider sent. Re-serializing a parsed body
    # changes whitespace and key order, and every one of those changes breaks the HMAC — so the
    # body is read once, verified, and only then parsed.
    body = await request.body()
    try:
        stripe.verify_signature(
            body,
            request.headers.get(stripe.SIGNATURE_HEADER),
            _webhook_secret(request),
        )
    except stripe.SignatureInvalid as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    try:
        event = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="webhook body is not JSON"
        ) from exc

    event_type = str(event.get("type") or "")
    if event_type not in _COMPLETION_EVENTS:
        return {"status": "ignored", "type": event_type}

    event_id = str(event.get("id") or "")
    session_id = str(((event.get("data") or {}).get("object") or {}).get("id") or "")
    if not event_id or not session_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="webhook event carries no event id or no checkout session id",
        )
    try:
        result = purchase_service.apply_completed_event(
            db,
            event_id=event_id,
            session_id=session_id,
            livemode=bool(event.get("livemode")),
        )
    except stripe.LiveModeRefused as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except purchase_service.UnknownSession as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    payload = {
        "status": result.status,
        "purchase_id": str(result.purchase.id),
        "credited_micros": result.credited_micros,
    }
    db.commit()
    return payload
