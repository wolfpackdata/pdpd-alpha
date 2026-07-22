"""Tiers and entitlements — **one authority, asked by every gated surface** (spec 01 §19).

Two modules, split by whether they need a database:

* :mod:`pdpd.entitlements.catalog` — pure. What each tier entitles, and the two ruled limits.
* :mod:`pdpd.entitlements.authority` — the store's *effective* tier (trial expiry included), the
  gate itself, and the two writes that move a store between tiers.

The names below are the whole public surface; importing anything else from inside the package is a
sign a second entitlement rule is being written somewhere it should not be.
"""

from pdpd.entitlements.authority import (
    CAPABILITY_NOT_ENTITLED,
    SEAT_LIMIT_REACHED,
    STORE_LIMIT_REACHED,
    TRIAL_ALREADY_USED,
    EntitlementDenied,
    UnknownTier,
    assert_entitled,
    assert_seat_available,
    assert_store_allowed,
    change_tier,
    effective_tier,
    entitlements_for_store,
    is_entitled,
    resolve_tier,
    start_trial,
    store_entitlement_view,
)
from pdpd.entitlements.catalog import (
    BULK_RUN,
    CAPABILITIES,
    CLIPBOARD_PUBLISH,
    CREDIT_PREBUY,
    EDITING,
    FREE,
    KNOWN_TIERS,
    METRICS,
    PAID_TIERS,
    PLATFORM_PUBLISH,
    REVERT,
    TIER_1,
    TIER_2,
    TIER_3,
    TRIAL,
    TRIAL_DAYS,
    VERSION_HISTORY,
    TierEntitlements,
    entitlements_for,
    is_paid_tier,
    money_defaults,
)

__all__ = [
    "BULK_RUN",
    "CAPABILITIES",
    "CAPABILITY_NOT_ENTITLED",
    "CLIPBOARD_PUBLISH",
    "CREDIT_PREBUY",
    "EDITING",
    "EntitlementDenied",
    "FREE",
    "KNOWN_TIERS",
    "METRICS",
    "PAID_TIERS",
    "PLATFORM_PUBLISH",
    "REVERT",
    "SEAT_LIMIT_REACHED",
    "STORE_LIMIT_REACHED",
    "TIER_1",
    "TIER_2",
    "TIER_3",
    "TRIAL",
    "TRIAL_ALREADY_USED",
    "TRIAL_DAYS",
    "TierEntitlements",
    "UnknownTier",
    "VERSION_HISTORY",
    "assert_entitled",
    "assert_seat_available",
    "assert_store_allowed",
    "change_tier",
    "effective_tier",
    "entitlements_for",
    "entitlements_for_store",
    "is_entitled",
    "is_paid_tier",
    "money_defaults",
    "resolve_tier",
    "start_trial",
    "store_entitlement_view",
]
