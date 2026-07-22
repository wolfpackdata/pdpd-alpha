"""The entitlement authority — **the one place a capability is granted or refused**.

:mod:`pdpd.entitlements.catalog` says what a tier entitles. This module says what a *store* is
entitled to, which is the same question plus two facts only the database holds: the store's tier,
and whether a trial has run out. Every gated surface in pdpd calls
:func:`assert_entitled` (usually through
:func:`pdpd.auth.dependencies.require_capability`), and nothing else decides.

Why one place, stated plainly: an entitlement rule copied into an endpoint is a rule that will be
copied *wrong* into the next endpoint, and the failure mode is a free store reaching a paid
capability — not a cosmetic bug but a hole in the product's commercial boundary. So the rule lives
here, the endpoints hold a dependency, and a client-side check is never load-bearing: the client
may hide a button, but the button being hidden is not what stops the request.

**The trial expires by date, not by a job.** ``store.tier = 'trial'`` with a ``trial_ends_at`` in
the past resolves to :data:`~pdpd.entitlements.catalog.FREE` at read time — every read, everywhere,
because :func:`effective_tier` / :func:`resolve_tier` is how anything learns a store's tier. That
holds outside the gates too: :func:`pdpd.stores.credits.store_tier` (pricing and caps) and the
metrics worker's sale window both resolve through here, so an expired trial is priced, capped and
windowed as free rather than keeping tier 3 while every gate refuses it. A sweep job that flips
expired rows would be a second answer that can lag; this one cannot.

**One deliberate raw read, and it is labelled as one:** ``store_entitlement_view`` also returns
``recorded_tier``, the un-resolved column, so a client can tell *"trial that ran out"* from
*"never had one"*. It is reported, never decided on.

**A downgrade deletes nothing.** :func:`change_tier` writes exactly two things: the store's ``tier``
column and one ``audit_log`` row. It issues no ``DELETE`` and touches no version, metric or ledger
table — and the tables that hold the record refuse ``DELETE`` at the database anyway (the
append-only triggers of ADR 0002 / migration ``0001``, and ``credit_ledger``'s in ``0018``). That
is what makes *"downgrade keeps everything"* structural rather than a promise this module makes.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass, field

import sqlalchemy as sa
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.audit import AuditLog
from pdpd.db.models.identity import Account, Store, StoreUser
from pdpd.entitlements import catalog

__all__ = [
    "CAPABILITY_NOT_ENTITLED",
    "SEAT_LIMIT_REACHED",
    "STORE_LIMIT_REACHED",
    "TRIAL_ALREADY_USED",
    "UNKNOWN_TIER",
    "REMEDY_UPGRADE_TIER",
    "REMEDY_START_TRIAL",
    "REMEDY_REMOVE_A_SEAT",
    "EntitlementDenied",
    "UnknownTier",
    "effective_tier",
    "entitlements_for_store",
    "is_entitled",
    "assert_entitled",
    "assert_seat_available",
    "assert_store_allowed",
    "change_tier",
    "start_trial",
    "store_entitlement_view",
]

# --- the refusal codes -------------------------------------------------------------------------
# Machine-readable, and *only* machine-readable (D-023). Nothing in this module composes a sentence
# for a merchant: the payload carries a code, the numbers behind it, and the remedies that would
# satisfy it, and the client authors the words. A server-authored sentence rendered verbatim is the
# boundary violation, so the boundary is that there is no sentence to render.
CAPABILITY_NOT_ENTITLED = "capability_not_entitled"
SEAT_LIMIT_REACHED = "seat_limit_reached"
STORE_LIMIT_REACHED = "store_limit_reached"
TRIAL_ALREADY_USED = "trial_already_used"
UNKNOWN_TIER = "unknown_tier"

#: Remedy codes — the *satisfiable* half of a refusal (spec 01 §19: a seat limit is "a refusal with
#: a satisfiable reason, never a silent drop"). A refusal that names no remedy is a dead end.
REMEDY_UPGRADE_TIER = "upgrade_tier"
REMEDY_START_TRIAL = "start_trial"
REMEDY_REMOVE_A_SEAT = "remove_a_seat"


class UnknownTier(ValueError):
    """A tier string pdpd does not recognise was offered to :func:`change_tier`."""


@dataclass
class EntitlementDenied(Exception):
    """A refusal, carried as data.

    Every field is a code or a count. :meth:`payload` is what crosses the wire; a caller that wants
    to tell the merchant something composes it from ``code`` + ``remedies``.
    """

    code: str
    tier: str
    capability: str | None = None
    #: The ruled limit that was reached, and where the store stands against it. Both ``None`` for a
    #: capability refusal, which is not about a count.
    limit: int | None = None
    current: int | None = None
    remedies: tuple[str, ...] = field(default_factory=tuple)

    def __str__(self) -> str:  # pragma: no cover - debugging aid, never merchant copy
        return f"{self.code} (tier={self.tier}, capability={self.capability})"

    def payload(self) -> dict:
        """The wire shape: codes and numbers, no prose."""
        body: dict = {"error": self.code, "tier": self.tier, "remedies": list(self.remedies)}
        if self.capability is not None:
            body["capability"] = self.capability
        if self.limit is not None:
            body["limit"] = self.limit
        if self.current is not None:
            body["current"] = self.current
        return body


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _load_store(db: DbSession, store_id: uuid.UUID) -> Store:
    store = db.get(Store, store_id)
    if store is None:
        raise LookupError(f"no such store: {store_id}")
    return store


# --- resolution --------------------------------------------------------------------------------
def effective_tier(db: DbSession, *, store_id: uuid.UUID, now: dt.datetime | None = None) -> str:
    """The tier this store is on **right now** — the tier every decision in pdpd is made on.

    Entitlement gates, pricing, spend caps and the metrics sale window all arrive here (directly
    or via :func:`resolve_tier`); nothing decides on the raw ``store.tier`` column. The single
    place that column is *reported* is ``store_entitlement_view``'s ``recorded_tier``, which is
    labelled as the recorded value and is never a decision.

    Two things happen here that a bare ``store.tier`` read would miss: an expired trial resolves to
    free, and an unrecognised (or absent) tier resolves to free. Both fall the same way, and it is
    the safe way: a store pdpd cannot confirm is paid is treated as free.
    """
    return resolve_tier(_load_store(db, store_id), now=now)


def resolve_tier(store: Store, *, now: dt.datetime | None = None) -> str:
    """:func:`effective_tier`, for a store row already in hand."""
    tier = (store.tier or catalog.FREE).strip().lower()
    if tier not in catalog.KNOWN_TIERS:
        return catalog.FREE
    if tier == catalog.TRIAL and _trial_expired(store, now=now):
        return catalog.FREE
    return tier


def _trial_expired(store: Store, *, now: dt.datetime | None = None) -> bool:
    """A trial with no end date has not started properly and is treated as over."""
    if store.trial_ends_at is None:
        return True
    ends = store.trial_ends_at
    if ends.tzinfo is None:  # a naive timestamp out of the driver is UTC by construction
        ends = ends.replace(tzinfo=dt.UTC)
    return ends <= (now or _now())


def entitlements_for_store(
    db: DbSession, *, store_id: uuid.UUID, now: dt.datetime | None = None
) -> catalog.TierEntitlements:
    """The entitlements of the store's **effective** tier."""
    return catalog.entitlements_for(effective_tier(db, store_id=store_id, now=now))


def is_entitled(
    db: DbSession, *, store_id: uuid.UUID, capability: str, now: dt.datetime | None = None
) -> bool:
    """Whether the store may exercise ``capability`` — :func:`assert_entitled` as a boolean."""
    _assert_known_capability(capability)
    return entitlements_for_store(db, store_id=store_id, now=now).allows(capability)


def _assert_known_capability(capability: str) -> None:
    """An unknown capability is a **programming error**, never a refusal.

    Refusing it would be worse than raising: a typo in a gate name would silently deny a paying
    merchant a capability they hold, and the endpoint would look like it was working.
    """
    if capability not in catalog.CAPABILITIES:
        raise ValueError(f"unknown capability: {capability!r}")


def _capability_remedies(db: DbSession, store: Store) -> tuple[str, ...]:
    """What would satisfy a capability refusal: upgrade, plus the trial while it is available."""
    remedies = [REMEDY_UPGRADE_TIER]
    account = db.get(Account, store.account_id)
    if account is not None and not account.trial_used:
        remedies.append(REMEDY_START_TRIAL)
    return tuple(remedies)


def assert_entitled(
    db: DbSession, *, store_id: uuid.UUID, capability: str, now: dt.datetime | None = None
) -> None:
    """Grant ``capability`` on this store, or raise :class:`EntitlementDenied`. **The gate.**"""
    _assert_known_capability(capability)
    store = _load_store(db, store_id)
    tier = resolve_tier(store, now=now)
    if catalog.entitlements_for(tier).allows(capability):
        return
    raise EntitlementDenied(
        code=CAPABILITY_NOT_ENTITLED,
        tier=tier,
        capability=capability,
        remedies=_capability_remedies(db, store),
    )


# --- the two ruled limits ----------------------------------------------------------------------
def assert_seat_available(
    db: DbSession, *, store_id: uuid.UUID, now: dt.datetime | None = None
) -> None:
    """Refuse a seat this store's tier does not entitle (spec 01 §19: free is **5 seats**).

    The refusal names the limit, the current count and the two things that would satisfy it, so the
    client can tell the merchant something they can act on. It is raised **before** the seat row is
    written, so nothing is ever silently dropped.
    """
    store = _load_store(db, store_id)
    tier = resolve_tier(store, now=now)
    limit = catalog.entitlements_for(tier).seat_limit
    if limit is None:
        return
    seats = int(
        db.scalar(
            sa.select(sa.func.count()).select_from(StoreUser).where(StoreUser.store_id == store_id)
        )
        or 0
    )
    if seats < limit:
        return
    raise EntitlementDenied(
        code=SEAT_LIMIT_REACHED,
        tier=tier,
        limit=limit,
        current=seats,
        remedies=(REMEDY_UPGRADE_TIER, REMEDY_REMOVE_A_SEAT),
    )


def assert_store_allowed(
    db: DbSession, *, account_id: uuid.UUID, now: dt.datetime | None = None
) -> None:
    """Refuse a store the account's tiers do not entitle (spec 01 §19: free is **1 store**).

    The tier is on the store, so an *account's* store allowance is the **most generous** allowance
    any of its stores carries: a merchant who pays on one store is not held to the free store limit
    because a second store of theirs sits on free. An account with no stores at all is always
    allowed its first — every tier entitles at least one.
    """
    stores = list(db.scalars(sa.select(Store).where(Store.account_id == account_id)))
    if not stores:
        return
    limits = [catalog.entitlements_for(resolve_tier(s, now=now)).store_limit for s in stores]
    if any(limit is None for limit in limits):
        return
    allowed = max(int(limit) for limit in limits if limit is not None)
    if len(stores) < allowed:
        return
    tiers = {resolve_tier(s, now=now) for s in stores}
    raise EntitlementDenied(
        code=STORE_LIMIT_REACHED,
        tier=sorted(tiers)[0] if len(tiers) == 1 else catalog.FREE,
        limit=allowed,
        current=len(stores),
        remedies=(REMEDY_UPGRADE_TIER,),
    )


# --- writes ------------------------------------------------------------------------------------
def change_tier(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    tier: str,
    user_id: uuid.UUID | None,
    now: dt.datetime | None = None,
) -> Store:
    """Move a store to ``tier``. **Upgrade and downgrade are the same two writes.**

    One ``UPDATE`` of ``store.tier`` (plus ``tier_started_at``) and one ``audit_log`` insert. There
    is deliberately no branch on direction: if a downgrade had its own code path, that path would be
    where a "clean up what they no longer pay for" delete eventually got added. There is nowhere to
    add one, because there is no path.

    Leaving the trial (in either direction) clears ``trial_ends_at``: the date only means something
    while the tier is ``trial``, and a stale end date is a fact about a trial that is no longer
    running. ``account.trial_used`` is **never** cleared — the trial is once per account forever
    (spec 01 §19).
    """
    normalized = (tier or "").strip().lower()
    if normalized not in catalog.KNOWN_TIERS:
        raise UnknownTier(f"unknown tier: {tier!r}")
    if normalized == catalog.TRIAL:
        # A trial is *started*, not assigned: it consumes the account's once-ever trial and needs an
        # end date. Routing it here would be a second way to begin one, with different bookkeeping.
        raise UnknownTier("the trial is started with start_trial(), never assigned as a tier")

    store = _load_store(db, store_id)
    previous = resolve_tier(store, now=now)
    at = now or _now()
    store.tier = normalized
    store.tier_started_at = at
    store.trial_ends_at = None
    db.add(
        AuditLog(
            store_id=store.id,
            user_id=user_id,
            action="store.tier_change",
            subject_type="store",
            subject_id=f"{previous}->{normalized}",
        )
    )
    db.flush()
    return store


def start_trial(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    user_id: uuid.UUID | None,
    now: dt.datetime | None = None,
) -> Store:
    """Pull the 30-day trial on this store — **once per account, forever** (spec 01 §19).

    The once-ever flag lives on the *account* (``account.trial_used``) while the trial itself lives
    on the *store*, which is exactly the asymmetry the spec describes: a merchant gets one trial,
    and they choose which store spends it. No card is taken here; the card appears at the first bulk
    run (spec 01 §19), which is M7's later work.
    """
    store = _load_store(db, store_id)
    account = db.get(Account, store.account_id)
    if account is None:  # pragma: no cover - a store without its account is a broken database
        raise LookupError(f"no such account: {store.account_id}")
    if account.trial_used:
        raise EntitlementDenied(
            code=TRIAL_ALREADY_USED,
            tier=resolve_tier(store, now=now),
            remedies=(REMEDY_UPGRADE_TIER,),
        )
    at = now or _now()
    previous = resolve_tier(store, now=at)
    account.trial_used = True
    store.tier = catalog.TRIAL
    store.tier_started_at = at
    store.trial_ends_at = at + dt.timedelta(days=catalog.TRIAL_DAYS)
    db.add(
        AuditLog(
            store_id=store.id,
            user_id=user_id,
            action="store.trial_started",
            subject_type="store",
            subject_id=f"{previous}->{catalog.TRIAL}",
        )
    )
    db.flush()
    return store


def store_entitlement_view(
    db: DbSession, *, store_id: uuid.UUID, now: dt.datetime | None = None
) -> dict:
    """Everything a client needs to render what this store can do — codes and numbers only.

    The client reads this to decide what to *show*. It is never what decides what the client may
    *do*: that is :func:`assert_entitled`, server-side, on the request itself. A client that lied
    about this payload would gain nothing but a differently-drawn screen.
    """
    store = _load_store(db, store_id)
    tier = resolve_tier(store, now=now)
    ent = catalog.entitlements_for(tier)
    account = db.get(Account, store.account_id)
    seats = int(
        db.scalar(
            sa.select(sa.func.count()).select_from(StoreUser).where(StoreUser.store_id == store_id)
        )
        or 0
    )
    return {
        "store_id": str(store.id),
        "tier": tier,
        # The recorded tier, before expiry is applied — so a client can tell "trial that ran out"
        # from "never had one" without inferring it.
        "recorded_tier": (store.tier or catalog.FREE),
        "paid": ent.paid,
        "capabilities": sorted(ent.capabilities),
        "seat_limit": ent.seat_limit,
        "seats_used": seats,
        "store_limit": ent.store_limit,
        "trial_ends_at": store.trial_ends_at.isoformat() if store.trial_ends_at else None,
        "trial_available": bool(account is not None and not account.trial_used),
    }
