"""Unit: the rebate + pre-buy-bundle ladders and their bps arithmetic (issue #89, spec 01 §15).

Pure functions, no cluster. The properties that matter most:

* an **unconfigured** rebate ladder invents nothing — no rate, no rebate, and the surface can tell;
* the bundle discount defaults to the ruled 25% floor and **prices identically to M6** there, so
  the config-aware path is not a fork of the purchase path;
* the bps arithmetic is exact integers with the rounding falling on pdpd.
"""

from __future__ import annotations

import json

import pytest

from pdpd.billing import pricing
from pdpd.billing import rebate_config as rc

pytestmark = pytest.mark.unit


# --- the honesty gate: nothing is invented ------------------------------------------------------
def test_an_unconfigured_rebate_ladder_states_no_rate_and_earns_nothing():
    """The default is empty, and empty means *no program* — never the spec's placeholder.

    **Counterfactual:** seed :class:`BillingLadders` with any default rung (the placeholder the
    spec marks ``⚠️``) and ``rebate_configured`` turns true and ``rebate_micros`` returns a number
    against a rate no one decided — exactly the render this test forbids (D-023).
    """
    ladders = rc.BillingLadders()
    assert ladders.rebate_configured is False
    assert ladders.usage_rebate == ()
    # However much a store spent, an unconfigured ladder earns it nothing and quotes no rate.
    for spend in (0, 1, 10**6, 10**12):
        assert rc.rebate_rate_bps(ladders, spend_micros=spend) == 0
        assert rc.rebate_micros(ladders, spend_micros=spend) == 0


def test_the_bundle_discount_defaults_to_the_ruled_floor_and_prices_like_m6():
    """With no bundle rung, every pre-buy is the ruled 25% floor — and priced exactly as M6 did.

    ``price_at_discount_micros(c, 2500)`` and M6's ``pre_buy_price_micros(c)`` are the same integer
    for every ``c`` (``c*7500//10000 == c*75//100``), which is what lets the config-aware checkout
    reuse the purchase path instead of forking it.

    **Counterfactual:** make :func:`prebuy_discount_bps` return ``0`` (no floor) for an unconfigured
    ladder and a merchant is charged full price for credit the spec guarantees at 25% off — the
    parity assertion below fails at once.
    """
    ladders = rc.BillingLadders()
    assert rc.PREBUY_FLOOR_DISCOUNT_BPS == 2500
    for credit in (1, 13, 7, 99_999, 1_000_000, 100_000_000):
        assert rc.prebuy_discount_bps(ladders, credit_micros=credit) == 2500
        floor = pricing.price_at_discount_micros(credit, 2500)
        assert floor == pricing.pre_buy_price_micros(credit)


# --- the ladder mechanism -----------------------------------------------------------------------
def test_the_rebate_rate_is_the_highest_rung_the_spend_reaches():
    """A ladder awards the deepest rung the month's spend has climbed to, and zero below the first.

    **Counterfactual:** pick the *first* rung instead of the highest reached (drop the loop's
    running assignment) and a big spender is paid the small-spender rate — the 2,000,000 case below
    would read 500 bps instead of 1000.
    """
    ladders = rc.BillingLadders(usage_rebate=(rc.Rung(1_000_000, 500), rc.Rung(5_000_000, 1000)))
    assert rc.rebate_rate_bps(ladders, spend_micros=0) == 0
    assert rc.rebate_rate_bps(ladders, spend_micros=999_999) == 0  # below the first rung
    assert rc.rebate_rate_bps(ladders, spend_micros=1_000_000) == 500  # exactly on it
    assert rc.rebate_rate_bps(ladders, spend_micros=2_000_000) == 500
    assert rc.rebate_rate_bps(ladders, spend_micros=5_000_000) == 1000
    # 10% of $5 (5,000,000 micros) is $0.50.
    assert rc.rebate_micros(ladders, spend_micros=5_000_000) == 500_000


def test_the_rebate_rounds_down_so_the_error_falls_on_pdpd():
    """``spend * rate_bps // 10000`` floored — pdpd never over-credits against an undecided micro.

    **Counterfactual:** round to nearest (``(spend*rate + 5000)//10000``) and pdpd pays a micro it
    did not owe on the case below; a bare float ``spend * rate/10000`` would drift entirely.
    """
    ladders = rc.BillingLadders(usage_rebate=(rc.Rung(0, 333),))  # 3.33%
    # 3.33% of 1000 micros = 33.3 → 33, not 34.
    assert rc.rebate_micros(ladders, spend_micros=1000) == 33
    # Negative/zero spend is never a positive payout.
    assert rc.rebate_micros(ladders, spend_micros=0) == 0
    assert rc.rebate_micros(ladders, spend_micros=-5_000_000) == 0


def test_a_deeper_bundle_rung_makes_a_larger_bundle_cheaper_but_never_dips_below_the_floor():
    """A configured rung only ever *deepens* the discount; a shallow one is ignored.

    **Counterfactual:** take the configured rung unconditionally (drop the ``max(best, …)``) and a
    rung set below 25% would price a large bundle *worse* than the guaranteed floor — the small
    bundle below (which reaches no rung) would beat the large one on discount.
    """
    ladders = rc.BillingLadders(
        prebuy_bundles=(rc.Rung(10_000_000, 3000), rc.Rung(1_000_000, 1000))  # 1M rung is shallow
    )
    # Below every rung → floor.
    assert rc.prebuy_discount_bps(ladders, credit_micros=500_000) == 2500
    # Reaches the shallow 1M rung (1000 bps < floor) → still the floor, never worse.
    assert rc.prebuy_discount_bps(ladders, credit_micros=1_000_000) == 2500
    # Reaches the deep 10M rung → 30% off.
    assert rc.prebuy_discount_bps(ladders, credit_micros=10_000_000) == 3000


# --- config file parsing ------------------------------------------------------------------------
def test_a_malformed_rung_is_dropped_never_guessed(tmp_path, monkeypatch):
    """A bad rung computes *less*, never a threshold or rate nobody wrote.

    **Counterfactual:** default a missing ``rate_bps`` to some value and a typo in Ry's file would
    silently pay a rate he never set — the whole reason invalid rungs are dropped rather than
    defaulted.
    """
    # Rungs: one valid, one missing a field, one out-of-range rate, one wrong type.
    assert rc._valid_rung({"min_spend_micros": 1_000_000, "rate_bps": 500}) == rc.Rung(
        1_000_000, 500
    )
    assert rc._valid_rung({"min_spend_micros": 1_000_000}) is None
    assert rc._valid_rung({"min_spend_micros": 0, "rate_bps": 10_001}) is None  # > 100%
    assert rc._valid_rung({"min_spend_micros": -1, "rate_bps": 500}) is None
    assert rc._valid_rung({"min_spend_micros": True, "rate_bps": 500}) is None  # bool is not int
    assert rc._valid_rung("nope") is None


def test_load_reads_the_file_over_empty_defaults(tmp_path):
    """The file overrides the empty defaults; a missing or broken file leaves them empty.

    **Counterfactual:** have ``load_billing_ladders`` raise (rather than default) on a missing file
    and a fresh instance with no ``billing.json`` would 500 on the first billing read instead of
    honestly reporting no program.
    """
    from pdpd.config import resolve_config

    config = resolve_config(data_dir=tmp_path, port=9999)
    config.config_dir.mkdir(parents=True, exist_ok=True)

    # No file yet → empty.
    load = rc.load_billing_ladders(config)
    assert load.rebate_configured is False
    assert rc.prebuy_discount_bps(load, credit_micros=10**9) == 2500

    # Write a real ladder and read it back, sorted ascending.
    (config.config_dir / rc.BILLING_CONFIG_FILE).write_text(
        json.dumps(
            {
                "usage_rebate": [
                    {"min_spend_micros": 5_000_000, "rate_bps": 1000},
                    {"min_spend_micros": 1_000_000, "rate_bps": 500},
                ],
                "prebuy_bundles": [{"min_spend_micros": 50_000_000, "rate_bps": 3500}],
            }
        ),
        encoding="utf-8",
    )
    loaded = rc.load_billing_ladders(config)
    assert loaded.rebate_configured is True
    assert [r.min_spend_micros for r in loaded.usage_rebate] == [1_000_000, 5_000_000]
    assert rc.rebate_rate_bps(loaded, spend_micros=6_000_000) == 1000
    assert rc.prebuy_discount_bps(loaded, credit_micros=50_000_000) == 3500

    # A non-object file falls back to empty rather than raising.
    (config.config_dir / rc.BILLING_CONFIG_FILE).write_text("[]", encoding="utf-8")
    assert rc.load_billing_ladders(config).rebate_configured is False
