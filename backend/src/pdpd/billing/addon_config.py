"""The external-source add-on's price — a **placeholder** Ry sets, never rendered as decided (#99).

Planning 05 / spec 01 §16. The external-source feature (group rules, watches, the relevance cascade)
is sold as a **per-store add-on subscription**. Its price — **$10 / store / month** — is a
*placeholder*: a number chosen so the plumbing has something to carry, **not** a decided price
(Ry, honesty rule D-024). It is **bundled in tier 3** (a tier-3 / trial store holds the add-on with
no separate charge).

The whole point of this module is the :attr:`AddonPricing.is_placeholder` flag. Everything that
surfaces a price reads it and refuses to render the number as a decided one — exactly as the Terms
attestation carries its own placeholder flag (:mod:`pdpd.sources.attestation`). A merchant is never
shown "$10/mo" as though pdpd had committed to it; the client renders "pricing not finalized" from
the flag, and the number rides only as data behind it.

**Bundled-in-tier is not priced here** — it is an *entitlement* fact
(:mod:`pdpd.entitlements.addons` reads :data:`BUNDLED_TIERS`). This module owns only the money.
"""

from __future__ import annotations

from dataclasses import dataclass

from pdpd.billing import pricing
from pdpd.billing.money import usd_to_micros

__all__ = [
    "EXTERNAL_SOURCES_ADDON",
    "PLACEHOLDER_MONTHLY_USD",
    "BUNDLED_TIERS",
    "AddonPricing",
    "addon_pricing",
]

#: The one add-on this build sells — the external-source feature set (group rules, watches,
#: relevance). A short machine handle, stored on ``store_addon_subscription.addon``.
EXTERNAL_SOURCES_ADDON = "external_sources"

#: The **placeholder** monthly price. A string, converted to micro-USD with no float rounding, and
#: never rendered as a decided number — the :attr:`AddonPricing.is_placeholder` flag says so.
PLACEHOLDER_MONTHLY_USD = "10"

#: The tiers that **bundle** the add-on: a store on one holds the feature without a separate
#: subscription. Tier 3 (and the trial, which *is* tier 3 for 30 days) — planning 05.
BUNDLED_TIERS: frozenset[str] = frozenset({pricing.TIER_3, pricing.TRIAL})


@dataclass(frozen=True)
class AddonPricing:
    """The add-on's money policy — the price, its billing scale, and the placeholder flag."""

    addon: str
    monthly_micros: int
    #: **Always True in this build.** The price is not decided; no surface may render it as such.
    is_placeholder: bool
    bundled_tiers: frozenset[str]


def addon_pricing() -> AddonPricing:
    """The external-source add-on's placeholder pricing — the one source of the number and the flag.

    Deliberately a placeholder (``is_placeholder=True``): the honesty rule forbids rendering $10/mo
    as decided, so this returns the number *and* the flag that keeps any surface from presenting it
    as a commitment. When counsel/Ry sets the real price, the constant and the flag change here, in
    one place.
    """
    return AddonPricing(
        addon=EXTERNAL_SOURCES_ADDON,
        monthly_micros=usd_to_micros(PLACEHOLDER_MONTHLY_USD),
        is_placeholder=True,
        bundled_tiers=BUNDLED_TIERS,
    )
