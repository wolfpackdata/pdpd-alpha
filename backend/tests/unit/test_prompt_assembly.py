"""Prompt-assembly precedence probes (spec 05 §3/§4, summary 04, issue #32).

Pure, Postgres-free unit coverage of the one ruling the helper encodes:

    hard constraints > admin context > user context > the turn's prompt

with the admin layer **appended last** carrying the wins-on-conflict instruction. These probes
assert placement, ordering, the instruction, clean omission of blank layers, and that the turn
prompt stays separate from the system block.
"""

from __future__ import annotations

import pytest

from pdpd.ai.prompt_assembly import (
    ADMIN_WINS_INSTRUCTION,
    HARD_CONSTRAINTS,
    assemble_prompt,
)

pytestmark = pytest.mark.unit

ADMIN = "Every PDP starts with the part-number table, then bullets, then media, then prose."
USER = "I prefer a friendly, concise tone."
TURN = "Rewrite this description to be punchier."


def test_full_stack_orders_hard_then_user_then_admin_last():
    result = assemble_prompt(turn_prompt=TURN, admin_context=ADMIN, user_context=USER)

    # Segment roles are in authority-encoded final order: hard, then user, then admin appended last.
    assert [s.role for s in result.segments] == [
        "hard_constraints",
        "user_context",
        "admin_context",
    ]

    sys = result.system
    hard_at = sys.index(HARD_CONSTRAINTS[:40])
    user_at = sys.index(USER)
    admin_at = sys.index(ADMIN)
    # Hard constraints first; admin appended *after* user (the ruled placement).
    assert hard_at < user_at < admin_at


def test_admin_block_carries_the_wins_on_conflict_instruction():
    result = assemble_prompt(turn_prompt=TURN, admin_context=ADMIN, user_context=USER)
    admin_seg = next(s for s in result.segments if s.role == "admin_context")
    # The instruction rides *with* the admin layer and precedes the admin text within its block.
    assert ADMIN_WINS_INSTRUCTION in admin_seg.text
    assert admin_seg.text.index(ADMIN_WINS_INSTRUCTION) < admin_seg.text.index(ADMIN)
    # And the instruction only appears in the system block, never leaking into the turn prompt.
    assert ADMIN_WINS_INSTRUCTION in result.system
    assert ADMIN_WINS_INSTRUCTION not in result.prompt


def test_turn_prompt_stays_separate_and_lowest():
    result = assemble_prompt(turn_prompt=TURN, admin_context=ADMIN, user_context=USER)
    # The turn's prompt is the user message, never folded into the guardrail/system block.
    assert result.prompt == TURN
    assert TURN not in result.system


def test_hard_constraints_always_present_even_with_no_context():
    result = assemble_prompt(turn_prompt=TURN, admin_context=None, user_context=None)
    assert [s.role for s in result.segments] == ["hard_constraints"]
    assert HARD_CONSTRAINTS in result.system
    assert result.admin_applied is False
    assert result.user_applied is False


def test_blank_layers_are_omitted_cleanly():
    # Whitespace-only counts as blank — no empty header block gets emitted.
    only_admin = assemble_prompt(turn_prompt=TURN, admin_context=ADMIN, user_context="   ")
    assert [s.role for s in only_admin.segments] == ["hard_constraints", "admin_context"]
    assert only_admin.user_applied is False

    only_user = assemble_prompt(turn_prompt=TURN, admin_context="", user_context=USER)
    assert [s.role for s in only_user.segments] == ["hard_constraints", "user_context"]
    assert only_user.admin_applied is False


def test_admin_outranks_user_by_placement_when_both_present():
    # The concrete precedence probe: admin text sits after user text so it "wins on conflict".
    result = assemble_prompt(turn_prompt=TURN, admin_context=ADMIN, user_context=USER)
    assert result.system.index(ADMIN) > result.system.index(USER)
