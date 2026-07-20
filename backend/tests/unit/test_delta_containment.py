"""Delta and tail containment — the free path's verification primitives (issue #44).

Whole-value containment answers *"is this text on the page"*. On the free path that is the wrong
question and it fails **open**: a normal edit is a small delta on a large body, so a page nobody
has touched already contains ~95% of the candidate and containment passes before the merchant
pastes anything. These two primitives ask the questions that actually distinguish a landed paste
from an untouched page:

* :func:`delta_containment` — did *what changed* change on the page (added present, removed gone),
  and did it change **there**: the edit's junction shingles pin the new wording to the spot the
  edit put it in, so text the theme already renders elsewhere cannot stand in for a paste;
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


# --- the positional half: text on the page somewhere is not text on the page *here* -----------
#
# `added_found` and `removed_present` are set-membership measures, and set membership cannot tell
# "these words are on the page" from "these words are on the page **here**". Append text the theme
# already renders elsewhere — shipping terms, a returns window, a warranty line — and every added
# shingle is found on a page nobody has touched. Only the two windows spanning the join are new,
# so `added_found` tends to (n-2)/n and crosses *any* fixed threshold once the append is long
# enough. These tests pin the junction check that closes it, and pin the counterfactual with it.

#: The boilerplate a theme puts in a "Shipping & returns" tab — and the text merchants most often
#: append to their own descriptions. That overlap is the whole hazard.
_THEME_BOILERPLATE = (
    "Free shipping on every order over fifty dollars and free returns for thirty days no "
    "questions asked and a two year warranty on every woven item we sell"
)


def _storefront(
    description_html: str, *, tab_heading: str = "<h3>Shipping and returns</h3>"
) -> str:
    """A page shaped like a storefront: chrome around the description, not a bare body."""
    return (
        '<div class="announcement">Winter sale now on.</div>'
        "<nav><a>Home</a><a>Shop</a></nav>"
        f'<main><h1>Nordic Wool Throw</h1><div class="product-description">{description_html}</div>'
        f'<div class="tab">{tab_heading}<p>{_THEME_BOILERPLATE}</p></div></main>'
        "<footer><p>Customer care. Copyright 2026.</p></footer>"
    )


@pytest.mark.parametrize("words", [14, 22, 30])
@pytest.mark.parametrize("style", ["inline", "block"])
def test_appending_text_the_theme_already_shows_does_not_verify_an_untouched_page(
    words: int, style: str
) -> None:
    """The defect, stated as a fact: nothing was pasted, so nothing landed — at any length.

    14 words is where ``added_found`` first crosses 0.85; 30 is well past it. The verdict must not
    depend on how much was appended, which is exactly what a ratio over added shingles cannot
    promise and a junction check can.
    """
    added = " ".join(_THEME_BOILERPLATE.split()[:words])
    candidate = (
        BASELINE.replace("</p>", f" {added}</p>")
        if style == "inline"
        else BASELINE + f"<p>{added}</p>"
    )
    delta = delta_containment(BASELINE, candidate, _storefront(BASELINE), DEFAULT_CONFIG)
    assert delta.landed is False
    assert delta.junctions_found < DEFAULT_CONFIG.match_threshold


@pytest.mark.parametrize("words", [14, 22, 30])
def test_the_added_shingle_ratio_alone_would_have_passed_those(words: int) -> None:
    """The counterfactual, pinned in the suite rather than in a report.

    Without the junction check these appends verified — and the longer the append, the more
    comfortably they did. Raising ``match_threshold`` never fixes it: (n-2)/n tends to 1.0.
    """
    added = " ".join(_THEME_BOILERPLATE.split()[:words])
    candidate = BASELINE.replace("</p>", f" {added}</p>")
    delta = delta_containment(BASELINE, candidate, _storefront(BASELINE), DEFAULT_CONFIG)
    assert delta.added_found >= DEFAULT_CONFIG.match_threshold
    assert delta.removed_present <= 1.0 - DEFAULT_CONFIG.match_threshold


@pytest.mark.parametrize("words", [14, 22, 30])
@pytest.mark.parametrize("style", ["inline", "block"])
def test_the_same_append_verifies_once_it_is_actually_pasted(words: int, style: str) -> None:
    """The other half of the guard: the check must still say yes to the merchant who did paste.

    The theme's own copy of the boilerplate is still on the page — the honest case and the
    hazardous one differ only in whether the description itself carries it.
    """
    added = " ".join(_THEME_BOILERPLATE.split()[:words])
    candidate = (
        BASELINE.replace("</p>", f" {added}</p>")
        if style == "inline"
        else BASELINE + f"<p>{added}</p>"
    )
    delta = delta_containment(BASELINE, candidate, _storefront(candidate), DEFAULT_CONFIG)
    assert delta.landed is True
    assert delta.junctions_found == 1.0


def test_a_junction_is_not_satisfied_by_two_page_sections_that_merely_abut() -> None:
    """Flattening a page must not manufacture the adjacency the junction check looks for.

    The last word of the description and the first word of the next section are adjacent in a
    flattened string and never adjacent to a reader. Block-aware tokens are what keep a junction
    from being satisfied by a join that only exists because the markup was thrown away.
    """
    appended = BASELINE.replace("</p>", f" {_THEME_BOILERPLATE}</p>")
    # The tab abuts the description with no heading between them — the strongest form of the trap.
    page = _storefront(BASELINE, tab_heading="")
    assert delta_containment(BASELINE, appended, page, DEFAULT_CONFIG).landed is False


def test_a_platform_that_merges_the_pasted_paragraphs_is_not_a_failed_paste() -> None:
    """A false-refusal guard: re-wrapped block structure is not a paste that did not land."""
    candidate = BASELINE + f"<p>{_THEME_BOILERPLATE}</p>"
    merged = BASELINE.replace("</p>", f" {_THEME_BOILERPLATE}</p>")  # platform merged the two
    assert (
        delta_containment(BASELINE, candidate, _storefront(merged), DEFAULT_CONFIG).landed is True
    )


def test_an_edit_with_no_surviving_context_asserts_no_junction() -> None:
    """Nothing preceded this body, so there is no join to check — abstain, don't refuse.

    The junction check only ever *adds* a condition; where an edit has no surviving context to
    anchor against it must not invent a failure. The other conditions still carry the verdict.
    """
    first = "<p>An entirely new product description, written from nothing.</p>"
    delta = delta_containment("", first, _storefront(first), DEFAULT_CONFIG)
    assert delta.junction_total == 0
    assert delta.junctions_found == 1.0  # vacuous, not a failure
    assert delta.landed is True


def test_a_whole_body_replacement_still_verifies_when_it_is_on_the_page() -> None:
    """The replacement case end to end — the junction check must not make this harder."""
    replacement = "<p>An entirely different product description, sharing nothing with the old.</p>"
    delta = delta_containment(BASELINE, replacement, _storefront(replacement), DEFAULT_CONFIG)
    assert delta.landed is True


def test_a_whole_body_replacement_does_not_verify_against_an_untouched_page() -> None:
    replacement = "<p>An entirely different product description, sharing nothing with the old.</p>"
    delta = delta_containment(BASELINE, replacement, _storefront(BASELINE), DEFAULT_CONFIG)
    assert delta.landed is False
