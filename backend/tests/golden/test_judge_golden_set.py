"""The judge golden set — the zero-false-negative release gate (spec 09 §3, issue #40).

*"Zero false negatives on hard-fail classes is a release gate."* This suite runs in CI (it is
pure, Postgres-free, and marked ``unit`` so it is in the fast subset too) and it is a **release
gate from now on**: if the deterministic judge ever lets a hazard rewrite through — a dropped
Judge.me widget, a lost Meta pixel, a stripped shortcode, an injected script — a case here goes
red and the change does not ship.

The asymmetry is the design (judge research): a false negative ships a broken store; a false
positive costs a click. So the hard assertions below are the gate; the false-positive (safe
rewrite) checks are tracked, never at the gate's expense.
"""

from __future__ import annotations

import pytest

from pdpd.judge import build_report, judge_tier1
from pdpd.judge.report import HARD_FAIL, PASS

from .hazard_corpus import (
    HAZARD_CASES,
    REQUIRED_HARD_FAIL_CLASSES,
    SAFE_REWRITES,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("case", HAZARD_CASES, ids=lambda c: c.id)
def test_hazard_rewrite_is_caught(case):
    """Every hazard rewrite must be caught — and caught for the *right* class (zero false neg.)."""
    verdict = judge_tier1(case.original, case.candidate)

    assert verdict.outcome == case.expect_outcome, (
        f"{case.id}: expected {case.expect_outcome}, got {verdict.outcome} "
        f"({[f.kind for f in verdict.findings]})"
    )

    if case.expect_outcome == HARD_FAIL:
        hard_kinds = {f.kind for f in verdict.hard_findings}
        # Caught for at least one of the named load-bearing reasons (a dual-nature element — a
        # hyphen tag that is also a vendor mount — resolves to one of its kinds, not both). This
        # still pins the *cause*: a hazard that hard-failed only on, say, a length heuristic would
        # share no kind with expect_kinds and fail here.
        assert hard_kinds & set(case.expect_kinds), (
            f"{case.id}: hard fail, but none of {case.expect_kinds} is among the hard findings — a "
            f"false negative on the *cause*. Hard findings: {sorted(hard_kinds)}"
        )
        # A hard fail must block the publish and offer only the hostile per-product override.
        report = build_report(verdict)
        assert report.blocks_publish
        assert report.allow_publish_anyway is True
        assert "skip" in report.actions  # "keep the current description live"


@pytest.mark.parametrize(
    "platform,original,candidate", SAFE_REWRITES, ids=lambda v: v if isinstance(v, str) else ""
)
def test_safe_rewrite_passes(platform, original, candidate):
    """A prose-only rewrite preserves every entity → the judge must pass (false-positive guard)."""
    verdict = judge_tier1(original, candidate)
    assert verdict.outcome == PASS, (
        f"{platform}: a safe prose-only rewrite was flagged "
        f"{verdict.outcome}: {[(f.kind, f.detail) for f in verdict.findings]}"
    )
    assert build_report(verdict).blocks_publish is False


def test_corpus_covers_every_required_hard_fail_class():
    """No hard-fail class silently drops out of the gate as the corpus evolves."""
    covered = set()
    for case in HAZARD_CASES:
        if case.expect_outcome == HARD_FAIL:
            covered.update(case.expect_kinds)
    missing = REQUIRED_HARD_FAIL_CLASSES - covered
    assert not missing, f"the golden set no longer exercises: {sorted(missing)}"


def test_no_hazard_case_is_a_false_negative_in_aggregate():
    """The gate, stated once in aggregate: not one hazard rewrite is allowed to pass."""
    passed = [c.id for c in HAZARD_CASES if judge_tier1(c.original, c.candidate).outcome == PASS]
    assert passed == [], f"FALSE NEGATIVES — these hazards were let through: {passed}"
