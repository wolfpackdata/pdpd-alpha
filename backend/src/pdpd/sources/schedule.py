"""Watch schedule math — fixed presets, day + month-set placement, clock-injectable (issue #98).

Spec 01 §16.5 gives three presets and nothing else: **monthly**, **every 3 months**, **every 6
months**, each *placed* by the merchant on a day of the month and (for the 3-/6-month presets) an
anchor month that fixes which months of the set it lands in. There is no cron expression and no
arbitrary interval — the vocabulary here is the whole vocabulary.

Everything in this module is **pure and clock-injectable**: no ``datetime.now()`` is read anywhere,
so a test drives a year of ticks in milliseconds. That is the same discipline the lifetime sweeps
use (:mod:`pdpd.workers.lifetime`), and it is why "the presets fire on the placed day, not before"
is an assertion rather than a wait.

Two placement rules worth stating because they are decisions, not accidents:

* **A month shorter than the placed day clamps to its last day.** Day 31 in February fires on the
  28th (29th in a leap year) — the tick is never silently skipped for a short month.
* **A watch is due when a firing instant falls in the half-open window ``(last_checked, now]``.**
  So a watch whose day has passed while nothing was running fires on the next check rather than
  waiting a whole period, and a watch checked *at* its firing instant does not immediately re-fire.

Spec 03 §7 writes the presets in shorthand (``monthly`` | ``q`` | ``semi``); the enum below spells
them out, and the mapping is the interval table :data:`PRESET_INTERVAL_MONTHS`.
"""

from __future__ import annotations

import calendar
import datetime as dt
from enum import StrEnum

__all__ = [
    "WatchPreset",
    "PRESET_INTERVAL_MONTHS",
    "MAX_PLACEMENT_DAY",
    "interval_months",
    "placed_day",
    "firing_instant",
    "month_is_placed",
    "next_firing_after",
    "is_due",
]


class WatchPreset(StrEnum):
    """The three fixed watch presets (spec 01 §16.5). Fixed — there is no custom interval."""

    MONTHLY = "monthly"
    QUARTERLY = "quarterly"  # every 3 months
    SEMIANNUAL = "semiannual"  # every 6 months


#: Preset → how many months apart its firings are.
PRESET_INTERVAL_MONTHS: dict[WatchPreset, int] = {
    WatchPreset.MONTHLY: 1,
    WatchPreset.QUARTERLY: 3,
    WatchPreset.SEMIANNUAL: 6,
}

#: The largest day a merchant may place a watch on. 28 so every month of every year contains it —
#: the clamp below still exists for a stored 29–31 (data written before this bound, or by a future
#: widening), so the two are belt and braces rather than one guarding the other.
MAX_PLACEMENT_DAY = 28


def interval_months(preset: WatchPreset | str) -> int:
    """How many months apart ``preset`` fires. Raises ``ValueError`` for an unknown preset."""
    return PRESET_INTERVAL_MONTHS[WatchPreset(preset)]


def placed_day(year: int, month: int, day_of_month: int) -> int:
    """``day_of_month`` clamped into ``(year, month)`` — a short month fires on its last day."""
    last = calendar.monthrange(year, month)[1]
    return max(1, min(int(day_of_month), last))


def firing_instant(year: int, month: int, day_of_month: int) -> dt.datetime:
    """The UTC instant a watch placed on ``day_of_month`` fires in ``(year, month)`` — midnight."""
    return dt.datetime(year, month, placed_day(year, month, day_of_month), tzinfo=dt.UTC)


def month_is_placed(preset: WatchPreset | str, anchor_month: int, month: int) -> bool:
    """Whether ``month`` is in the preset's month set, anchored at ``anchor_month``.

    ``monthly`` places every month (the anchor is ignored). ``quarterly`` places the anchor month
    and every third month after it; ``semiannual``, every sixth.
    """
    step = interval_months(preset)
    return (month - int(anchor_month)) % step == 0


def next_firing_after(
    preset: WatchPreset | str,
    *,
    day_of_month: int,
    anchor_month: int,
    after: dt.datetime,
) -> dt.datetime:
    """The first firing instant strictly after ``after``.

    Walks forward month by month from ``after``'s month — at most 12 candidate months, since the
    longest preset repeats every 6 — and returns the first placed month whose firing instant is
    later than ``after``. Naive input is read as UTC.
    """
    if after.tzinfo is None:
        after = after.replace(tzinfo=dt.UTC)
    else:
        after = after.astimezone(dt.UTC)

    year, month = after.year, after.month
    for _ in range(13):
        if month_is_placed(preset, anchor_month, month):
            candidate = firing_instant(year, month, day_of_month)
            if candidate > after:
                return candidate
        month += 1
        if month > 12:
            month = 1
            year += 1
    raise AssertionError(  # pragma: no cover - unreachable: every preset places ≥1 month in 12
        f"no firing month found within a year for preset {preset!r}"
    )


def is_due(
    preset: WatchPreset | str,
    *,
    day_of_month: int,
    anchor_month: int,
    now: dt.datetime,
    last_checked_at: dt.datetime | None,
    anchored_at: dt.datetime,
) -> bool:
    """Whether a firing instant falls in ``(last_checked_at or anchored_at, now]``.

    A watch created today is **not** due today unless its placed day is still ahead in the window;
    that is what "fires on the placed day, not before" means. Once checked, the watch measures from
    the check, so a run can never double-fire the same placement.
    """
    since = last_checked_at or anchored_at
    return next_firing_after(
        preset, day_of_month=day_of_month, anchor_month=anchor_month, after=since
    ) <= (now if now.tzinfo is not None else now.replace(tzinfo=dt.UTC))
