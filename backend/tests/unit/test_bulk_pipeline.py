"""Unit: the per-page bulk pipeline's measured checks (spec 01 §12.6, issue #76).

The two gates in front of every page in a staged rollout — *does this page render the way the
evidence page does?* and *is this page wildly different from it?* — plus the fold from the publish
pipeline's seven statuses to the schema's five outcomes. All pure, so they are unit-testable
without a cluster; the run that exercises them end to end is
``tests/component/test_bulk_rollout.py``.

Each test names the counterfactual that makes it non-vacuous: what to break to watch it fail.
"""

from __future__ import annotations

import pytest

from pdpd.stores import bulk_pipeline as pipeline
from pdpd.stores import publish as publish_service

pytestmark = pytest.mark.unit


# --- the CSS-consistency check ------------------------------------------------------------------
def test_a_page_on_the_evidence_template_is_consistent():
    """**Counterfactual:** compare against anything but the evidence page's template (say, always
    return a mismatch) and this fails — every page would be bucketed and no run would publish."""
    result = pipeline.check_css_consistency(
        has_stylesheet=True, loaded_template="default", page_template="default"
    )
    assert result.checkable and result.consistent
    assert "default" in result.message


def test_a_page_on_another_template_is_bucketed_not_forced():
    """A mismatch is a *bucket*, never a publish that presses on.

    **Counterfactual:** make :func:`check_css_consistency` return ``consistent=True`` on unequal
    templates and this fails — which is exactly the state where pdpd would publish to a page whose
    rendering nobody approved.
    """
    result = pipeline.check_css_consistency(
        has_stylesheet=True, loaded_template="default", page_template="pagefly"
    )
    assert result.checkable
    assert not result.consistent
    # The message names both templates — the merchant can see what pdpd compared.
    assert "pagefly" in result.message and "default" in result.message


@pytest.mark.parametrize(
    ("has_stylesheet", "loaded"),
    [(False, "default"), (True, None)],
)
def test_an_unmeasurable_css_check_is_unmeasurable_never_a_mismatch(has_stylesheet, loaded):
    """No stylesheet, or no template on the evidence page → pdpd says it could not check.

    Reporting either as a "CSS mismatch" would be a finding about something pdpd never measured.

    **Counterfactual:** return ``checkable=True, consistent=False`` for these cases and this fails
    — and the run would tell merchants their pages mismatch a stylesheet it never loaded.
    """
    result = pipeline.check_css_consistency(
        has_stylesheet=has_stylesheet, loaded_template=loaded, page_template="default"
    )
    assert not result.checkable
    assert "could not" in result.message or "nothing to check" in result.message
    assert "mismatch" not in result.message.lower()


# --- the divergence check ------------------------------------------------------------------------
_EVIDENCE = (
    "<p>A stainless steel brake rotor built for daily driving.</p>"
    "<ul><li>Vented design</li><li>Two year warranty</li></ul>"
    "<p>Fits most saloons from 2012 onward, and installs in under an hour.</p>"
)


def test_a_page_shaped_like_the_evidence_page_is_not_divergent():
    """**Counterfactual:** drop :data:`MIN_STRUCTURE_SIMILARITY` to 1.01 (or narrow the length band
    to (1,1)) and this fails — every page would be flagged and a run would publish nothing."""
    similar = (
        "<p>A cast iron brake drum built for weekend driving.</p>"
        "<ul><li>Solid design</li><li>One year warranty</li></ul>"
        "<p>Fits most estates from 2010 onward, and installs in about an hour.</p>"
    )
    result = pipeline.measure_divergence(_EVIDENCE, similar)
    assert not result.divergent
    assert result.structure_similarity >= pipeline.MIN_STRUCTURE_SIMILARITY


def test_a_wildly_longer_page_is_flagged_with_the_number_that_flagged_it():
    """Flag-and-skip, and say what was measured — a verdict with no number is not a finding.

    **Counterfactual:** remove the length band from :func:`measure_divergence` (structure only) and
    this fails: a 30× page would sail through into a publish nobody's evidence covers.
    """
    huge = _EVIDENCE + "<p>" + ("More copy about this product. " * 400) + "</p>"
    result = pipeline.measure_divergence(_EVIDENCE, huge)
    assert result.divergent
    assert result.length_ratio > pipeline.LENGTH_RATIO_BAND[1]
    # The measured ratio and the line it was compared against are both in the message.
    assert f"{result.length_ratio:.2f}×" in result.message
    assert "review bucket" in result.message


def test_a_structurally_unrelated_page_is_flagged():
    """**Counterfactual:** compare visible text only (drop the element profile) and this fails — a
    page of the same length but an entirely different construction would be treated."""
    other = "<table><tr><td>SKU</td><td>12345</td></tr><tr><td>Weight</td><td>3kg</td></tr></table>"
    result = pipeline.measure_divergence(_EVIDENCE, other)
    assert result.divergent
    assert result.structure_similarity < pipeline.MIN_STRUCTURE_SIMILARITY


def test_divergence_numbers_are_measured_not_asserted():
    """Identical bodies measure 1.00 overlap and 1.00× length — the arithmetic, not a constant.

    **Counterfactual:** return a hard-coded similarity and this fails on the second assertion.
    """
    same = pipeline.measure_divergence(_EVIDENCE, _EVIDENCE)
    assert same.structure_similarity == 1.0
    assert same.length_ratio == 1.0
    half = pipeline.measure_divergence(_EVIDENCE, "<p>" + "x" * (len(_EVIDENCE) // 8) + "</p>")
    assert 0 < half.length_ratio < 1


# --- the outcome fold ----------------------------------------------------------------------------
def test_only_a_published_publish_is_a_published_outcome():
    """The one outcome that bills is the one status that committed a version.

    **Counterfactual:** map ``auto_reverted`` (or ``push_failed``) to ``published`` and this fails —
    and a run would bill for pages whose live copy pdpd put back the way it found it.
    """
    assert pipeline.outcome_for_publish_status(publish_service.PUBLISHED) == pipeline.PUBLISHED
    for status in (
        publish_service.JUDGE_BLOCKED,
        publish_service.YOUR_PAGE_CHANGED,
        publish_service.REFUSED_BUILDER,
        publish_service.REFUSED_HEADLESS,
        publish_service.AUTO_REVERTED,
        publish_service.PUSH_FAILED,
        "something-this-build-has-never-seen",
    ):
        assert pipeline.outcome_for_publish_status(status) != pipeline.PUBLISHED


def test_a_judge_block_is_its_own_outcome_and_a_refusal_routes_to_review():
    """**Counterfactual:** fold ``judge_blocked`` into ``error`` and this fails — the run report
    would stop distinguishing "pdpd could not prove preservation" from "pdpd broke"."""
    assert (
        pipeline.outcome_for_publish_status(publish_service.JUDGE_BLOCKED) == pipeline.JUDGE_FAILED
    )
    assert (
        pipeline.outcome_for_publish_status(publish_service.YOUR_PAGE_CHANGED)
        == pipeline.FLAGGED_SKIPPED
    )
    assert pipeline.outcome_for_publish_status(publish_service.AUTO_REVERTED) == pipeline.ERROR


def test_an_unknown_publish_status_is_an_error_not_a_publish():
    """A status this build does not know is never optimistically treated as a success.

    **Counterfactual:** make the mapping's default ``PUBLISHED`` and this fails.
    """
    assert pipeline.outcome_for_publish_status("brand_new_status") == pipeline.ERROR


# --- the escalation denominator ------------------------------------------------------------------
def test_a_tier1_only_rate_over_no_judged_pages_is_absent_not_a_hundred_percent():
    """**Counterfactual:** return ``1.0`` when ``judged == 0`` and this fails — the run would claim
    to have met the D2 ceiling on the strength of no data at all."""
    nothing = pipeline.EscalationAccounting(judged=0, tier1=0, tier2=0, unjudged=7)
    assert nothing.tier1_only_rate is None
    some = pipeline.EscalationAccounting(judged=4, tier1=3, tier2=1, unjudged=2)
    assert some.tier1_only_rate == 0.75


# --- the review-bucket reason: pdpd's own words, pinned so a mock cannot be kinder ---------------
#: The exact ``bulk_page_outcome.detail`` a CSS-mismatched review page carries, reproduced here so
#: the **frontend's** bulk-server mock can be held to it.
#:
#: This is the anchor for a defect that shipped: ``frontend/src/test/bulkServer.ts`` invented
#: kinder, merchant-worded review details than these, so its tests approved a review list nobody
#: ever sees — and the surface shipped rendering *"pdpd bucketed it"*, *"element profile"* and
#: *"judge_blocked"* straight to a merchant. That mock now copies these strings verbatim
#: (``SERVER_REVIEW_DETAILS``). **If this test goes red, that copy has drifted — update it with
#: the change.**
#:
#: The assertions state only what the functions produce; they are not an approval of the wording.
#: The wording is pdpd's own and is shared with the editor's publish surface, which is exactly why
#: the merchant-facing fix is that ``detail`` is never rendered and the surface writes its own
#: sentence from ``outcome`` (see ``ReviewPageOut`` in :mod:`pdpd.app.routers.bulk`).
_CSS_MISMATCH_DETAIL = (
    "this page renders through template 'pagefly', not the evidence page's 'default' — the page "
    "you approved says nothing about how this one renders, so pdpd bucketed it instead of "
    "publishing to it."
)


def test_the_reason_recorded_for_a_review_page_is_pdpds_own_words():
    """The two review reasons the pipeline authors, character for character.

    **Counterfactual:** change any word of either message — the reword this unit was tempted into —
    and this fails, naming the frontend mock that has to change with it. Delete the assertions and
    the mock is free to be kinder than the server again, which is the whole defect.
    """
    css = pipeline.check_css_consistency(
        has_stylesheet=True, loaded_template="default", page_template="pagefly"
    )
    assert not css.consistent
    assert css.message == _CSS_MISMATCH_DETAIL

    flagged = pipeline.measure_divergence(
        _EVIDENCE, "<table><tr><td>SKU</td><td>X</td></tr></table>"
    )
    assert flagged.divergent
    assert flagged.message == (
        "pdpd flagged this page instead of touching it: it shares "
        f"{flagged.structure_similarity:.2f} of its element profile with the evidence page "
        f"(pdpd flags below {pipeline.MIN_STRUCTURE_SIMILARITY:.2f}) and its visible text is "
        f"{flagged.length_ratio:.2f}× the evidence page's (pdpd flags outside 0.2×–5×). "
        "It is in the review bucket for you to look at."
    )

    # The third: a judge-blocked page's detail is ``f"{status}: {message}"`` (see
    # ``bulk_pipeline.publish_page``), and this is the status the mock's copy is built from.
    assert publish_service.JUDGE_BLOCKED == "judge_blocked"
