"""Source-usability judge thresholds — the config seam Ry calibrates post-prototype (issue #97).

The judge is deliberately minimal (ADR 0004: *"we can't give the judge too many rules to start"*).
The few numbers it *does* turn on — how much prose counts as "real prose", how many named columns
make a spreadsheet tabular — are **not** hardcoded constants scattered through the judge; they live
here, in one small value object, so Ry can retune them after seeing real sources without touching
the judge's logic. The defaults are **conservative on purpose**: they start the judge lenient (a
low bar to be called usable, so a real source is rarely fought) rather than strict (which would
reject borderline-real sources). Loosening or tightening is a config change, not a code change.

Nothing here renders to a merchant (D-023): thresholds are internal calibration, never copy.
"""

from __future__ import annotations

from dataclasses import dataclass

#: The lenient floor a prose blurb must clear to count as "real prose" (chars). Conservative =
#: low, so a short-but-real manufacturer blurb is not fought; Ry raises it if noise slips through.
_DEFAULT_MIN_PROSE_CHARS = 40

#: The fewest *named* columns (not ``column_N`` placeholders) that make a table "recognizably
#: tabular". Two is the lenient floor — a key/value sheet already qualifies.
_DEFAULT_MIN_NAMED_COLUMNS = 2


@dataclass(frozen=True)
class UsabilityThresholds:
    """The tunable knobs of the usability judge (issue #97).

    Frozen so a judgment can never mutate the calibration mid-run. ``min_prose_chars`` is the
    floor a name+prose source must clear; ``min_named_columns`` is the floor a tabular source must
    clear. Both default conservative (lenient) — the judge starts trusting, and Ry tightens from
    evidence rather than guessing strict up front.
    """

    min_prose_chars: int = _DEFAULT_MIN_PROSE_CHARS
    min_named_columns: int = _DEFAULT_MIN_NAMED_COLUMNS

    def __post_init__(self) -> None:
        # A non-positive floor would make the judge call *everything* usable — never a valid
        # calibration. Guard it so a mistuned config fails loudly, not silently-permissive.
        if self.min_prose_chars < 1:
            raise ValueError("min_prose_chars must be >= 1")
        if self.min_named_columns < 1:
            raise ValueError("min_named_columns must be >= 1")


#: The conservative starting calibration the judge uses until Ry supplies his own (issue #97).
DEFAULT_USABILITY_THRESHOLDS = UsabilityThresholds()


__all__ = ["UsabilityThresholds", "DEFAULT_USABILITY_THRESHOLDS"]
