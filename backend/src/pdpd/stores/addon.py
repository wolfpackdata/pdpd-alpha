"""Subscribe / cancel the per-store external-source add-on (issue #99).

The write half of :mod:`pdpd.entitlements.addons` (which reads). One subscription row per store
(``uq_store_addon_subscription_store``): subscribing a store that already has a row *reactivates*
it rather than raising, and cancelling flips ``status`` to ``cancelled`` and stamps the time — the
row is never deleted, so the history of holding the add-on is not erased by dropping it (the same
"a downgrade deletes nothing" posture the tier authority keeps).

No card is taken here. Until go-live the payment provider is test-mode only; a real add-on charge
is the provider's concern at go-live, and the price it would charge is a **placeholder** either way
(:mod:`pdpd.billing.addon_config`). Subscribing records the *intent to hold the add-on*; the money
is out of scope of this build, exactly as the trial takes no card.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.billing import addon_config
from pdpd.db.models.group_rules import StoreAddonSubscription

__all__ = ["subscribe_addon", "cancel_addon", "get_subscription"]


def get_subscription(db: DbSession, *, store_id: uuid.UUID) -> StoreAddonSubscription | None:
    """This store's add-on subscription row, active or cancelled (``None`` if never subscribed)."""
    return db.scalar(
        select(StoreAddonSubscription).where(
            StoreAddonSubscription.store_id == store_id,
            StoreAddonSubscription.addon == addon_config.EXTERNAL_SOURCES_ADDON,
        )
    )


def subscribe_addon(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    user_id: uuid.UUID | None,
    now: dt.datetime | None = None,
) -> StoreAddonSubscription:
    """Subscribe the store to the external-source add-on (idempotent; reactivates a cancelled row).

    Records intent to hold the add-on; no card is taken (the trial takes none either).
    """
    at = now or dt.datetime.now(dt.UTC)
    row = get_subscription(db, store_id=store_id)
    if row is None:
        row = StoreAddonSubscription(
            store_id=store_id,
            addon=addon_config.EXTERNAL_SOURCES_ADDON,
            status="active",
            started_by=user_id,
            started_at=at,
        )
        db.add(row)
    else:
        row.status = "active"
        row.started_by = user_id
        row.started_at = at
        row.cancelled_at = None
    db.flush()
    return row


def cancel_addon(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    now: dt.datetime | None = None,
) -> StoreAddonSubscription | None:
    """Cancel the store's add-on subscription (idempotent). Returns the row, or ``None`` if absent.

    The row is kept and flagged ``cancelled`` — never deleted — so a store's history of having held
    the add-on survives dropping it.
    """
    row = get_subscription(db, store_id=store_id)
    if row is None:
        return None
    if row.status != "cancelled":
        row.status = "cancelled"
        row.cancelled_at = now or dt.datetime.now(dt.UTC)
        db.flush()
    return row
