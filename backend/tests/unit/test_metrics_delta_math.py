"""Unit: Δ% vs baseline arithmetic and its honest states (FR-7, issue #65).

The math is the milestone's claim in miniature: a real percentage when both figures exist, an
explicit *not enough data* (never a fabricated 0%) when either is missing, and a distinct
*baseline is zero* when a ratio is genuinely undefined. These cases are pure — no cluster needed —
so they run in the fast unit subset and pin the sign/magnitude behaviour precisely.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from pdpd.stores.metrics_delta import (
    DELTA_BASELINE_ZERO,
    DELTA_NOT_ENOUGH_DATA,
    DELTA_OK,
    KpiDelta,
    compute_delta,
    kpi_delta_payload,
)

pytestmark = pytest.mark.unit


def _usd(amount: str) -> dict:
    return {"amount": amount, "currency_code": "USD"}


# --- magnitude & sign -------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("current", "baseline", "expected"),
    [
        (150, 100, Decimal("50.0000")),  # +50%
        (50, 100, Decimal("-50.0000")),  # -50%
        (100, 100, Decimal("0.0000")),  # a *real* 0% — data exists, no change
        (200, 100, Decimal("100.0000")),
        (0, 100, Decimal("-100.0000")),  # dropped to zero: a real -100%, not "missing"
        (3, 8, Decimal("-62.5000")),
    ],
)
def test_integer_kpi_sign_and_magnitude(current, baseline, expected):
    delta, state = compute_delta(current, baseline)
    assert state == DELTA_OK
    assert delta == expected


def test_conversion_rate_float_delta():
    delta, state = compute_delta(0.15, 0.10)
    assert state == DELTA_OK
    assert delta == Decimal("50.0000")


def test_revenue_money_same_currency_uses_amount():
    delta, state = compute_delta(_usd("120.00"), _usd("100.00"))
    assert state == DELTA_OK
    assert delta == Decimal("20.0000")


def test_revenue_decimal_precision_is_exact():
    # A ratio that a float would smear: 1/3 → 33.3333% at four dp, from Decimal arithmetic.
    delta, state = compute_delta(_usd("400.00"), _usd("300.00"))
    assert state == DELTA_OK
    assert delta == Decimal("33.3333")


# --- honest gaps ------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("current", "baseline"),
    [(None, 100), (100, None), (None, None)],
)
def test_missing_side_is_not_enough_data_never_zero(current, baseline):
    delta, state = compute_delta(current, baseline)
    assert state == DELTA_NOT_ENOUGH_DATA
    assert delta is None  # the point: absence is never rendered as 0%


def test_zero_baseline_is_baseline_zero_not_a_division():
    # There IS a change (0 → 5), but no *percentage* change is defined; say so, don't divide.
    delta, state = compute_delta(5, 0)
    assert state == DELTA_BASELINE_ZERO
    assert delta is None


def test_mismatched_currency_is_not_comparable():
    delta, state = compute_delta(
        {"amount": "120.00", "currency_code": "USD"},
        {"amount": "100.00", "currency_code": "EUR"},
    )
    assert state == DELTA_NOT_ENOUGH_DATA
    assert delta is None


def test_boolean_is_never_a_kpi_magnitude():
    # A stray bool must not be coerced to 1/0 and treated as a figure.
    delta, state = compute_delta(True, 100)
    assert state == DELTA_NOT_ENOUGH_DATA
    assert delta is None


# --- payload rendering ------------------------------------------------------------------------
def test_payload_serializes_decimal_to_float_and_keeps_none():
    ok = kpi_delta_payload(
        KpiDelta(kpi="units", current=150, baseline=100, delta_pct=Decimal("50.0000"), state="ok")
    )
    assert ok == {
        "kpi": "units",
        "current": 150,
        "baseline": 100,
        "delta_pct": 50.0,
        "state": "ok",
    }

    gap = kpi_delta_payload(
        KpiDelta(
            kpi="revenue",
            current=None,
            baseline=_usd("100.00"),
            delta_pct=None,
            state=DELTA_NOT_ENOUGH_DATA,
        )
    )
    assert gap["delta_pct"] is None
    assert gap["state"] == DELTA_NOT_ENOUGH_DATA
