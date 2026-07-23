"""Source-usability judge thresholds — the config seam Ry calibrates post-prototype (issue #97).

The judge is deliberately minimal (ADR 0004: *"we can't give the judge too many rules to start"*).
The few numbers it *does* turn on — how much prose counts as "real prose", how many named columns
make a spreadsheet tabular — are **not** hardcoded constants scattered through the judge; they live
here, in one small value object, so Ry can retune them after seeing real sources without touching
the judge's logic. The defaults are **lenient on purpose**: a low bar to be called usable, so a real
source is rarely fought, rather than strict (which would reject borderline-real sources).

**The seam reaches the running application**, which is what makes it a config change rather than a
code change: :func:`load_usability_thresholds` reads
``<data-dir>/config/source-usability.json`` — the same per-instance config directory the auth and
guardrail configs use (spec 07's data-directory seam, so a test instance calibrates independently of
production) — and the app wires the result into every ingest. Retuning is editing that file and
restarting the instance; no redeploy, no code edit. A missing or malformed file leaves the defaults
untouched.

Nothing here renders to a merchant (D-023): thresholds are internal calibration, never copy.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - import cycle guard; only needed for the annotation
    from pdpd.config import InstanceConfig

#: The per-instance config file the thresholds are read from, under ``<data-dir>/config/``.
USABILITY_CONFIG_FILE = "source-usability.json"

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
    clear. Both default **lenient** — the judge starts trusting, and Ry tightens from evidence
    rather than guessing strict up front.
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


#: The lenient starting calibration the judge uses until Ry supplies his own (issue #97).
DEFAULT_USABILITY_THRESHOLDS = UsabilityThresholds()


def _positive_int(raw: object, fallback: int) -> int:
    """A positive integer from untrusted config JSON, else ``fallback`` (never a silent zero)."""
    if isinstance(raw, bool) or not isinstance(raw, int):
        return fallback
    return raw if raw >= 1 else fallback


def load_usability_thresholds(config: InstanceConfig) -> UsabilityThresholds:
    """Read ``<data-dir>/config/source-usability.json`` over the code defaults.

    The whole point of the seam: the floors are calibrated per instance, from a file, without a code
    change or a redeploy. A missing, unreadable, or non-object file yields the defaults unchanged; a
    non-positive or non-integer value is ignored per key rather than being allowed to make the judge
    call everything usable. Unknown keys are ignored.
    """
    path = config.config_dir / USABILITY_CONFIG_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DEFAULT_USABILITY_THRESHOLDS
    if not isinstance(raw, dict):
        return DEFAULT_USABILITY_THRESHOLDS
    return UsabilityThresholds(
        min_prose_chars=_positive_int(
            raw.get("min_prose_chars"), DEFAULT_USABILITY_THRESHOLDS.min_prose_chars
        ),
        min_named_columns=_positive_int(
            raw.get("min_named_columns"), DEFAULT_USABILITY_THRESHOLDS.min_named_columns
        ),
    )


__all__ = [
    "USABILITY_CONFIG_FILE",
    "UsabilityThresholds",
    "DEFAULT_USABILITY_THRESHOLDS",
    "load_usability_thresholds",
]
