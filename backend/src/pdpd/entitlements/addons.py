"""The add-on entitlement — **does this store hold the external-source add-on?** (issue #99).

:mod:`pdpd.entitlements.authority` answers *what a tier entitles*. An **add-on** is orthogonal to
the tier: the external-source feature (group rules, watches, the relevance cascade) is a per-store
subscription (:class:`pdpd.db.models.group_rules.StoreAddonSubscription`), **bundled in tier 3**
(:data:`pdpd.billing.addon_config.BUNDLED_TIERS`). A store holds the add-on if **either** is true:

* its **effective tier bundles** it (tier 3, or the trial while it lasts — resolved through the
  same :func:`pdpd.entitlements.authority.resolve_tier` every gate reads, so an expired trial is
  *not* bundled, exactly as it is refused every other paid ability); **or**
* it carries an **active** subscription row.

This is the one place the two are combined, for the same reason the tier authority is the one place
a capability is granted: a second opinion about whether a store may use the feature is a place for
the two to disagree, and the merchant finds the disagreement. Every external-source surface calls
:func:`assert_addon` (or :func:`has_addon`), and nothing else decides.

The refusal is a **code** (D-023), and it names the two remedies that satisfy it — subscribe, or
upgrade to the bundling tier — so the client can tell the merchant something actionable without the
server composing a sentence.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.billing import addon_config
from pdpd.db.models.group_rules import StoreAddonSubscription
from pdpd.db.models.identity import Store
from pdpd.entitlements import authority

__all__ = [
    "ADDON_NOT_SUBSCRIBED",
    "REMEDY_SUBSCRIBE_ADDON",
    "REMEDY_UPGRADE_TIER",
    "AddonRequired",
    "addon_included_in_tier",
    "has_addon",
    "assert_addon",
    "addon_view",
]

#: The refusal code for a store that holds neither a bundling tier nor an active subscription.
ADDON_NOT_SUBSCRIBED = "addon_not_subscribed"

#: Remedy codes — the satisfiable half of the refusal.
REMEDY_SUBSCRIBE_ADDON = "subscribe_addon"
REMEDY_UPGRADE_TIER = "upgrade_tier"


class AddonRequired(Exception):
    """The external-source add-on is not held by this store — carried as data (codes only)."""

    def __init__(self, *, addon: str, tier: str) -> None:
        super().__init__(ADDON_NOT_SUBSCRIBED)
        self.code = ADDON_NOT_SUBSCRIBED
        self.addon = addon
        self.tier = tier
        self.remedies = (REMEDY_SUBSCRIBE_ADDON, REMEDY_UPGRADE_TIER)

    def payload(self) -> dict:
        """The wire shape: codes only, no prose (D-023)."""
        return {
            "error": self.code,
            "addon": self.addon,
            "tier": self.tier,
            "remedies": list(self.remedies),
        }


def addon_included_in_tier(tier: str | None) -> bool:
    """Whether ``tier`` bundles the external-source add-on (tier 3 / trial) — planning 05."""
    return (tier or "") in addon_config.BUNDLED_TIERS


def _active_subscription(db: DbSession, *, store_id: uuid.UUID) -> StoreAddonSubscription | None:
    return db.scalar(
        select(StoreAddonSubscription).where(
            StoreAddonSubscription.store_id == store_id,
            StoreAddonSubscription.addon == addon_config.EXTERNAL_SOURCES_ADDON,
            StoreAddonSubscription.status == "active",
        )
    )


def has_addon(db: DbSession, *, store_id: uuid.UUID, now: dt.datetime | None = None) -> bool:
    """Whether this store holds the external-source add-on — bundled-in-tier **or** subscribed.

    Both halves resolve through the effective tier, so a store on an expired trial is neither
    bundled (the trial has run out) nor accidentally granted — it holds the add-on only if it has a
    live subscription row of its own.
    """
    store = db.get(Store, store_id)
    if store is None:
        return False
    tier = authority.resolve_tier(store, now=now)
    if addon_included_in_tier(tier):
        return True
    return _active_subscription(db, store_id=store_id) is not None


def assert_addon(db: DbSession, *, store_id: uuid.UUID, now: dt.datetime | None = None) -> None:
    """Grant the external-source add-on, else raise :class:`AddonRequired`. **The gate.**"""
    if has_addon(db, store_id=store_id, now=now):
        return
    store = db.get(Store, store_id)
    tier = authority.resolve_tier(store, now=now) if store is not None else "free"
    raise AddonRequired(addon=addon_config.EXTERNAL_SOURCES_ADDON, tier=tier)


def addon_view(db: DbSession, *, store_id: uuid.UUID, now: dt.datetime | None = None) -> dict:
    """Everything a client needs to render the add-on's state — held?, why, the placeholder price.

    The price rides as **data behind a flag**: ``price.is_placeholder`` is True, and the client
    renders "pricing not finalized", never the number as decided (D-024). ``included_in_tier`` tells
    a tier-3 store its add-on is bundled so no separate subscription is offered.
    """
    store = db.get(Store, store_id)
    tier = authority.resolve_tier(store, now=now) if store is not None else "free"
    sub = _active_subscription(db, store_id=store_id)
    pricing = addon_config.addon_pricing()
    return {
        "addon": addon_config.EXTERNAL_SOURCES_ADDON,
        "held": has_addon(db, store_id=store_id, now=now),
        "included_in_tier": addon_included_in_tier(tier),
        "subscribed": sub is not None,
        "tier": tier,
        "price": {
            "monthly_micros": pricing.monthly_micros,
            "is_placeholder": pricing.is_placeholder,
        },
    }
