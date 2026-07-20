"""Delta and tail containment — the free path's verification primitives (issue #44).

Whole-value containment answers *"is this text on the page"*. On the free path that is the wrong
question and it fails **open**: a normal edit is a small delta on a large body, so a page nobody
has touched already contains ~95% of the candidate and containment passes before the merchant
pastes anything. These two primitives ask the questions that actually distinguish a landed paste
from an untouched page:

* :func:`delta_containment` — did *what changed* change on the page (added present, removed gone);
* :func:`tail_containment` — did the **end** arrive, since a clipboard paste fails at the end and
  the tail of a description is where the review widget and the structured data live.

The realistic-length body below is load-bearing, not decoration. The defect these tests pin was
invisible to fixtures ~125 characters long, where a one-phrase edit happens to land just under
the whole-value threshold — passing on an artifact of fixture length rather than on behaviour.
"""

from __future__ import annotations

import pytest

from pdpd.judge.containment import (
    DEFAULT_CONFIG,
    delta_containment,
    tail_containment,
    text_containment,
)

pytestmark = pytest.mark.unit

# ~800 characters — the length of a real merchant's product description, and the whole point of
# this fixture: at this length a small edit is a rounding error to whole-value containment.
BASELINE = (
    "<p>The Nordic wool throw is woven from long-staple Gotland wool on a shuttle loom in a mill "
    "that has run since 1892. It weighs 2.4 kilograms, which is heavy enough to sit still on a "
    "sofa and warm enough to sleep under in an unheated room. The weave is a four-shaft twill, "
    "tight enough that it sheds a spilled drink before it soaks, and the selvedge is finished by "
    "hand so it will not unravel where a machine-locked edge would. Wash it cold on wool cycle "
    "or, better, air it outside on a frosty morning and let the cold do the work. It will felt "
    "very slightly over the first year and then stop, which is the point at which most owners "
    "say it became theirs. Every throw carries a small woven tag with the loom number and the "
    "year, and the colour is undyed: the greys and browns are the fleece.</p>"
)
#: A three-word edit — the ordinary case, not a corner one.
CANDIDATE = BASELINE.replace("heavy enough to sit still", "weighty enough to stay put")


def test_the_fixture_is_long_enough_to_expose_the_defect() -> None:
    """Guard the guard: if this body shrinks, the tests below stop proving anything."""
    assert len(BASELINE) > 700


# --- the defect this exists to prevent --------------------------------------------------------
def test_whole_value_containment_passes_an_untouched_page() -> None:
    """The false success, stated as a fact rather than a worry.

    This is *not* a bug in :func:`text_containment` — it is the right answer to the question it
    is asked. It is a bug to ask it on the free path, and this test documents why.
    """
    result = text_containment(CANDIDATE, BASELINE, DEFAULT_CONFIG)
    assert result.contained is True
    assert result.ratio > 0.9


def test_delta_containment_rejects_an_edit_that_was_never_pasted() -> None:
    """The same inputs, the right question: nothing on the page changed, so nothing landed."""
    delta = delta_containment(BASELINE, CANDIDATE, BASELINE, DEFAULT_CONFIG)
    assert delta.landed is False
    assert delta.added_found == 0.0  # none of the new wording is on the page
    assert delta.removed_present == 1.0  # all of the old wording still is
    assert delta.has_delta is True


def test_delta_containment_accepts_an_edit_that_was_pasted() -> None:
    delta = delta_containment(BASELINE, CANDIDATE, CANDIDATE, DEFAULT_CONFIG)
    assert delta.landed is True
    assert delta.added_found == 1.0
    assert delta.removed_present == 0.0


# --- deletions: the half `added_found` alone would miss ---------------------------------------
_DELETED_SENTENCE = (
    "Every throw carries a small woven tag with the loom number and the year, and the colour "
    "is undyed: the greys and browns are the fleece."
)
SHORTENED = BASELINE.replace(_DELETED_SENTENCE, "")


def test_a_deletion_only_edit_is_not_verified_while_the_text_is_still_on_the_page() -> None:
    """Removing a paragraph adds no shingles, so only the removed half can catch this."""
    delta = delta_containment(BASELINE, SHORTENED, BASELINE, DEFAULT_CONFIG)
    assert delta.added_total == 0  # nothing was added — `added_found` is vacuous here
    assert delta.added_found == 1.0
    assert delta.removed_present == 1.0  # ...and the deleted copy is still live
    assert delta.landed is False


def test_a_deletion_only_edit_verifies_once_the_text_is_actually_gone() -> None:
    delta = delta_containment(BASELINE, SHORTENED, SHORTENED, DEFAULT_CONFIG)
    assert delta.removed_present == 0.0
    assert delta.landed is True


def test_a_markup_only_edit_has_no_delta_to_measure() -> None:
    """No visible text changed, so a page read cannot prove it either way — `has_delta` says so.

    The caller (the free path) turns this into an honest "we can't confirm this", never a verify.
    """
    restyled = BASELINE.replace("<p>", '<p class="lede">')
    delta = delta_containment(BASELINE, restyled, BASELINE, DEFAULT_CONFIG)
    assert delta.has_delta is False
    assert delta.added_total == 0 and delta.removed_total == 0


# --- truncation: the other way a paste lies ---------------------------------------------------
@pytest.mark.parametrize("pct", [50, 70, 80, 85, 90, 95])
def test_a_truncated_paste_fails_the_tail_check(pct: int) -> None:
    """Every partial paste is caught — including the 85–95% band whole-value containment passes.

    The tail is where the review widget, the size-chart shortcode and the JSON-LD sit, so a paste
    that drops it drops exactly what the safety check promised to preserve.
    """
    live = CANDIDATE[: int(len(CANDIDATE) * pct / 100)]
    assert tail_containment(CANDIDATE, live, DEFAULT_CONFIG).contained is False


@pytest.mark.parametrize("pct", [85, 90, 95])
def test_whole_value_containment_alone_would_have_passed_those(pct: int) -> None:
    """The counterfactual, pinned: without the tail check these truncations verified."""
    live = CANDIDATE[: int(len(CANDIDATE) * pct / 100)]
    assert text_containment(CANDIDATE, live, DEFAULT_CONFIG).contained is True


def test_a_complete_paste_passes_the_tail_check() -> None:
    result = tail_containment(CANDIDATE, CANDIDATE, DEFAULT_CONFIG)
    assert result.contained is True
    assert result.ratio == 1.0


def test_the_tail_check_tolerates_the_platforms_reformatting() -> None:
    """A false-refusal guard: re-wrapped whitespace and re-encoded entities are not truncation."""
    reformatted = CANDIDATE.replace("</p>", "</p>\n").replace(". ", ".  ")
    assert tail_containment(CANDIDATE, reformatted, DEFAULT_CONFIG).contained is True


def test_a_short_value_falls_back_to_whole_value_containment() -> None:
    """Too few shingles for a meaningful tail — measuring one would just be measuring noise."""
    short = "<p>Warm wool throw, woven in Gotland.</p>"
    assert (
        tail_containment(short, short, DEFAULT_CONFIG).ratio
        == text_containment(short, short, DEFAULT_CONFIG).ratio
    )
