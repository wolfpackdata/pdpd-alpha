"""Unit: supersession is surgical — the number, the line, and nothing else (issue #98).

The acceptance says the edit must touch *only* the part-number line and add the previous-numbers
line. This file proves that as a **diff**: strip the appended line, map the new number back to the
old, and the result must equal the input byte for byte.

Counterfactuals (recorded in the build report):

* Replacing the fence-and-mask round trip with a plain ``str.replace`` over the raw body makes
  ``test_a_part_number_inside_load_bearing_markup_is_not_rewritten`` fail — the script's ``mpn``
  gets rewritten.
* Dropping the word boundary makes ``test_a_longer_part_number_is_not_a_match`` fail —
  ``AW-30001`` becomes ``AW-31001``.
* Returning the round-tripped body instead of the input on a miss makes
  ``test_an_absent_part_number_returns_the_input_untouched`` fail on identity.
* Marking the added line with ``data-pdpd="previous-part-numbers"`` makes
  ``test_the_edit_judges_clean_in_both_directions`` fail — the M3 judge scores the marker's later
  loss a hard ``hooked_wrapper`` finding, which is what would block the revert.
"""

from __future__ import annotations

import re

import pytest

from pdpd.sources.supersession import (
    DEFAULT_PREVIOUS_LABEL,
    SupersessionReason,
    previous_part_numbers,
    supersede_part_number,
)

pytestmark = pytest.mark.unit

# A hazard-shaped body: a script carrying the part number, a shortcode, prose mentioning it twice,
# and a near-miss part number that must survive untouched.
BODY = (
    '<script type="application/ld+json">{"mpn":"AW-3000"}</script>'
    '<p class="prose">Acme Widget AW-3000 — the AW-30001 bracket sold separately.</p>'
    '[size_chart id="7"]'
    '<div id="specs"><p class="prose">Part number: AW-3000. Hand wash cold.</p></div>'
)


_PREVIOUS_LINE = re.compile(rf"<p>{DEFAULT_PREVIOUS_LABEL}:.*?</p>\Z", re.DOTALL)


def test_the_number_is_swapped_in_place_and_the_previous_line_is_added():
    result = supersede_part_number(BODY, old="AW-3000", new="AW-3100")

    assert result.changed
    assert result.replacements == 2  # both prose mentions, not the masked script
    assert result.previous_numbers == ("AW-3000",)
    assert "<p>Previous part numbers: AW-3000</p>" in result.body


def test_the_diff_is_only_the_number_and_the_new_line():
    """The exact surgical claim: strip the added line, map the new number back, get the input.

    ``AW-3100`` does not occur in the input, so mapping it back is unambiguous — the equality can
    only hold if *every other byte* of the body survived the edit.
    """
    result = supersede_part_number(BODY, old="AW-3000", new="AW-3100")

    assert "AW-3100" not in BODY  # the mapping-back is unambiguous
    line = _PREVIOUS_LINE.search(result.body)
    assert line is not None, "the previous-numbers line is appended at the end"

    core = result.body[: line.start()]
    assert core.replace("AW-3100", "AW-3000") == BODY


def test_a_part_number_inside_load_bearing_markup_is_not_rewritten():
    """The JSON-LD block is masked before the swap and restored verbatim (the M2 contract)."""
    result = supersede_part_number(BODY, old="AW-3000", new="AW-3100")
    assert '<script type="application/ld+json">{"mpn":"AW-3000"}</script>' in result.body
    assert '[size_chart id="7"]' in result.body


def test_a_longer_part_number_is_not_a_match():
    result = supersede_part_number(BODY, old="AW-3000", new="AW-3100")
    assert "AW-30001" in result.body  # the bracket's number survives
    assert "AW-31001" not in result.body


def test_a_second_supersession_extends_the_same_line_rather_than_adding_another():
    once = supersede_part_number(BODY, old="AW-3000", new="AW-3100")
    twice = supersede_part_number(once.body, old="AW-3100", new="AW-3200")

    assert twice.changed
    assert twice.previous_numbers == ("AW-3000", "AW-3100")
    assert twice.body.count("<p>Previous part numbers:") == 1
    assert previous_part_numbers(twice.body) == ("AW-3000", "AW-3100")
    # The history is history: the earlier number is not re-swapped by the later edit.
    assert "AW-3000" in twice.body


def test_an_absent_part_number_returns_the_input_untouched():
    result = supersede_part_number(BODY, old="ZZ-1", new="ZZ-2")
    assert not result.changed
    assert result.reason is SupersessionReason.PART_NUMBER_ABSENT
    assert result.body == BODY  # identity, not a round trip


def test_a_non_change_is_refused_with_a_code():
    same = supersede_part_number(BODY, old="AW-3000", new="AW-3000")
    assert not same.changed and same.reason is SupersessionReason.NOT_A_CHANGE
    blank = supersede_part_number(BODY, old="", new="AW-3100")
    assert not blank.changed and blank.reason is SupersessionReason.NOT_A_CHANGE


def test_the_label_is_the_callers_and_is_not_baked_in():
    result = supersede_part_number(
        BODY, old="AW-3000", new="AW-3100", label="Numéros de pièce précédents"
    )
    assert "Numéros de pièce précédents: AW-3000" in result.body
    assert previous_part_numbers(result.body, label="Numéros de pièce précédents") == ("AW-3000",)


def test_the_edit_judges_clean_in_both_directions():
    """The supersession passes M3 going forward **and** coming back — so a revert is not blocked.

    This is the property that forced the line to carry no marker attribute: the judge scores a
    disappearing ``data-*`` hook a hard finding, so a marked line would make every revert of a
    supersession ``judge_blocked``.
    """
    from pdpd.judge.tier1 import judge_tier1

    result = supersede_part_number(BODY, old="AW-3000", new="AW-3100")
    assert judge_tier1(BODY, result.body).outcome == "pass"
    assert judge_tier1(result.body, BODY).outcome == "pass", "reverting the edit must not hard-fail"


def test_the_previous_numbers_line_carries_no_stylesheet_class():
    """Hard constraint 3: generated markup may not invent classes. The line uses none."""
    result = supersede_part_number(BODY, old="AW-3000", new="AW-3100")
    line = _PREVIOUS_LINE.search(result.body)
    assert line is not None
    assert "class=" not in line.group(0)
    # …and no attribute at all: a ``data-*`` hook would make the line un-removable (the M3 judge
    # scores its later loss a hard ``hooked_wrapper`` finding, measured in the module docstring).
    assert line.group(0).startswith("<p>")
