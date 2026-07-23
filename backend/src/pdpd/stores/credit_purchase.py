"""Buying credits: start a checkout, then apply the provider's webhook exactly once.

Spec 03 §5 and planning 05 §4 (*"credits sell in larger increments at deeper discounts — 25% off
is the floor"*, *"credits never expire"*). Two functions and one hard property.

**Start** (:func:`start_checkout`) records what the merchant will pay and what credit that buys —
both computed at session creation from :mod:`pdpd.billing.pricing`, and both stored on the
``credit_purchase`` row. The completion re-derives nothing: a price change between the click and
the payment must not re-price a purchase the merchant already agreed to.

**Complete** (:func:`apply_completed_event`) is where the hard property lives: **a payment credits
the ledger exactly once**. Stripe retries deliveries as normal behaviour — a duplicate is the
expected case, not a race — so idempotency is enforced in three places at once:

1. the purchase row is matched by the provider's **session id**, so a delivery for a session pdpd
   never created is refused rather than inventing a purchase;
2. a purchase already ``completed`` returns its existing ledger entry and writes nothing;
3. ``uq_credit_purchase_provider_event`` (partial unique on ``(provider, provider_event_id)``)
   makes a second *event* for the same purchase fail at the database even if two deliveries were
   applied concurrently by two workers.

The credit entry and the purchase's completion commit in **one transaction** (the caller's), so
there is no window in which a purchase is complete and its credit is missing, or the reverse.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy.orm import Session as DbSession

from pdpd.billing import pricing, rebate_config, stripe
from pdpd.billing.money import format_usd
from pdpd.db.models.money import CreditPurchase
from pdpd.stores import credits as credit_service

__all__ = [
    "PurchaseError",
    "UnknownSession",
    "PurchaseResult",
    "start_checkout",
    "apply_completed_event",
]


class PurchaseError(RuntimeError):
    """A credit purchase that cannot be started or applied as asked."""


class UnknownSession(PurchaseError):
    """A completion arrived for a checkout session pdpd has no record of creating."""


@dataclass(frozen=True)
class PurchaseResult:
    """Applying one provider event. ``status`` is ``"credited"`` or ``"duplicate"``."""

    status: str
    purchase: CreditPurchase
    credited_micros: int


def start_checkout(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    user_id: uuid.UUID | None,
    gateway: stripe.PaymentGateway,
    credit_micros: int,
    discount_bps: int | None = None,
) -> CreditPurchase:
    """Create a hosted checkout for ``credit_micros`` of credit at the pre-buy discount.

    ``amount_micros`` is what the merchant pays — ``pricing.price_at_discount_micros`` of the credit
    at ``discount_bps`` — both stored on the row so the invoice and the ledger can be reconciled
    against what was quoted rather than against today's discount.

    ``discount_bps`` defaults to the **ruled 25% floor**, so a caller that passes nothing prices
    exactly as M6 did (``price_at_discount_micros(c, 2500) == pre_buy_price_micros(c)`` for every
    ``c``). A larger-bundle rung from :mod:`pdpd.billing.rebate_config` only ever passes a *deeper*
    discount — this is M6's purchase path with a configurable price, not a fork of it (issue #89).

    Nothing is credited here. The row is ``pending`` until the provider says the money moved,
    because a checkout session is an intention and pdpd does not credit intentions.
    """
    if credit_micros <= 0:
        raise PurchaseError("a credit purchase is for a positive amount of credit")
    bps = rebate_config.PREBUY_FLOOR_DISCOUNT_BPS if discount_bps is None else discount_bps
    amount_micros = pricing.price_at_discount_micros(credit_micros, bps)
    if amount_micros <= 0:
        raise PurchaseError("that much credit rounds to a price of nothing — buy a larger bundle")
    memo = (
        f"pdpd credits — {format_usd(credit_micros)} of credit for "
        f"{format_usd(amount_micros)}. Credits never expire."
    )
    session = gateway.create_checkout_session(
        store_id=store_id,
        amount_micros=amount_micros,
        credit_micros=credit_micros,
        memo=memo,
    )
    stripe.assert_test_mode(livemode=session.livemode)
    purchase = CreditPurchase(
        store_id=store_id,
        created_by=user_id,
        provider=stripe.PROVIDER,
        provider_session_id=session.session_id,
        status="pending",
        amount_micros=amount_micros,
        credit_micros=credit_micros,
        live_mode=session.livemode,
        checkout_url=session.url,
    )
    db.add(purchase)
    db.flush()
    return purchase


def apply_completed_event(
    db: DbSession,
    *,
    event_id: str,
    session_id: str,
    livemode: bool = False,
) -> PurchaseResult:
    """Credit the ledger for a completed checkout — **once**. Flushed, not committed.

    A replay (same event, or a second event for a purchase already completed) returns
    ``"duplicate"`` and writes nothing: the merchant's balance is what it was, which is the whole
    reason the provider is allowed to retry.
    """
    stripe.assert_test_mode(livemode=livemode)

    seen = db.scalar(
        sa.select(CreditPurchase).where(
            CreditPurchase.provider == stripe.PROVIDER,
            CreditPurchase.provider_event_id == event_id,
        )
    )
    if seen is not None:
        # This exact delivery has already been applied.
        return PurchaseResult(status="duplicate", purchase=seen, credited_micros=0)

    purchase = db.scalar(
        sa.select(CreditPurchase).where(
            CreditPurchase.provider == stripe.PROVIDER,
            CreditPurchase.provider_session_id == session_id,
        )
    )
    if purchase is None:
        raise UnknownSession(
            f"no credit purchase for checkout session {session_id!r} — pdpd credits only "
            "sessions it created"
        )
    if purchase.status == "completed":
        # A different event id for a purchase already paid: still exactly one credit.
        return PurchaseResult(status="duplicate", purchase=purchase, credited_micros=0)

    entry = credit_service.record_purchase_credit(
        db,
        store_id=purchase.store_id,
        credit_micros=purchase.credit_micros,
        reference=event_id,
        memo=(
            f"credit pre-buy — {format_usd(purchase.credit_micros)} of credit for "
            f"{format_usd(purchase.amount_micros)}. Credits never expire."
        ),
    )
    purchase.provider_event_id = event_id
    purchase.status = "completed"
    purchase.ledger_entry_id = entry.id
    purchase.completed_at = dt.datetime.now(dt.UTC)
    db.flush()
    return PurchaseResult(
        status="credited", purchase=purchase, credited_micros=purchase.credit_micros
    )
