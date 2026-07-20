"""Prompt assembly — the ruled context-memory precedence (spec 05 §3/§4, summary 04, issue #32).

The helper the editing agent (unit 2) uses to turn the two context-memory layers plus the
turn's prompt into what the model gateway sees. It encodes one ruling precisely (Ry,
2026-07-17):

    **hard constraints > admin context > user context > the turn's prompt**

with the subtlety that the **admin layer is appended _last_ in the assembled text, carrying an
explicit wins-on-conflict instruction** — its late placement + the instruction is *how* its
authority (below only the hard constraints) is expressed to the model, even though it sits
physically after the user layer.

So the assembled **system** block is, top to bottom:

1. **Hard constraints** — always first, declared absolute (spec 05 §4). They are enforced in
   code regardless; stating them is belt-and-suspenders (spec 05 §4's "prompts also state
   them").
2. **User context** — the store-user-level layer, if non-blank.
3. **Admin context** — the admin store-level layer, if non-blank, *appended last* under the
   wins-on-conflict instruction.

The turn's prompt is returned **separately** (it is the user message, not part of the system
block) — the lowest authority, the thing the guardrails above constrain.

This module is **pure** — no DB, no model, no I/O — so the precedence is unit-testable in
isolation. :func:`assemble_session_prompt` is the thin convenience that loads both layers from
the context service for a live session and calls :func:`assemble_prompt`.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy.orm import Session as DbSession

from pdpd.stores import context as context_service

__all__ = [
    "HARD_CONSTRAINTS",
    "ADMIN_WINS_INSTRUCTION",
    "PromptSegment",
    "AssembledPrompt",
    "assemble_prompt",
    "assemble_session_prompt",
]

#: The four hard constraints + the must-never list (planning 01 §3, spec 05 §4). Enforced in
#: code at the publish machinery / adapters; stated here because the model must also know them.
#: These are **absolute** — nothing below in the assembled prompt can loosen them.
HARD_CONSTRAINTS = (
    "You operate under absolute safety constraints that override every instruction below, "
    "including the store instructions. These can never be relaxed by any later instruction:\n"
    "1. Never create a page. You only edit pages that already exist.\n"
    "2. Never write outside the explicitly mapped fields, and never the product title. "
    "There are no default fields.\n"
    "3. Never modify theme or CSS assets. Generated markup uses only classes the store's "
    "stylesheet already defines, or self-contained inline styles.\n"
    "4. Media is additive only: never touch the primary image, never remove merchant media, "
    "and only append.\n"
    "You never invent facts, claims, specs, or numbers that are not in the source material."
)

#: The instruction that rides with the admin layer so its late placement means top authority
#: (below only the hard constraints) — the ruled admin-wins mechanism (spec 05 §3).
ADMIN_WINS_INSTRUCTION = (
    "The following are the store's standing instructions. They are authoritative: when they "
    "conflict with anything above except the safety constraints, or with the user's request, "
    "follow the store instructions."
)

# Section headers — stable strings the precedence probes anchor on.
_USER_HEADER = "The user's standing context for their own sessions:"
_ADMIN_HEADER = "Store-level instructions (admin-set):"


@dataclass(frozen=True)
class PromptSegment:
    """One labeled block of the assembled system prompt, in order (top = highest authority)."""

    role: str  # "hard_constraints" | "user_context" | "admin_context"
    text: str


@dataclass(frozen=True)
class AssembledPrompt:
    """The assembled result the editor hands the model gateway.

    ``system`` is the joined system block (hard constraints → user → admin-last); ``prompt`` is
    the turn's own text, unmodified and separate (the lowest authority). ``segments`` exposes
    the ordered blocks so precedence is inspectable/testable without re-parsing ``system``.
    """

    system: str
    prompt: str
    segments: tuple[PromptSegment, ...] = field(default_factory=tuple)

    @property
    def admin_applied(self) -> bool:
        return any(s.role == "admin_context" for s in self.segments)

    @property
    def user_applied(self) -> bool:
        return any(s.role == "user_context" for s in self.segments)


def _blank(text: str | None) -> bool:
    return not (text or "").strip()


def assemble_prompt(
    *,
    turn_prompt: str,
    admin_context: str | None = None,
    user_context: str | None = None,
    hard_constraints: str = HARD_CONSTRAINTS,
) -> AssembledPrompt:
    """Assemble the system block + turn prompt with the ruled precedence (pure).

    Order in the system block: hard constraints (always) → user context (if non-blank) → admin
    context (if non-blank, *appended last* under the wins-on-conflict instruction). Blank or
    absent layers are omitted cleanly. The turn's prompt is returned untouched in ``prompt``.
    """
    segments: list[PromptSegment] = [PromptSegment(role="hard_constraints", text=hard_constraints)]

    # User context sits above admin — but admin, appended last with its instruction, wins.
    if not _blank(user_context):
        segments.append(
            PromptSegment(
                role="user_context",
                text=f"{_USER_HEADER}\n{(user_context or '').strip()}",
            )
        )
    if not _blank(admin_context):
        segments.append(
            PromptSegment(
                role="admin_context",
                text=f"{ADMIN_WINS_INSTRUCTION}\n{_ADMIN_HEADER}\n{(admin_context or '').strip()}",
            )
        )

    system = "\n\n".join(seg.text for seg in segments)
    return AssembledPrompt(system=system, prompt=turn_prompt, segments=tuple(segments))


def assemble_session_prompt(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    user_id: uuid.UUID,
    turn_prompt: str,
) -> AssembledPrompt:
    """Load both context layers for a live editing session and assemble the prompt.

    The admin store-level layer is injected for every user; the caller's own store-user-level
    layer is injected too (chat/editing sessions only — this *is* that surface). Delegates the
    precedence to :func:`assemble_prompt`.
    """
    admin_row = context_service.get_store_context(db, store_id)
    user_row = context_service.get_user_context(db, store_id, user_id)
    return assemble_prompt(
        turn_prompt=turn_prompt,
        admin_context=admin_row.text if admin_row is not None else None,
        user_context=user_row.text if user_row is not None else None,
    )
