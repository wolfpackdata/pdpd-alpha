"""Unit: THE DETERMINISTIC VETO invariant (spec 05 §1/§4, research §8.3, issue #40).

The single load-bearing property of the whole judge: **no model output may ever pass a page.**
Tier 2 (a model) can protect *more* — classify an unknown entity as load-bearing, add an advisory
— but it can never unprotect, never remove a finding, never upgrade an outcome to pass. The moment
a model can say "looks fine to me" and a description goes live, pdpd has traded a provable
guarantee for a probabilistic one. These tests assert the veto holds, by construction.
"""

from __future__ import annotations

import pytest

from pdpd.judge import apply_tier2, judge, judge_tier1
from pdpd.judge.report import HARD_FAIL, PASS, SOFT_FAIL, Finding, Verdict, outcome_for

pytestmark = pytest.mark.unit

# A rewrite that drops a Judge.me widget — a genuine hard fail.
_ORIGINAL = (
    '<div class="jdgm-widget"></div><p class="prose">A warm and honest woollen throw here.</p>'
)
_HAZARD = '<p class="prose">A warm and honest woollen throw here.</p>'


def _protection(severity: str = "hard") -> Finding:
    return Finding(
        kind="unknown", severity=severity, detail="x", cause="unclassified", consequence="y"
    )


def test_tier2_cannot_upgrade_a_hard_fail_to_pass():
    tier1 = judge_tier1(_ORIGINAL, _HAZARD)
    assert tier1.outcome == HARD_FAIL

    # A model that "says it's fine" contributes no findings — the hard fail must stand.
    assert apply_tier2(tier1, []).outcome == HARD_FAIL
    # A model that hands back a bogus pass-shaped soft note cannot lower the outcome either.
    assert apply_tier2(tier1, [_protection("soft")]).outcome == HARD_FAIL


def test_tier2_can_only_add_protection_never_remove_it():
    tier1 = judge_tier1(_ORIGINAL, _HAZARD)
    merged = apply_tier2(tier1, [_protection("hard")])
    # Every tier-1 finding survives; tier 2 only appended.
    assert set(tier1.findings) <= set(merged.findings)
    assert len(merged.findings) == len(tier1.findings) + 1
    assert merged.tier_reached == 2


def test_tier2_can_protect_a_page_tier1_passed():
    """Protection flows one way: a model may turn a pass into a fail (unknown → protected)."""
    clean = "<p class='prose'>A perfectly clean prose rewrite with nothing load-bearing at all.</p>"
    tier1 = judge_tier1(clean, clean.replace("clean", "tidy"))
    assert tier1.outcome == PASS
    merged = apply_tier2(tier1, [_protection("hard")])
    assert merged.outcome == HARD_FAIL  # the model protected something — it can only tighten


def test_the_judge_convenience_never_passes_a_page_tier1_hard_failed():
    """No tier-2 input to ``judge()`` yields a pass when tier 1 hard-failed — the veto E2E."""
    for extra in ([], [_protection("soft")], [_protection("hard")]):
        verdict = judge(_ORIGINAL, _HAZARD, tier2_findings=extra)
        assert verdict.outcome != PASS


def test_outcome_is_monotonic_in_findings():
    """``outcome_for`` never lowers severity as findings are added — the veto's arithmetic."""
    assert outcome_for([]) == PASS
    assert outcome_for([_protection("soft")]) == SOFT_FAIL
    assert outcome_for([_protection("soft"), _protection("hard")]) == HARD_FAIL
    # Adding to a hard set stays hard.
    assert outcome_for([_protection("hard"), _protection("soft")]) == HARD_FAIL


def test_apply_tier2_has_no_channel_to_express_a_pass():
    """Structural: ``apply_tier2`` takes only *findings* — there is no argument that says 'pass'."""
    hard = Verdict(outcome=HARD_FAIL, findings=(_protection("hard"),), tier_reached=1)
    # Whatever findings a model returns, the outcome is recomputed over the union — only up.
    assert apply_tier2(hard, []).outcome == HARD_FAIL
    assert apply_tier2(hard, [_protection("hard")]).outcome == HARD_FAIL
