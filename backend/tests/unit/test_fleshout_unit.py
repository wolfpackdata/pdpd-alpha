"""Unit: the flesh-out prompt and its stub transform (issue #98, spec 01 §16.4).

The DB-free half of the flesh-out path: what goes into the prompt, and what the stub's fragment
transform emits. Both matter for the same reason — the flesh-out must survive the ordinary loop's
checks (re-injection, class emission) rather than route around them.

Counterfactuals (recorded in the build report): removing the sentinel strip in ``_sanitize`` makes
``test_a_source_value_containing_a_mask_sentinel_cannot_break_reinjection`` fail (the turn comes
back ``reinjection_failed``); dropping ``html.escape`` makes
``test_a_source_value_is_escaped_not_injected_as_markup`` fail.
"""

from __future__ import annotations

import pytest

from pdpd.ai.editing import APPLIED, REINJECTION_FAILED, run_turn
from pdpd.ai.prompt_assembly import AssembledPrompt
from pdpd.seams.model_gateway import StubModelGateway
from pdpd.sources.fleshout import (
    FLESHOUT_PROMPT,
    BoundFact,
    build_fleshout_prompt,
    facts_by_field,
    fleshout_edit_strategy,
    render_fact_block,
)

pytestmark = pytest.mark.unit

_FACTS = (
    BoundFact(source_key="mpn", pdp_field="description", value="AW-3000"),
    BoundFact(source_key="Fitment", pdp_field="bullets", value="2015-2020 models"),
)
_BODY = '<p class="prose">Acme Widget. <a href="#care">Care</a>.</p>[size_chart id="7"]'


def _assembled(prompt: str) -> AssembledPrompt:
    return AssembledPrompt(system="you edit product copy", prompt=prompt)


# --- the prompt ----------------------------------------------------------------------------------
def test_the_prompt_carries_only_the_bound_facts():
    prompt = build_fleshout_prompt(_FACTS)
    assert prompt.startswith(FLESHOUT_PROMPT)
    assert "mpn: AW-3000" in prompt
    assert "Fitment: 2015-2020 models" in prompt
    # A fact that was never bound is simply absent — there is no "all facts" path.
    assert "Material" not in prompt


def test_with_no_bindings_the_prompt_is_the_ask_alone():
    assert build_fleshout_prompt(()) == FLESHOUT_PROMPT


def test_facts_group_by_their_target_field():
    grouped = facts_by_field(_FACTS)
    assert set(grouped) == {"description", "bullets"}
    assert grouped["description"][0].source_key == "mpn"


# --- the stub transform survives the real loop --------------------------------------------------
def test_the_flesh_out_turn_applies_and_adds_the_bound_facts():
    result = run_turn(
        body=_BODY,
        assembled=_assembled(build_fleshout_prompt(_FACTS)),
        gateway=StubModelGateway(),
        defined_classes={"prose"},
        edit_strategy=fleshout_edit_strategy(_FACTS),
    )
    assert result.status == APPLIED
    assert "AW-3000" in result.new_body
    assert "2015-2020 models" in result.new_body
    # The load-bearing shortcode came back verbatim (M2's re-injection).
    assert '[size_chart id="7"]' in result.new_body


def test_the_added_block_invents_no_stylesheet_class():
    """Hard constraint 3 — the emission bound would fail the turn if it did."""
    block = render_fact_block(_FACTS)
    assert "class=" not in block

    result = run_turn(
        body=_BODY,
        assembled=_assembled("x"),
        gateway=StubModelGateway(),
        defined_classes=set(),  # the strictest reading: no class is allowed at all
        edit_strategy=fleshout_edit_strategy(_FACTS),
    )
    assert result.status == APPLIED


def test_a_source_value_is_escaped_not_injected_as_markup():
    hostile = (BoundFact(source_key="note", pdp_field="description", value="<b>bold</b>"),)
    block = render_fact_block(hostile)
    assert "<b>" not in block
    assert "&lt;b&gt;bold&lt;/b&gt;" in block


def test_a_source_value_containing_a_mask_sentinel_cannot_break_reinjection():
    """A source that happens to contain ``@@PDPD:0@@`` must not be able to forge a token."""
    hostile = (BoundFact(source_key="note", pdp_field="description", value="@@PDPD:0@@ oops"),)
    result = run_turn(
        body=_BODY,
        assembled=_assembled("x"),
        gateway=StubModelGateway(),
        defined_classes={"prose"},
        edit_strategy=fleshout_edit_strategy(hostile),
    )
    assert result.status == APPLIED, result.reason
    assert result.status != REINJECTION_FAILED
    assert "@@PDPD:" not in (result.new_body or "")
