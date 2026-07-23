"""Unit: the watch presets fire on the placed day, not before (issue #98, spec 01 §16.5).

The schedule math is pure and clock-injected, which is the only reason this file can assert a
year of monthly ticks without waiting a year. Each test drives the clock directly.

Counterfactual (recorded in the build report): deleting the ``candidate > after`` guard in
:func:`~pdpd.sources.schedule.next_firing_after` — i.e. letting a firing instant *equal to* the
last check count — makes ``test_a_check_at_the_firing_instant_does_not_immediately_refire`` fail,
and dropping the ``month_is_placed`` filter makes every 3-/6-month placement test fail.
"""

from __future__ import annotations

import datetime as dt

import pytest

from pdpd.sources.schedule import (
    PRESET_INTERVAL_MONTHS,
    WatchPreset,
    firing_instant,
    is_due,
    month_is_placed,
    next_firing_after,
    placed_day,
)

pytestmark = pytest.mark.unit


def _utc(y: int, m: int, d: int, hh: int = 0) -> dt.datetime:
    return dt.datetime(y, m, d, hh, tzinfo=dt.UTC)


# --- the interval table is real -----------------------------------------------------------------
def test_the_three_presets_are_one_three_and_six_months():
    assert PRESET_INTERVAL_MONTHS[WatchPreset.MONTHLY] == 1
    assert PRESET_INTERVAL_MONTHS[WatchPreset.QUARTERLY] == 3
    assert PRESET_INTERVAL_MONTHS[WatchPreset.SEMIANNUAL] == 6


# --- "on the placed day, not before" -------------------------------------------------------------
def test_monthly_is_not_due_the_day_before_its_placement_and_is_due_on_it():
    anchored = _utc(2026, 3, 2)  # placed on the 15th, anchored just after the 1st
    common = {"day_of_month": 15, "anchor_month": 1, "anchored_at": anchored}

    assert not is_due(
        WatchPreset.MONTHLY, now=_utc(2026, 3, 14, 23), last_checked_at=None, **common
    )
    assert is_due(WatchPreset.MONTHLY, now=_utc(2026, 3, 15), last_checked_at=None, **common)


def test_quarterly_skips_the_months_outside_its_set():
    # Anchored in January → fires Jan / Apr / Jul / Oct on the 10th.
    common = {"day_of_month": 10, "anchor_month": 1, "anchored_at": _utc(2026, 1, 11)}
    # February and March are not in the set, even well past the 10th.
    assert not is_due(WatchPreset.QUARTERLY, now=_utc(2026, 3, 31), last_checked_at=None, **common)
    # April is.
    assert is_due(WatchPreset.QUARTERLY, now=_utc(2026, 4, 10), last_checked_at=None, **common)


def test_semiannual_fires_twice_a_year_at_its_anchor():
    common = {"day_of_month": 5, "anchor_month": 2, "anchored_at": _utc(2026, 2, 6)}
    # March–July are outside the {Feb, Aug} set.
    assert not is_due(WatchPreset.SEMIANNUAL, now=_utc(2026, 7, 31), last_checked_at=None, **common)
    assert is_due(WatchPreset.SEMIANNUAL, now=_utc(2026, 8, 5), last_checked_at=None, **common)


def test_a_check_at_the_firing_instant_does_not_immediately_refire():
    fired = _utc(2026, 3, 15)
    assert not is_due(
        WatchPreset.MONTHLY,
        day_of_month=15,
        anchor_month=1,
        now=fired,
        last_checked_at=fired,
        anchored_at=_utc(2026, 1, 1),
    )
    # …but the next month's placement does.
    assert is_due(
        WatchPreset.MONTHLY,
        day_of_month=15,
        anchor_month=1,
        now=_utc(2026, 4, 15),
        last_checked_at=fired,
        anchored_at=_utc(2026, 1, 1),
    )


def test_a_missed_placement_fires_on_the_next_check_rather_than_waiting_a_whole_period():
    """Nothing ran for two months; the first tick after that still fires exactly once."""
    assert is_due(
        WatchPreset.MONTHLY,
        day_of_month=1,
        anchor_month=1,
        now=_utc(2026, 5, 20),
        last_checked_at=_utc(2026, 3, 2),
        anchored_at=_utc(2026, 1, 1),
    )


# --- placement details ---------------------------------------------------------------------------
def test_a_short_month_clamps_to_its_last_day_rather_than_skipping():
    assert placed_day(2026, 2, 31) == 28  # 2026 is not a leap year
    assert placed_day(2028, 2, 31) == 29  # 2028 is
    assert firing_instant(2026, 2, 31) == _utc(2026, 2, 28)


def test_month_membership_is_modular_in_both_directions():
    assert month_is_placed(WatchPreset.QUARTERLY, 10, 1)  # Oct anchor → Jan is in the set
    assert not month_is_placed(WatchPreset.QUARTERLY, 10, 2)
    assert all(month_is_placed(WatchPreset.MONTHLY, 7, m) for m in range(1, 13))


def test_next_firing_walks_into_the_following_year():
    nxt = next_firing_after(
        WatchPreset.SEMIANNUAL, day_of_month=20, anchor_month=1, after=_utc(2026, 7, 21)
    )
    assert nxt == _utc(2027, 1, 20)


def test_a_naive_clock_is_read_as_utc_rather_than_raising():
    naive = dt.datetime(2026, 3, 1)
    assert next_firing_after(
        WatchPreset.MONTHLY, day_of_month=9, anchor_month=1, after=naive
    ) == _utc(2026, 3, 9)
