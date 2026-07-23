"""Surgical supersession — swap a part number in place, add a "previous part numbers" line (#98).

Spec 01 §16.5. When a manufacturer supersedes a part number, the merchant's page must *say the new
number* and *keep the old one findable* — and nothing else about the page may move. A wholesale
re-generation would be the easy implementation and the wrong one: it churns copy the merchant
approved, it invalidates their proofreading, and it makes the M4 revert a blunt instrument instead
of a precise one.

So this module does exactly two things to a body:

1. **Substitutes** the old part number with the new one, in place, at every prose occurrence.
2. **Adds (or extends) one line** recording the previous number(s): a bare ``<p>`` carrying
   ``"<label>: <numbers>"``.

Everything else is byte-identical. The edit runs **through the M2 fence-and-mask** rather than over
raw HTML, which buys two properties for free:

* **Load-bearing markup is untouched.** A part number inside a tracking pixel, a review widget, a
  shortcode or a JSON-LD block is masked to a token before the substitution runs and restored
  verbatim after, so structured data is never silently rewritten by a copy edit. That is the M2
  contract, and supersession inherits it instead of re-deciding it.
* **The result is verified.** :func:`~pdpd.ai.fence_mask.verify_reinjection` proves every token came
  back exactly once and the tree still parses; a failure returns the body **unchanged** rather than
  a half-edit — the same failure posture as an NL turn (spec 01 §4).

**Why the line carries no marker attribute.** A ``data-pdpd="…"`` hook would be the obvious way to
let a client find the line — and it is exactly wrong here. Measured against the M3 judge: any
``data-*`` attribute makes its element a ``hooked_wrapper`` **hard** finding when it later
disappears, so a marked line turns the very next revert into ``judge_blocked``
(``judge_tier1(superseded, original).outcome == "hard_fail"``, kind ``hooked_wrapper``, detail
``data-pdpd="previous-part-numbers"``). With a bare ``<p>`` both directions judge ``pass``. pdpd
does not staple hooks into a merchant's copy; the line is found by its label, which is why
:func:`previous_part_numbers` takes the same ``label`` that wrote it.

Boundaries. The substitution is word-bounded on part-number characters, so ``AW-3000`` does not
match inside ``AW-30001``. A number already recorded as previous is never re-substituted — history
stays history. A body that does not contain the old number is returned untouched with a machine
reason code (D-023: the caller renders the copy).

``label`` is the one string this module puts on a merchant's page, and it is a **parameter with a
default**, not a hard-coded sentence: the client owns the wording (and its translation), the server
owns the placement.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from enum import StrEnum

from pdpd.ai.fence_mask import FenceMaskError, fence_and_mask, verify_reinjection

__all__ = [
    "DEFAULT_PREVIOUS_LABEL",
    "SupersessionReason",
    "SupersessionResult",
    "previous_line_pattern",
    "previous_part_numbers",
    "supersede_part_number",
]

#: The default label. A parameter, not a fixed sentence: the caller may pass its own wording.
DEFAULT_PREVIOUS_LABEL = "Previous part numbers"

#: Characters that continue a part number — the substitution's word boundary.
_PART_CHARS = r"0-9A-Za-z"


def previous_line_pattern(label: str) -> re.Pattern[str]:
    """The regex that finds an existing previous-numbers line written under ``label``.

    Label-based, because the line deliberately carries no marker attribute (see the module
    docstring). A merchant who rewrites the label detaches the line from this lookup, and the next
    supersession appends a fresh one rather than editing copy it can no longer identify.
    """
    return re.compile(rf"<p>{re.escape(html.escape(label))}:(?P<inner>.*?)</p>", re.DOTALL)


class SupersessionReason(StrEnum):
    """Why a supersession did not change the body — a machine code (D-023), never merchant copy."""

    NOT_A_CHANGE = "not_a_change"  # the old and new numbers are the same, or one is blank
    PART_NUMBER_ABSENT = "part_number_absent"  # the body never mentions the old number
    MASK_FAILED = "mask_failed"  # the body could not be safely masked
    REINJECTION_FAILED = "reinjection_failed"  # the edit did not verify — nothing was applied


@dataclass(frozen=True)
class SupersessionResult:
    """The outcome of one supersession edit.

    On ``changed=False`` the ``body`` is the **input**, byte for byte — a refusal never half-edits.
    """

    body: str
    changed: bool
    replacements: int = 0
    previous_numbers: tuple[str, ...] = ()
    reason: SupersessionReason | None = None


def _boundary_re(number: str) -> re.Pattern[str]:
    """Match ``number`` only where it is not part of a longer part number."""
    escaped = re.escape(number)
    return re.compile(rf"(?<![{_PART_CHARS}-]){escaped}(?![{_PART_CHARS}-])")


def _parse_previous(inner: str, label: str) -> list[str]:
    """The numbers recorded in an existing previous-numbers line, oldest first."""
    text = html.unescape(inner)
    prefix = f"{label}:"
    if text.startswith(prefix):
        text = text[len(prefix) :]
    return [part.strip() for part in text.split(",") if part.strip()]


def previous_part_numbers(body: str, *, label: str = DEFAULT_PREVIOUS_LABEL) -> tuple[str, ...]:
    """The part numbers a body already records as previous (empty when it records none)."""
    match = previous_line_pattern(label).search(body or "")
    if match is None:
        return ()
    return tuple(_parse_previous(match.group("inner"), label))


def _render_previous_line(numbers: list[str], label: str) -> str:
    joined = ", ".join(html.escape(n) for n in numbers)
    return f"<p>{html.escape(label)}: {joined}</p>"


def supersede_part_number(
    body: str,
    *,
    old: str,
    new: str,
    label: str = DEFAULT_PREVIOUS_LABEL,
) -> SupersessionResult:
    """Swap ``old`` for ``new`` in place and record ``old`` as a previous part number.

    Returns the edited body with **only** those two differences, or the input untouched plus a
    machine reason code. Never raises for an expected failure.
    """
    old = (old or "").strip()
    new = (new or "").strip()
    if not old or not new or old == new:
        return SupersessionResult(body=body, changed=False, reason=SupersessionReason.NOT_A_CHANGE)

    try:
        mask = fence_and_mask(body)
    except FenceMaskError:
        return SupersessionResult(body=body, changed=False, reason=SupersessionReason.MASK_FAILED)

    # Lift any existing previous-numbers line out before substituting: the old numbers it lists are
    # history and must not be rewritten by this edit.
    existing = previous_line_pattern(label).search(mask.masked)
    recorded: list[str] = []
    working = mask.masked
    if existing is not None:
        recorded = _parse_previous(existing.group("inner"), label)
        working = working[: existing.start()] + working[existing.end() :]

    edited, replacements = _boundary_re(old).subn(new, working)
    if replacements == 0:
        return SupersessionResult(
            body=body, changed=False, reason=SupersessionReason.PART_NUMBER_ABSENT
        )

    numbers = [*recorded, old] if old not in recorded else recorded
    edited = f"{edited}{_render_previous_line(numbers, label)}"

    verification = verify_reinjection(edited, mask.tokens)
    if not verification.ok:
        return SupersessionResult(
            body=body, changed=False, reason=SupersessionReason.REINJECTION_FAILED
        )

    return SupersessionResult(
        body=verification.reinjected or body,
        changed=True,
        replacements=replacements,
        previous_numbers=tuple(numbers),
    )
