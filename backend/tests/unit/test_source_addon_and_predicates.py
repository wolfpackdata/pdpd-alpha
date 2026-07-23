"""The add-on price is a placeholder, and the predicate set is the owned one (issue #99).

Two pure, Postgres-free properties:

* The external-source add-on's price is a **placeholder** — ``is_placeholder`` is True — so no
  surface may render $10/mo as a decided number (D-024). Bundled-in-tier is an entitlement fact
  (tier 3 / trial), resolved without a DB.
* The group rule accepts exactly the platform-neutral predicate set pdpd owns (ADR 0003) — the same
  set the normalized-model ``PredicateKind`` declares, so the DB enum, the resolver, and the router
  can never drift into three different vocabularies.
"""

from __future__ import annotations

import pytest

from pdpd.adapters.normalized import PredicateKind
from pdpd.billing import addon_config
from pdpd.billing.money import usd_to_micros
from pdpd.entitlements import addons
from pdpd.sources import group_rule

pytestmark = pytest.mark.unit


def test_addon_price_is_a_placeholder_never_decided() -> None:
    pricing = addon_config.addon_pricing()
    # The whole point: the number rides behind a flag that forbids rendering it as decided.
    assert pricing.is_placeholder is True
    assert pricing.monthly_micros == usd_to_micros(addon_config.PLACEHOLDER_MONTHLY_USD)
    assert pricing.addon == addon_config.EXTERNAL_SOURCES_ADDON


def test_placeholder_dollars_is_ten() -> None:
    # A guardrail on the placeholder value the plumbing carries — $10/store/mo (planning 05).
    assert addon_config.PLACEHOLDER_MONTHLY_USD == "10"
    assert addon_config.addon_pricing().monthly_micros == 10_000_000


def test_tier_three_and_trial_bundle_the_addon_others_do_not() -> None:
    assert addons.addon_included_in_tier("tier_3") is True
    assert addons.addon_included_in_tier("trial") is True
    # Non-vacuous: a lower paid tier and free do NOT bundle it — the add-on is a real gate, not a
    # capability every paid store already holds.
    assert addons.addon_included_in_tier("tier_1") is False
    assert addons.addon_included_in_tier("tier_2") is False
    assert addons.addon_included_in_tier("free") is False
    assert addons.addon_included_in_tier(None) is False


def test_group_rule_predicate_kinds_are_exactly_the_owned_set() -> None:
    assert group_rule.PREDICATE_KINDS == frozenset(k.value for k in PredicateKind)
    assert group_rule.PREDICATE_KINDS == {
        "brand",
        "tag",
        "title_contains",
        "url_contains",
        "product_type",
        "identifier",
    }
