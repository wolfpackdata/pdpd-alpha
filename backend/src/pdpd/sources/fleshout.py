"""Live flesh-out — the bound source as *context* for a normal editing turn (spec 01 §16.4, #98).

*"Flesh out my description with the manufacturer's details."* The point of this module is what it
**does not** do: it does not have a private write path. The bound source is context handed to the
ordinary loop, so the flesh-out inherits exactly the guarantees the loop already carries — and
exactly no more —

* **M2** — the body is fenced and masked before the model sees it, and the candidate is
  re-injection-verified and class-emission-checked (:mod:`pdpd.ai.editing`).
* **M3** — the preservation judge is not run on the turn, exactly as it is not run on any other
  editing turn: the only ``judge_tier1`` call sites in ``src/pdpd`` outside the judge package are
  the publish path, the free-publish path, and the watch's own draft (measured by grep). A
  flesh-out is judged where every edit is judged — when a person publishes it.
* **M4** — the outcome is a **WIP**, and a WIP becomes durable only through the explicit
  save-as-draft fork (:func:`pdpd.stores.editing.save_as_draft`). No version is published.

Flesh-out therefore **never publishes**, and it cannot: no adapter is imported on this path, and the
only persistence it reaches is the WIP row. A person publishes, as always.

**Only confirmed bindings are context.** :func:`bound_facts` reads
:class:`~pdpd.db.models.binding.SourceFieldBinding` rows — the pairings the user confirmed one or
two at a time in unit 2 — and resolves each against the source's own extract. A fact the user never
bound is not in the prompt, so "pdpd reads only what the user designated" holds at the point of use,
not just at the picker.

**The stub's transform.** The gateway is the deterministic stub until go-live, and it returns a
digest, not HTML. :func:`fleshout_edit_strategy` stands in for the *fragment transform* a real
editing model performs — appending each bound fact as its own bare paragraph. Values are the
**source's own text**, escaped and echoed, never server-authored copy (D-023); the block is
class-free, attribute-free and token-free so the emission bound and the re-injection check pass
exactly as they will with a real model.

**No marker attributes, deliberately.** Measured against the M3 judge: any ``data-*`` attribute
makes its element a ``hooked_wrapper`` **hard** finding once it disappears, so marking pdpd's own
added paragraphs would make a later edit that removes them ``judge_blocked``. Attribute-free
paragraphs judge ``pass`` in both directions. pdpd does not staple hooks into a merchant's copy.
"""

from __future__ import annotations

import html
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.ai import editing as turn_engine
from pdpd.ai.editing import TurnResult
from pdpd.db.models.binding import SourceFieldBinding
from pdpd.db.models.sources import ExternalSource
from pdpd.seams.blobstore import BlobStore
from pdpd.seams.model_gateway import ModelGateway, ModelResult
from pdpd.sources.binding import payload_facts
from pdpd.stores import editing as editing_service

__all__ = [
    "FLESHOUT_PROMPT",
    "BoundFact",
    "FleshOutApplied",
    "bound_facts",
    "build_fleshout_prompt",
    "facts_by_field",
    "fleshout_edit_strategy",
    "flesh_out",
    "flesh_out_body",
    "render_fact_block",
]

#: The canonical turn prompt behind the "flesh out with the manufacturer's details" action. It is
#: the *merchant's* ask, expressed once so the button and the watch path issue the same turn; a
#: caller may pass its own wording instead.
FLESHOUT_PROMPT = "Flesh out my description with the manufacturer's details."

#: A mask sentinel must never appear in generated content — it would break re-injection.
_SENTINEL_RE = re.compile(r"@@PDPD:\d+@@")


@dataclass(frozen=True)
class BoundFact:
    """One confirmed binding resolved against the source's extract: key, target field, value."""

    source_key: str
    pdp_field: str
    value: str


def bound_facts(
    db: DbSession, *, store_id: uuid.UUID, source_id: uuid.UUID
) -> tuple[BoundFact, ...]:
    """The confirmed bindings for a source, each carrying the source's own value.

    A binding whose ``source_key`` no longer exists in the source's extract (the source changed
    shape under it) contributes **no** fact — pdpd does not invent a value for a fact the source
    stopped carrying.
    """
    source = db.scalar(
        select(ExternalSource).where(
            ExternalSource.id == source_id, ExternalSource.store_id == store_id
        )
    )
    if source is None:
        return ()
    values = {fact.key: fact.value for fact in payload_facts(source.payload)}
    rows = db.scalars(
        select(SourceFieldBinding)
        .where(
            SourceFieldBinding.store_id == store_id,
            SourceFieldBinding.source_id == source_id,
        )
        .order_by(SourceFieldBinding.created_at, SourceFieldBinding.source_key)
    )
    facts: list[BoundFact] = []
    for row in rows:
        value = values.get(row.source_key)
        if value is None or not str(value).strip():
            continue
        facts.append(
            BoundFact(source_key=row.source_key, pdp_field=row.pdp_field, value=str(value))
        )
    return tuple(facts)


def build_fleshout_prompt(facts: Sequence[BoundFact], *, ask: str = FLESHOUT_PROMPT) -> str:
    """The turn prompt: the merchant's ask plus the bound facts, one per line.

    Only bound facts appear. With no bindings the prompt is the ask alone — pdpd asks the model to
    add manufacturer details it was never given rather than pretending it has them, and the turn's
    result says plainly that nothing was added (``facts_used == 0`` on the caller's side).
    """
    lines = [f"- {fact.source_key}: {fact.value}" for fact in facts]
    if not lines:
        return ask
    return f"{ask}\n\nManufacturer facts the merchant bound to this page:\n" + "\n".join(lines)


def _sanitize(text: str) -> str:
    """Escape a source value for markup and strip any mask sentinel it happens to contain."""
    return html.escape(_SENTINEL_RE.sub("", str(text)))


def render_fact_block(facts: Sequence[BoundFact]) -> str:
    """The bound facts as class-free, attribute-free paragraphs — the stub's fragment transform."""
    return "".join(
        f"<p>{_sanitize(fact.source_key)}: {_sanitize(fact.value)}</p>" for fact in facts
    )


def fleshout_edit_strategy(facts: Sequence[BoundFact]):
    """An :data:`~pdpd.ai.editing.EditStrategy` that appends the bound facts to the fragment.

    Deterministic, idempotent in content (the same facts render the same markup), and free of both
    classes and mask sentinels — so it exercises the real verify/emission path rather than dodging
    it. A real editing model replaces this transform and nothing else.
    """
    block = render_fact_block(facts)

    def strategy(masked: str, _result: ModelResult) -> str:
        return f"{masked}{block}"

    return strategy


def flesh_out_body(
    body: str,
    facts: Sequence[BoundFact],
    gateway: ModelGateway,
    *,
    assembled,
    defined_classes: set[str],
) -> TurnResult:
    """Run one flesh-out turn over ``body`` — the pure half, no DB (used by the watch path)."""
    return turn_engine.run_turn(
        body=body,
        assembled=assembled,
        gateway=gateway,
        defined_classes=defined_classes,
        edit_strategy=fleshout_edit_strategy(facts),
    )


@dataclass(frozen=True)
class FleshOutApplied:
    """The turn's outcome plus how many bound facts were actually available as context."""

    applied: editing_service.TurnApplied
    facts_used: int
    facts: tuple[BoundFact, ...]


def flesh_out(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    user_id: uuid.UUID,
    source_id: uuid.UUID,
    gateway: ModelGateway,
    blobs: BlobStore,
    ask: str = FLESHOUT_PROMPT,
) -> FleshOutApplied:
    """Flesh out a PDP's WIP from a bound source — one ordinary turn, never a publish.

    Requires a loaded editing session (:func:`pdpd.stores.editing.load_pdp`), like any turn; the
    WIP is overwritten on success and left **exactly** as it was on any failure.
    """
    facts = bound_facts(db, store_id=store_id, source_id=source_id)
    applied = editing_service.apply_turn(
        db,
        store_id=store_id,
        pdp_id=pdp_id,
        user_id=user_id,
        prompt=build_fleshout_prompt(facts, ask=ask),
        gateway=gateway,
        blobs=blobs,
        edit_strategy=fleshout_edit_strategy(facts),
    )
    return FleshOutApplied(applied=applied, facts_used=len(facts), facts=facts)


def facts_by_field(facts: Sequence[BoundFact]) -> Mapping[str, tuple[BoundFact, ...]]:
    """Group bound facts by their target pdpd field (the picker's and the digest's ordering)."""
    grouped: dict[str, list[BoundFact]] = {}
    for fact in facts:
        grouped.setdefault(fact.pdp_field, []).append(fact)
    return {field: tuple(items) for field, items in grouped.items()}
