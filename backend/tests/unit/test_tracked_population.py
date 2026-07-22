"""The R8 tracked-SKU rule, in isolation (spec 03 §6, summary 01 R8, issue #64).

The population *rule* is pure — a lookback, a per-SKU most-recent-sale instant, and the pdpd-
published set decide who is tracked and why — so its boundaries are pinned here without a database:
a SKU one day inside the sale window is tracked, one day outside is not, a never-sold SKU is
tracked iff it was published through pdpd, and ``pdpd_published`` outranks ``sold_window`` when both
hold (the reason that keeps a published SKU in the population when its window rolls).
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest

from pdpd.stores.tracked_sku import (
    FREE_SALE_WINDOW,
    PAID_SALE_WINDOW,
    PDPD_PUBLISHED,
    SOLD_WINDOW,
    _has_sale,
    is_paid_tier,
    resolve_population,
    tier_sale_window,
)

pytestmark = pytest.mark.unit

_NOW = dt.datetime(2026, 7, 20, 12, 0, tzinfo=dt.UTC)


def _id() -> uuid.UUID:
    return uuid.uuid4()


# --- tier → lookback -------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("tier", "paid"),
    [
        (None, False),
        ("", False),
        ("free", False),
        ("Free", False),
        ("FREE", False),
        ("  free  ", False),
        ("trial", True),
        ("tier_1", True),
        ("tier_2", True),
        ("TIER_3", True),
        # The tier catalog is **closed** since issue #87 (M7 owns the free/paid boundary, as the
        # M5 note here always said it would): a string outside it is not a paid tier by default.
        # It cannot occur in the database either — ``ck_store_tier_known`` refuses it — and if one
        # ever did, free is the narrower population, so this direction never over-tracks.
        ("growth", False),
        ("starter", False),
    ],
)
def test_tier_paid_classification(tier, paid) -> None:
    assert is_paid_tier(tier) is paid
    assert tier_sale_window(tier) == (PAID_SALE_WINDOW if paid else FREE_SALE_WINDOW)


def test_the_two_lookbacks_are_r8s_windows() -> None:
    assert FREE_SALE_WINDOW == dt.timedelta(days=30)
    assert PAID_SALE_WINDOW == dt.timedelta(days=730)  # two years


# --- the free boundary (30 days) -------------------------------------------------------------
def test_free_sale_one_day_inside_the_window_is_tracked() -> None:
    p = _id()
    resolved = resolve_population(
        now=_NOW,
        sale_window=FREE_SALE_WINDOW,
        sold_at={p: _NOW - dt.timedelta(days=29)},
        pdpd_published=[],
    )
    assert resolved == {p: SOLD_WINDOW}


def test_free_sale_one_day_outside_the_window_is_not_tracked() -> None:
    p = _id()
    resolved = resolve_population(
        now=_NOW,
        sale_window=FREE_SALE_WINDOW,
        sold_at={p: _NOW - dt.timedelta(days=31)},
        pdpd_published=[],
    )
    assert resolved == {}


def test_a_sale_exactly_at_the_cutoff_still_counts() -> None:
    p = _id()
    resolved = resolve_population(
        now=_NOW,
        sale_window=FREE_SALE_WINDOW,
        sold_at={p: _NOW - FREE_SALE_WINDOW},  # the far edge is inclusive (half-open elsewhere)
        pdpd_published=[],
    )
    assert resolved == {p: SOLD_WINDOW}


# --- the paid boundary (2 years) -------------------------------------------------------------
def test_paid_sale_inside_two_years_is_tracked_but_outside_is_not() -> None:
    inside, outside = _id(), _id()
    resolved = resolve_population(
        now=_NOW,
        sale_window=PAID_SALE_WINDOW,
        sold_at={
            inside: _NOW - dt.timedelta(days=729),
            outside: _NOW - dt.timedelta(days=731),
        },
        pdpd_published=[],
    )
    assert resolved == {inside: SOLD_WINDOW}


def test_a_sale_11_months_ago_is_paid_tracked_but_not_free_tracked() -> None:
    """The same sale history yields different populations by tier — R8's whole point."""
    p = _id()
    eleven_months = _NOW - dt.timedelta(days=330)
    assert resolve_population(
        now=_NOW, sale_window=PAID_SALE_WINDOW, sold_at={p: eleven_months}, pdpd_published=[]
    ) == {p: SOLD_WINDOW}
    assert (
        resolve_population(
            now=_NOW, sale_window=FREE_SALE_WINDOW, sold_at={p: eleven_months}, pdpd_published=[]
        )
        == {}
    )


# --- the always-tracked exception ------------------------------------------------------------
def test_a_never_sold_pdpd_published_sku_is_tracked_on_every_tier() -> None:
    p = _id()
    for window in (FREE_SALE_WINDOW, PAID_SALE_WINDOW):
        resolved = resolve_population(
            now=_NOW,
            sale_window=window,
            sold_at={p: None},  # zero sales, ever
            pdpd_published=[p],
        )
        assert resolved == {p: PDPD_PUBLISHED}


def test_pdpd_published_outranks_sold_window_when_both_hold() -> None:
    """A SKU that both sold recently and was published carries pdpd_published — it never exits."""
    p = _id()
    resolved = resolve_population(
        now=_NOW,
        sale_window=FREE_SALE_WINDOW,
        sold_at={p: _NOW - dt.timedelta(days=1)},  # sold_window would qualify too
        pdpd_published=[p],
    )
    assert resolved == {p: PDPD_PUBLISHED}


def test_a_never_sold_unpublished_sku_is_not_tracked() -> None:
    p = _id()
    resolved = resolve_population(
        now=_NOW, sale_window=PAID_SALE_WINDOW, sold_at={p: None}, pdpd_published=[]
    )
    assert resolved == {}


# --- the sale predicate: a sale is a positive figure, never an invented zero ------------------
@pytest.mark.parametrize(
    ("kpis", "sold"),
    [
        ({"units": 3}, True),
        ({"units": 0}, False),
        ({"units": True}, False),  # a bool is not a unit count
        ({"revenue": {"amount": "12.50", "currency_code": "USD"}}, True),
        ({"revenue": {"amount": "0.00", "currency_code": "USD"}}, False),
        ({"traffic": 999}, False),  # traffic is not a sale
        ({}, False),  # absent means absent — never a sale
    ],
)
def test_has_sale_requires_a_positive_unit_or_revenue(kpis, sold) -> None:
    assert _has_sale(kpis) is sold
