"""The meter's arithmetic — **one function, two callers** (spec 01 §15, planning 05 §2/§3/§6).

Spec 01 §15 states a requirement that reads like a UI note and is actually an architectural one:

> The bulk pre-flight estimate and the cap forecast are the same numbers.

Two implementations of "what will this run cost" that *agree today* are a defect waiting to
happen, so there is one: :func:`charge_micros`. The pre-run forecast calls it with the planned
page count; the meter calls it, per page, with ``1``. That is why
``forecast == sum(per-page debits)`` is provable rather than asserted — and the test that proves
it (``test_billing_arithmetic``) reverts to a second formula to show it can fail.

**What ticks.** One PDP successfully published in a bulk run (planning 05 §2). Not the pre-flight
read, not a flagged-or-skipped page, not the confidence sample. The unit price is the store's
tier's:

=========  ==========================  ================
tier       price per published PDP     daily cap default
=========  ==========================  ================
1 / 2      $0.010                      $50
3          $0.005                      $100
trial      $0.005                      $100
free       $0.010                      $50
=========  ==========================  ================

``trial`` is tier 3 by rule (spec 01 §19). ``free`` never meters at all — nothing on the free path
publishes through pdpd — so its row exists only to seed a cap and is deliberately the dearest.

These are **ruled launch values** (Ry, 2026-07-17, planning 05 §3/§6) — a policy table, not a
measurement, which is why they are constants with a citation rather than numbers computed from
anything. An unknown or absent tier is priced at the **highest** unit price pdpd charges: a store
whose tier pdpd cannot read must never be under-forecast, because the forecast is the number the
user decides against.
"""

from __future__ import annotations

from dataclasses import dataclass

from pdpd.billing.money import MICROS_PER_USD, usd_to_micros

__all__ = [
    "FREE",
    "TRIAL",
    "TIER_1",
    "TIER_2",
    "TIER_3",
    "PRE_BUY_DISCOUNT_NUMERATOR",
    "PRE_BUY_DISCOUNT_DENOMINATOR",
    "TierPricing",
    "BPS_DIVISOR",
    "pricing_for",
    "unit_price_micros",
    "charge_micros",
    "pages_affordable",
    "pre_buy_price_micros",
    "credits_for_payment_micros",
    "price_at_discount_micros",
    "credits_at_discount_micros",
]

#: One basis point is 1/10,000; a whole rate is 10,000 bps. The divisor of every bps computation,
#: defined here (the money module) so the rebate/bundle ladders in :mod:`pdpd.billing.rebate_config`
#: read it rather than restate it.
BPS_DIVISOR = 10_000

#: The two non-numbered tiers of spec 01 §19. They are named here, beside the numbered ones, so
#: **every tier string pdpd knows is defined in one module**; what each one *entitles* is
#: :mod:`pdpd.entitlements.catalog`'s business, and what each one *costs* is this module's.
FREE = "free"
TRIAL = "trial"
TIER_1 = "tier_1"
TIER_2 = "tier_2"
TIER_3 = "tier_3"


@dataclass(frozen=True)
class TierPricing:
    """One tier's ruled money policy (planning 05 §3/§6)."""

    tier: str
    #: Micro-USD charged for one PDP successfully published in a bulk run.
    unit_price_micros: int
    #: Default daily / monthly spend caps in micro-USD. Never null, never zero (spec 03 §5).
    default_daily_cap_micros: int
    default_monthly_cap_micros: int


_TIER_1_2 = (
    usd_to_micros("0.01"),
    usd_to_micros("50"),
    usd_to_micros("1000"),
)
_TIER_3 = (
    usd_to_micros("0.005"),
    usd_to_micros("100"),
    usd_to_micros("2000"),
)

_PRICING: dict[str, TierPricing] = {
    TIER_1: TierPricing(TIER_1, *_TIER_1_2),
    TIER_2: TierPricing(TIER_2, *_TIER_1_2),
    TIER_3: TierPricing(TIER_3, *_TIER_3),
    # The trial **is** tier 3 for 30 days (spec 01 §19), so it is priced and capped as tier 3 —
    # here, once, rather than by every caller remembering to translate it.
    TRIAL: TierPricing(TRIAL, *_TIER_3),
    # Free never meters: pdpd does not publish on the free tier, the merchant does
    # (:mod:`pdpd.clipboard`), so no free page ever reaches :func:`charge_micros`. The row exists
    # so that a free store still has non-null cap defaults to seed ``spend_cap`` from, and it
    # carries the **dearest** unit price for the same reason the fallback does: a number pdpd
    # would only ever use by mistake must not be the cheap one.
    FREE: TierPricing(FREE, *_TIER_1_2),
}

#: The tier an unknown/absent tier string is priced at. **Deliberately the dearest**: a store whose
#: tier pdpd cannot read is forecast high and capped low, so the unknown never costs the user more
#: than they were shown.
_FALLBACK = _PRICING[TIER_1]

#: Pre-buy discount: 25% off is the floor (planning 05 §3/§4). Kept as an exact rational so the
#: credit a payment buys is integer arithmetic, never ``* 0.75``.
PRE_BUY_DISCOUNT_NUMERATOR = 75
PRE_BUY_DISCOUNT_DENOMINATOR = 100


def pricing_for(tier: str | None) -> TierPricing:
    """The ruled pricing for a store's tier; the dearest tier when the tier is unknown."""
    if tier is None:
        return _FALLBACK
    return _PRICING.get(tier.strip().lower(), _FALLBACK)


def unit_price_micros(tier: str | None) -> int:
    """Micro-USD for **one** PDP successfully published — the meter's unit (planning 05 §2)."""
    return pricing_for(tier).unit_price_micros


def charge_micros(tier: str | None, pages: int) -> int:
    """The charge for ``pages`` successfully published PDPs — **the** money function.

    The forecast calls this with the planned page count and the meter calls it with ``1`` per
    page. Because the unit price is an integer number of micro-USD, ``charge_micros(t, n)`` and
    ``n * charge_micros(t, 1)`` are the same integer for every ``n`` — which is the §15 "same
    numbers" requirement, held by the arithmetic rather than by two code paths being careful.

    A negative page count is a programming error, not a refund: it raises.
    """
    if pages < 0:
        raise ValueError(f"pages must not be negative (got {pages})")
    return unit_price_micros(tier) * pages


def pages_affordable(tier: str | None, headroom_micros: int) -> int:
    """How many whole PDPs ``headroom_micros`` pays for — floor division, never a partial page.

    The floor is the point: a page pdpd cannot pay for in full is a page it must not start, so
    "run to the cap" stops one page early rather than one page over. Negative headroom is zero
    pages, not negative pages.
    """
    if headroom_micros <= 0:
        return 0
    return headroom_micros // unit_price_micros(tier)


def pre_buy_price_micros(credit_micros: int) -> int:
    """What ``credit_micros`` of credit costs at the pre-buy discount (25% off, planning 05 §4).

    Rounded **down**, so the quoted price is never above the exact discounted price — the
    rounding error, at most one micro-USD, falls on pdpd rather than on the merchant.
    """
    if credit_micros <= 0:
        return 0
    return credit_micros * PRE_BUY_DISCOUNT_NUMERATOR // PRE_BUY_DISCOUNT_DENOMINATOR


def credits_for_payment_micros(paid_micros: int) -> int:
    """How much credit a payment of ``paid_micros`` buys at the pre-buy discount.

    The inverse of :func:`pre_buy_price_micros`, rounded **up** for the same reason in the same
    direction: the merchant never receives less credit than they paid for.
    """
    if paid_micros <= 0:
        return 0
    return -(-paid_micros * PRE_BUY_DISCOUNT_DENOMINATOR // PRE_BUY_DISCOUNT_NUMERATOR)


def price_at_discount_micros(credit_micros: int, discount_bps: int) -> int:
    """What ``credit_micros`` of credit costs at a ``discount_bps`` discount — **rounded down**.

    The general form of :func:`pre_buy_price_micros`, which is exactly this at the ruled 25% floor
    (``discount_bps = 2500``): ``credit * 7500 // 10000 == credit * 75 // 100`` for every integer,
    so a bundle ladder that resolves to the floor prices identically to M6's fixed path — it does
    not fork it (:mod:`pdpd.billing.rebate_config`). Rounded down so the quoted price is never above
    the exact discounted price; the at-most-one-micro error falls on pdpd.

    A discount outside ``[0, 10000]`` is a programming error (the config layer clamps rungs to that
    range), not a free-money bug hiding behind a negative price: it raises.
    """
    if not (0 <= discount_bps <= BPS_DIVISOR):
        raise ValueError(f"discount_bps must be in [0, {BPS_DIVISOR}] (got {discount_bps})")
    if credit_micros <= 0:
        return 0
    return credit_micros * (BPS_DIVISOR - discount_bps) // BPS_DIVISOR


def credits_at_discount_micros(paid_micros: int, discount_bps: int) -> int:
    """How much credit a payment of ``paid_micros`` buys at ``discount_bps`` — **rounded up**.

    The inverse of :func:`price_at_discount_micros`, rounded up in the merchant's favour for the
    same reason as :func:`credits_for_payment_micros`. A full (10,000 bps) discount would be credit
    for nothing, which is not a purchase — so the caller (the checkout) never offers 100%.
    """
    if not (0 <= discount_bps < BPS_DIVISOR):
        raise ValueError(f"discount_bps must be in [0, {BPS_DIVISOR}) (got {discount_bps})")
    if paid_micros <= 0:
        return 0
    return -(-paid_micros * BPS_DIVISOR // (BPS_DIVISOR - discount_bps))


#: Re-exported so callers that only need the scale factor do not import two modules.
MICROS_PER_USD = MICROS_PER_USD
