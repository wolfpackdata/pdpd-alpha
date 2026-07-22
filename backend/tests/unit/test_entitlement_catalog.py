"""Unit: the tier catalog — the pure half of the entitlement authority (issue #87, spec 01 §19).

No cluster, no app: tier strings in, entitlements out. What is asserted here is the *policy*, and
the policy is small on purpose — the free row is the only one spec 01 §19 rules, and this file is
where an invented number would be caught.
"""

from __future__ import annotations

import pytest

from pdpd.billing import pricing
from pdpd.entitlements import catalog

pytestmark = pytest.mark.unit


def test_free_is_the_ruled_row_and_nothing_more():
    """Free: **5 seats / 1 store / unlimited edits** (spec 01 §19), and no other number.

    Counterfactual: change ``seat_limit`` to 6 (or ``store_limit`` to 2) in
    :mod:`pdpd.entitlements.catalog` and this fails — the ruled band is asserted against the spec's
    own figures, not against whatever the code happens to hold.
    """
    free = catalog.entitlements_for(catalog.FREE)
    assert free.seat_limit == 5
    assert free.store_limit == 1
    assert free.paid is False
    # "Unlimited edits" is expressed as the *absence* of any edit counter: there is no such field
    # to set, and editing is entitled outright.
    assert free.allows(catalog.EDITING)
    assert not hasattr(free, "edit_limit")


def test_free_cannot_reach_the_paid_capabilities():
    """The commercial boundary, stated as a set difference.

    Counterfactual: add ``PLATFORM_PUBLISH`` to ``FREE_CAPABILITIES`` and this fails.
    """
    free = catalog.entitlements_for(catalog.FREE)
    for capability in (catalog.PLATFORM_PUBLISH, catalog.BULK_RUN, catalog.CREDIT_PREBUY):
        assert not free.allows(capability), capability
    # ...and keeps everything that is the merchant's own record or their own work.
    for capability in (
        catalog.EDITING,
        catalog.CLIPBOARD_PUBLISH,
        catalog.VERSION_HISTORY,
        catalog.METRICS,
        catalog.REVERT,
    ):
        assert free.allows(capability), capability


@pytest.mark.parametrize("tier", [catalog.TRIAL, catalog.TIER_1, catalog.TIER_2, catalog.TIER_3])
def test_every_paid_tier_entitles_every_capability(tier):
    """The paid tiers differ by **price**, which lives in :mod:`pdpd.billing.pricing`, not here.

    Counterfactual: drop ``BULK_RUN`` from ``PAID_CAPABILITIES`` and every parameter fails.
    """
    ent = catalog.entitlements_for(tier)
    assert ent.paid is True
    assert ent.capabilities == catalog.CAPABILITIES
    # No ruled seat/store band exists for a paid tier, so pdpd enforces none rather than making
    # one up. ``None`` here is an absence of policy, not a policy of infinity.
    assert ent.seat_limit is None
    assert ent.store_limit is None


@pytest.mark.parametrize("tier", [None, "", "  ", "pro", "enterprise", "TIER_4", "tier_9"])
def test_an_unknown_tier_grants_nothing(tier):
    """An unreadable tier resolves **down** to free — the direction that gives nothing away.

    Counterfactual: make :func:`entitlements_for` fall back to tier 3 and this fails, which is the
    point: the fallback is the whole safety property, and it must fail loudly if reversed.
    """
    ent = catalog.entitlements_for(tier)
    assert ent.tier == catalog.FREE
    assert ent.paid is False
    assert not ent.allows(catalog.PLATFORM_PUBLISH)


def test_a_tier_string_is_case_and_whitespace_insensitive():
    assert catalog.entitlements_for("  TIER_3 ").tier == catalog.TIER_3


def test_money_is_read_from_m6_never_restated():
    """Cap defaults and unit prices come from M6's table — this module holds no copy.

    Counterfactual: hard-code ``default_daily_cap_micros`` in the catalog and this fails the moment
    it disagrees with :mod:`pdpd.billing.pricing`, which is the only way a duplicated limit is ever
    discovered.
    """
    for tier in catalog.KNOWN_TIERS:
        assert catalog.money_defaults(tier) is pricing.pricing_for(tier)


def test_the_trial_is_priced_and_capped_as_tier_3():
    """Spec 01 §19: the trial **is** 30-day tier 3, so it must meter and cap like tier 3.

    Counterfactual: remove the ``TRIAL`` row from ``pricing._PRICING`` and the trial falls back to
    tier 1 — $0.01 a page against a $50 cap — which would over-charge and under-cap every trial
    merchant. This test is why that fallback cannot be relied on quietly.
    """
    trial = pricing.pricing_for(catalog.TRIAL)
    tier3 = pricing.pricing_for(catalog.TIER_3)
    assert trial.unit_price_micros == tier3.unit_price_micros
    assert trial.default_daily_cap_micros == tier3.default_daily_cap_micros
    assert trial.default_monthly_cap_micros == tier3.default_monthly_cap_micros
    assert catalog.TRIAL_DAYS == 30


def test_free_is_priced_at_the_dearest_rate_it_would_never_use():
    """Free never meters (the merchant publishes, not pdpd), so its price exists only as a guard.

    Counterfactual: price free at tier 3 and this fails. A tier that should never reach the meter
    must not be the *cheap* one if it ever does.
    """
    assert pricing.unit_price_micros(catalog.FREE) == pricing.unit_price_micros(catalog.TIER_1)


def test_the_catalog_and_the_database_check_hold_the_same_tiers():
    """Migration ``0019``'s ``ck_store_tier_known`` must list exactly :data:`KNOWN_TIERS`.

    Counterfactual: add a tier to the catalog without touching the migration and this fails — which
    is the failure you want, because the alternative is a tier the code grants and the database
    refuses to store.
    """
    import importlib.util
    from pathlib import Path

    import pdpd

    path = (
        Path(pdpd.__file__).parent / "migrations" / "versions" / "0019_store_tier.py"
    )  # a module name that starts with a digit can only be loaded by path
    spec = importlib.util.spec_from_file_location("m0019", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    assert tuple(migration._KNOWN_TIERS) == catalog.KNOWN_TIERS


def test_no_refusal_code_is_a_sentence():
    """D-023: the wire carries codes, the client carries the words.

    Counterfactual: change a code to "You have used all 5 seats." and this fails on the space.
    """
    from pdpd.entitlements import authority

    codes = (
        authority.CAPABILITY_NOT_ENTITLED,
        authority.SEAT_LIMIT_REACHED,
        authority.STORE_LIMIT_REACHED,
        authority.TRIAL_ALREADY_USED,
        authority.UNKNOWN_TIER,
        authority.REMEDY_UPGRADE_TIER,
        authority.REMEDY_START_TRIAL,
        authority.REMEDY_REMOVE_A_SEAT,
    )
    for code in codes:
        assert code == code.lower()
        assert " " in code or "_" in code or code.isalpha()
        assert " " not in code, code
        assert "." not in code, code


def test_asking_about_an_unknown_capability_is_a_programming_error():
    """A typo'd gate name must raise, never deny — a silent deny looks like a working endpoint.

    Counterfactual: make ``_assert_known_capability`` return ``False`` instead of raising and this
    fails; in production that change would refuse a paying merchant a capability they hold.
    """
    from pdpd.entitlements import authority

    with pytest.raises(ValueError):
        authority._assert_known_capability("platform_pubish")  # deliberate typo
