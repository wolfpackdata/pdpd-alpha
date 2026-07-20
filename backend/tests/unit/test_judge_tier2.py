"""Unit: tier 2 — the model tier's pure logic (spec 05 §1-2/§6, research §5, issue #42).

Covers the SKU-invariant fingerprint (one call per widget), the fail-closed classification parser
(garbage → protected), the always-protective annotation finding, and the veto invariant extended
to tier 2 (no tier-2 output upgrades an outcome to pass). No DB, no gateway ownership.
"""

from __future__ import annotations

import json

import pytest

from pdpd.judge import judge_tier1
from pdpd.judge.report import HARD_FAIL, PASS
from pdpd.judge.tier1 import apply_tier2
from pdpd.judge.tier2 import (
    Tier2Classification,
    build_triage_prompt,
    classification_to_finding,
    collect_triage_targets,
    entity_fingerprint,
    lost_triage_targets,
    normalized_signature,
    parse_classification,
)
from pdpd.seams.model_gateway import ModelResult, StubModelGateway

pytestmark = pytest.mark.unit

# A custom-element reviews widget the deterministic tier protects but cannot name in merchant terms.
_WIDGET = '<review-widget data-product-id="{pid}" class="rw-mount"></review-widget>'
_ORIGINAL = f'<p class="prose">A warm, honest woollen throw.</p>{_WIDGET.format(pid="123456")}'
_DROPPED = '<p class="prose">A warm, honest woollen throw, beautifully made.</p>'


def _model_result(text: str, model: str = "test-model") -> ModelResult:
    return ModelResult(text=text, input_tokens=10, output_tokens=5, model=model)


# --- fingerprint: SKU-invariant ------------------------------------------------------------


def test_same_widget_different_sku_fingerprints_identically():
    """The whole cost model: the same widget across SKUs is one fingerprint, hence one call."""
    a = entity_fingerprint(_WIDGET.format(pid="123456"))
    b = entity_fingerprint(_WIDGET.format(pid="999888777"))
    assert a == b


def test_different_widgets_fingerprint_differently():
    a = entity_fingerprint('<review-widget class="rw-mount"></review-widget>')
    b = entity_fingerprint('<upsell-widget class="up-mount"></upsell-widget>')
    assert a != b


def test_signature_drops_text_and_values_but_keeps_structure():
    sig = normalized_signature('<div id="x99" class="a-mount" data-k="v">hello 4321</div>')
    assert "hello" not in sig  # text dropped
    assert "a-mount" in sig  # structural class kept
    assert "data-k" in sig  # attribute name kept
    assert "\nv" not in sig and "=v" not in sig  # attribute value dropped


# --- collecting targets --------------------------------------------------------------------


def test_collect_triage_targets_finds_the_unnamed_widget():
    targets = collect_triage_targets(_ORIGINAL)
    assert any(t.kind == "custom_element" for t in targets.values())
    # A named vendor widget (Judge.me) is NOT a triage target — it already has a merchant name.
    named = '<div class="jdgm-widget"></div>'
    assert collect_triage_targets(named) == {}


def test_lost_triage_targets_are_exactly_what_the_candidate_dropped():
    lost = lost_triage_targets(_ORIGINAL, _DROPPED)
    assert len(lost) == 1
    assert lost[0].kind == "custom_element"
    # If the widget survives, there is nothing to triage.
    assert lost_triage_targets(_ORIGINAL, _ORIGINAL) == []


# --- fail-closed parsing -------------------------------------------------------------------


def test_stub_completion_is_never_trusted_falls_closed_to_protected():
    """The deterministic stub returns a digest, not JSON — every classification is protective."""
    stub = StubModelGateway()
    result = stub.complete(build_triage_prompt("review-widget"))
    c = parse_classification("fp", result)
    assert c.confident is False
    assert c.load_bearing is True  # protect
    assert c.category == "unidentified"
    assert c.merchant_explanation  # a real merchant-English sentence, not empty


@pytest.mark.parametrize(
    "text",
    [
        "not json at all",
        "[]",  # JSON, but not an object
        '{"label": "a widget"}',  # missing category
        '{"category": "reviews"}',  # missing label
        '{"category": "", "label": ""}',  # empty
        "",  # empty completion
    ],
)
def test_malformed_or_incomplete_model_output_falls_closed(text):
    c = parse_classification("fp", _model_result(text))
    assert c.confident is False
    assert c.load_bearing is True


def test_well_formed_json_is_trusted():
    payload = {
        "category": "reviews_widget",
        "label": "a customer reviews widget",
        "load_bearing": True,
        "explanation": "This looks like your reviews widget; losing it drops your star ratings.",
        "repair": "Keep the widget element from your original description.",
        "confidence": 0.9,
    }
    c = parse_classification("fp", _model_result(json.dumps(payload)))
    assert c.confident is True
    assert c.category == "reviews_widget"
    assert "reviews widget" in c.label
    assert "star ratings" in c.merchant_explanation


# --- the annotation finding is always protective -------------------------------------------


def test_classification_to_finding_is_always_hard_even_when_model_says_harmless():
    """Never unprotect an unknown: a confident 'not load-bearing' still yields a HARD finding."""
    harmless = Tier2Classification(
        fingerprint="abc12345",
        category="decorative",
        label="a decorative divider",
        merchant_explanation="Our model thinks this is decorative.",
        repair_proposal="You can restore it if you want the divider back.",
        load_bearing=False,  # model says harmless…
        confident=True,
        model="test-model",
    )
    finding = classification_to_finding(harmless)
    assert finding.hard is True  # …but the entity stays protected
    assert finding.direction == "lost"
    assert finding.cause == "triage:abc12345"
    assert finding.consequence == harmless.merchant_explanation


# --- the veto invariant, extended to tier 2 ------------------------------------------------


def test_tier2_annotations_never_upgrade_a_hard_fail_to_pass():
    tier1 = judge_tier1(_ORIGINAL, _DROPPED)
    assert tier1.outcome == HARD_FAIL

    lost = lost_triage_targets(_ORIGINAL, _DROPPED)
    findings = []
    for t in lost:
        # Even a confident, "harmless" classification only ever adds a hard finding.
        c = Tier2Classification(
            fingerprint=t.fingerprint,
            category="decorative",
            label="a divider",
            merchant_explanation="probably harmless",
            repair_proposal="restore if wanted",
            load_bearing=False,
            confident=True,
            model="m",
        )
        findings.append(classification_to_finding(c))

    merged = apply_tier2(tier1, findings)
    assert merged.outcome == HARD_FAIL
    assert merged.tier_reached == 2
    # Every tier-1 finding survives; tier 2 only appended.
    assert set(tier1.findings) <= set(merged.findings)


def test_tier2_can_protect_a_page_tier1_passed():
    """Protection flows one way: an annotation can turn a pass into a fail (unknown → protected)."""
    clean = '<p class="prose">A perfectly clean prose rewrite with nothing load-bearing at all.</p>'
    tier1 = judge_tier1(clean, clean.replace("clean", "tidy"))
    assert tier1.outcome == PASS
    c = Tier2Classification(
        fingerprint="deadbeef",
        category="widget",
        label="a widget",
        merchant_explanation="protected",
        repair_proposal="restore",
        load_bearing=True,
        confident=True,
        model="m",
    )
    merged = apply_tier2(tier1, [classification_to_finding(c)])
    assert merged.outcome == HARD_FAIL
