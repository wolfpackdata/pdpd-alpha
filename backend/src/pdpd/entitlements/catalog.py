"""The tier catalog — **what a tier is, and what it entitles** (spec 01 §19, spec 03 §1).

This module is the pure half of the entitlement authority: tier strings in, an
:class:`TierEntitlements` out. It knows nothing about the database, so every rule here can be
read — and tested — without a cluster.

**One authority, and only one.** Every gated capability in pdpd asks this module (through
:mod:`pdpd.entitlements.authority`, which resolves a *store's* tier and applies trial expiry).
No endpoint may decide for itself what a tier allows: a second opinion about entitlement is a
place for the two to disagree, and the merchant is the one who finds the disagreement.

**The tier is on the store, never the account** (spec 01 §19). The account layer exists only so a
user can switch stores without logging out, so two stores under one account may sit on different
tiers at the same time — which is why nothing here takes an account.

**Money is not duplicated here.** The per-page price and the default spend caps are M6's
(:mod:`pdpd.billing.pricing`), and this module *reads* them via :func:`money_defaults` rather
than restating them. A tier that carried its own copy of a cap default would be a second number
to keep in step with the first.

**What the tiers actually differ by.** Only what is ruled:

======  ===============  ===========  ==============  ===================================
tier    paid?            seat limit   store limit     capabilities beyond the free set
======  ===============  ===========  ==============  ===================================
free    no               5            1               —
trial   yes (30 days)    unlimited    unlimited       platform publish, bulk, credit pre-buy
tier_1  yes              unlimited    unlimited       platform publish, bulk, credit pre-buy
tier_2  yes              unlimited    unlimited       platform publish, bulk, credit pre-buy
tier_3  yes              unlimited    unlimited       platform publish, bulk, credit pre-buy
======  ===============  ===========  ==============  ===================================

The free row is ruled (spec 01 §19: *"Free: 5 seats / 1 store / unlimited edits"*). The paid rows'
``None`` limits are **the absence of a ruled number, not a number** — pdpd has never been told what
a paid seat band is, so it enforces none rather than inventing one (the honesty rule applies to a
limit as much as to a metric). Likewise the paid tiers are identical here because the only ruled
difference between tier 1, 2 and 3 is **price** (planning 05 §3/§6), and price already lives in
:mod:`pdpd.billing.pricing`.

**The unknown tier grants nothing.** :func:`entitlements_for` resolves an unrecognised or absent
tier to **free** — deliberately the opposite direction from
:func:`pdpd.billing.pricing.pricing_for`, which prices an unknown tier at the *dearest* rate.
Both fall the same way for the merchant: the unknown never costs them more than they were shown,
and never hands them an ability pdpd could not confirm they hold.
"""

from __future__ import annotations

from dataclasses import dataclass

from pdpd.billing import pricing

__all__ = [
    "FREE",
    "TRIAL",
    "TIER_1",
    "TIER_2",
    "TIER_3",
    "KNOWN_TIERS",
    "PAID_TIERS",
    "TRIAL_DAYS",
    "EDITING",
    "CLIPBOARD_PUBLISH",
    "VERSION_HISTORY",
    "METRICS",
    "REVERT",
    "PLATFORM_PUBLISH",
    "BULK_RUN",
    "CREDIT_PREBUY",
    "CAPABILITIES",
    "FREE_CAPABILITIES",
    "PAID_CAPABILITIES",
    "TierEntitlements",
    "entitlements_for",
    "is_paid_tier",
    "money_defaults",
]

# --- the tier strings --------------------------------------------------------------------------
# Re-exported from :mod:`pdpd.billing.pricing`, which defines them once. Two modules with their
# own idea of what the string ``"trial"`` is would be exactly the duplication this unit exists to
# avoid — the money table and the entitlement table must key off the same literal.
#: The tier every store starts on, and the tier a downgrade or an expired trial lands on.
FREE = pricing.FREE
#: The once-per-account 30-day trial (spec 01 §19). Entitles what tier 3 entitles, and is priced
#: as tier 3 (:mod:`pdpd.billing.pricing`); it expires by date, not by a job.
TRIAL = pricing.TRIAL
TIER_1 = pricing.TIER_1
TIER_2 = pricing.TIER_2
TIER_3 = pricing.TIER_3

#: Every tier string pdpd recognises. The database CHECK (migration ``0019``) holds the same set,
#: so a tier this module cannot read cannot be written in the first place.
KNOWN_TIERS: tuple[str, ...] = (FREE, TRIAL, TIER_1, TIER_2, TIER_3)

#: The tiers that entitle the paid surfaces. ``trial`` is in here **while it lasts** — expiry is a
#: date question, answered once, in :mod:`pdpd.entitlements.authority`.
PAID_TIERS: frozenset[str] = frozenset({TRIAL, TIER_1, TIER_2, TIER_3})

#: The trial's ruled length (spec 01 §19: *"Trial: 30-day tier-3"*).
TRIAL_DAYS = 30


# --- the capabilities --------------------------------------------------------------------------
#: Editing a PDP in pdpd: the NL loop, drafts, undo. **Unlimited on every tier, free included**
#: (spec 01 §19) — which is why no seat, page or turn count appears anywhere in this module.
EDITING = "editing"
#: The free path's hand-off: pdpd hands the merchant the finished HTML and they paste it
#: (:mod:`pdpd.clipboard`). pdpd does not write to the store, so this is not a platform write.
CLIPBOARD_PUBLISH = "clipboard_publish"
#: Reading version history, diffs, and tags. Entitled on every tier: the record is the merchant's,
#: and a downgrade takes abilities, never the record (spec 01 §19).
VERSION_HISTORY = "version_history"
#: The ROI/metrics surfaces. Every tier measures (spec 01 §14, R8) — the tier changes the *sale
#: window* of the tracked population, not whether a merchant may look.
METRICS = "metrics"
#: Reverting a page or a run to a past version. Entitled on **every** tier, deliberately: revert is
#: the undo of writes pdpd itself made, and a downgrade that removed it would leave pdpd's changes
#: on a merchant's store with no way back. It costs no credits (spec 01 §18).
#:
#: That "undo of writes pdpd itself made" is enforced, not merely intended: a revert target must be
#: a version that was **live** (:data:`pdpd.stores.versions.LIVE_KINDS`), so a saved draft is not a
#: revert target. Without that rule this free-on-every-tier, bills-nothing capability would be a
#: second door onto :data:`PLATFORM_PUBLISH` — a free store publishing new copy, unmetered.
REVERT = "revert"

#: Writing a PDP to the live store through pdpd — the write consent and the paid publish sequence.
PLATFORM_PUBLISH = "platform_publish"
#: Opening and running a bulk run (spec 01 §12).
BULK_RUN = "bulk_run"
#: Pre-buying credit (planning 05 §4). Nothing on the free tier meters, so nothing there needs
#: funding; the door is closed rather than left open onto an empty room.
CREDIT_PREBUY = "credit_prebuy"

#: What the free tier entitles. Everything a merchant can do without pdpd touching their store.
FREE_CAPABILITIES: frozenset[str] = frozenset(
    {EDITING, CLIPBOARD_PUBLISH, VERSION_HISTORY, METRICS, REVERT}
)
#: What a paid tier entitles: the free set plus everything that writes to a store or spends money.
PAID_CAPABILITIES: frozenset[str] = FREE_CAPABILITIES | {PLATFORM_PUBLISH, BULK_RUN, CREDIT_PREBUY}

#: Every capability name pdpd knows. Asking about anything else is a programming error, not a
#: refusal — see :func:`pdpd.entitlements.authority.assert_entitled`.
CAPABILITIES: frozenset[str] = PAID_CAPABILITIES


@dataclass(frozen=True)
class TierEntitlements:
    """What one tier entitles: the capability set, and the two ruled limits."""

    tier: str
    capabilities: frozenset[str]
    #: Seats on one store. ``None`` means pdpd holds **no ruled limit** for this tier — not
    #: "infinite as a policy", but "no number has been ruled, so pdpd does not invent one".
    seat_limit: int | None
    #: Stores on the owning account. Same ``None`` semantics as :attr:`seat_limit`.
    store_limit: int | None

    @property
    def paid(self) -> bool:
        """Whether this is a paid tier (the R8 tracked-population split reads this)."""
        return self.tier in PAID_TIERS

    def allows(self, capability: str) -> bool:
        """Whether this tier entitles ``capability``."""
        return capability in self.capabilities


_FREE = TierEntitlements(
    tier=FREE,
    capabilities=FREE_CAPABILITIES,
    seat_limit=5,  # spec 01 §19, ruled
    store_limit=1,  # spec 01 §19, ruled
)


def _paid(tier: str) -> TierEntitlements:
    return TierEntitlements(
        tier=tier,
        capabilities=PAID_CAPABILITIES,
        seat_limit=None,
        store_limit=None,
    )


_ENTITLEMENTS: dict[str, TierEntitlements] = {
    FREE: _FREE,
    TRIAL: _paid(TRIAL),
    TIER_1: _paid(TIER_1),
    TIER_2: _paid(TIER_2),
    TIER_3: _paid(TIER_3),
}


def entitlements_for(tier: str | None) -> TierEntitlements:
    """The entitlements of ``tier`` — **free** for an absent or unrecognised one.

    Resolving down rather than up is the whole safety property of this function: a store whose tier
    pdpd cannot read must not be handed a paid capability on the strength of a string nobody
    recognises.
    """
    if tier is None:
        return _FREE
    return _ENTITLEMENTS.get(tier.strip().lower(), _FREE)


def is_paid_tier(tier: str | None) -> bool:
    """Whether ``tier`` is one of the paid tiers. The one definition of "paid" in pdpd."""
    return entitlements_for(tier).paid


def money_defaults(tier: str | None) -> pricing.TierPricing:
    """This tier's **M6** money policy — unit price and default caps, read, never restated.

    A one-line delegation on purpose: the tier's money is M6's table
    (:func:`pdpd.billing.pricing.pricing_for`, which knows ``trial`` is tier 3), and this function
    exists so a caller holding entitlements never has to reach for a second module and never gets
    the idea that a cap default could be defined twice.
    """
    return pricing.pricing_for(tier)
