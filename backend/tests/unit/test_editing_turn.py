"""Unit: the NL turn pipeline (spec 01 §4, spec 05 §3, issue #33).

Pure, Postgres-free — the turn engine operates on strings. Covers the happy path over the
deterministic stub gateway and every safe-failure exit (model error, lost token, emission
violation), each of which must leave the caller free to keep the WIP unchanged.
"""

from __future__ import annotations

import pytest

from pdpd.ai.editing import (
    APPLIED,
    EMISSION_VIOLATION,
    MODEL_FAILED,
    REINJECTION_FAILED,
    compose_model_prompt,
    default_stub_edit_strategy,
    run_turn,
)
from pdpd.ai.fence_mask import TOKEN_RE, verify_reinjection
from pdpd.ai.prompt_assembly import assemble_prompt
from pdpd.seams.model_gateway import ModelResult, StubModelGateway

pytestmark = pytest.mark.unit

HAZARD = (
    '<script src="https://cdn.example.com/w.js"></script>'
    '<p class="prose">Nordic wool throw. <a href="#care">Care</a>.</p>'
    '[reviews id="9"]<div id="care"></div>'
)


def _assembled(prompt="make it punchier"):
    return assemble_prompt(turn_prompt=prompt, admin_context="Part-number table first.")


def test_happy_path_applies_over_the_stub_gateway():
    result = run_turn(
        body=HAZARD,
        assembled=_assembled(),
        gateway=StubModelGateway(),
        defined_classes={"prose"},
    )
    assert result.status == APPLIED
    assert result.applied
    # The new body re-injects the load-bearing entities untouched.
    assert '<script src="https://cdn.example.com/w.js"></script>' in result.new_body
    assert '[reviews id="9"]' in result.new_body
    assert not TOKEN_RE.search(result.new_body)


def test_turn_is_deterministic():
    kwargs = dict(
        body=HAZARD, assembled=_assembled(), gateway=StubModelGateway(), defined_classes={"prose"}
    )
    assert run_turn(**kwargs).new_body == run_turn(**kwargs).new_body


def test_model_failure_reports_failure_without_a_body():
    class BoomGateway:
        def complete(self, prompt, *, system=None):
            raise TimeoutError("upstream timed out")

    result = run_turn(
        body=HAZARD, assembled=_assembled(), gateway=BoomGateway(), defined_classes={"prose"}
    )
    assert result.status == MODEL_FAILED
    assert result.new_body is None
    assert not result.applied


def test_a_dropped_token_fails_the_turn():
    """A strategy that deletes a mask token models the exact failure the whole scheme prevents."""

    def drop_a_token(masked: str, result: ModelResult) -> str:
        return TOKEN_RE.sub("", masked, count=1)

    result = run_turn(
        body=HAZARD,
        assembled=_assembled(),
        gateway=StubModelGateway(),
        defined_classes={"prose"},
        edit_strategy=drop_a_token,
    )
    assert result.status == REINJECTION_FAILED
    assert result.new_body is None


def test_emitting_an_undefined_class_fails_the_turn():
    def emit_bad_class(masked: str, result: ModelResult) -> str:
        return f'{masked}<div class="invented-hero-banner">x</div>'

    result = run_turn(
        body=HAZARD,
        assembled=_assembled(),
        gateway=StubModelGateway(),
        defined_classes={"prose"},
        edit_strategy=emit_bad_class,
    )
    assert result.status == EMISSION_VIOLATION
    assert "invented-hero-banner" in (result.reason or "")


def test_a_class_already_on_the_page_is_not_an_emission_violation():
    """The stub keeps the source's own churnable prose class — that is not a new CSS rule."""
    body = '<p class="para-7">keep this class</p>'
    result = run_turn(
        body=body, assembled=_assembled(), gateway=StubModelGateway(), defined_classes=set()
    )
    assert result.status == APPLIED


def test_compose_model_prompt_fences_the_fragment_and_lists_classes():
    text = compose_model_prompt(
        _assembled(), masked_fragment="@@PDPD:0@@ hi", defined_classes={"prose", "cta"}
    )
    assert "make it punchier" in text
    assert "<<<FRAGMENT" in text and "@@PDPD:0@@ hi" in text
    assert "cta, prose" in text  # sorted


def test_stub_strategy_preserves_tokens_and_stays_verifiable():
    from pdpd.ai.fence_mask import fence_and_mask

    mask = fence_and_mask(HAZARD)
    edited = default_stub_edit_strategy(mask.masked, ModelResult("out", 1, 1, "stub"))
    assert verify_reinjection(edited, mask.tokens).ok
