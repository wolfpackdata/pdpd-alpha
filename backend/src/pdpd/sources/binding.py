"""Field binding — relate a source's facts to a PDP's writable fields, one or two at a time.

Spec 01 §16.3, ADR 0003 decision 2, issue #97. The step *after* a source is ingested and judged
usable: pdpd's AI (the **stub** ModelGateway until go-live) asks *what to relate* — a part number, a
fitment/inclusions field, missing spec metadata — and the user **confirms each binding**. There is
no bulk auto-bind: a proposal is inert until :func:`confirm_binding` writes it, and proposals arrive
in small batches (:data:`MAX_PROPOSAL_BATCH` — "one or two at a time", a **cap**, not a default;
the HTTP boundary refuses a larger ``limit`` outright and this function clamps as well).

**A source's facts are its identifiers, its named fields, *and the columns of its rows*.** A
multi-row manufacturer spreadsheet — ADR 0004's *preferred* source kind — carries everything it
knows in ``rows``: ``Material``, ``Fitment``, ``In The Box``. :func:`source_facts` is the single
definition of "what facts does this source carry", used both to propose and to validate a confirm,
so the two can never drift apart.

The confirm path is where the product's two hard rules become structural, not documentation:

* the target must be a **writable** field — never ``title_readonly`` (pdpd never writes the title);
* the target must be **user-mapped** — a field with no :class:`FieldMapping` is refused, so a
  binding can never write a field the user did not map.

**The model tier follows ADR 0003's cascade shape.** The heuristic decides every fact it recognizes
(an identifier, an inclusions/fitment marker, an SEO marker) for free. Only the *ambiguous middle* —
a fact no marker recognizes — escalates, and then as **one** call for the whole batch, cached on a
fingerprint of the source and the question, and metered by the caller through ``on_model_call``. A
reply is trusted only as strict JSON naming a writable, mapped field; the stub's non-JSON digest
therefore leaves the heuristic pairing standing. Whichever tier decided a pairing is recorded on the
proposal as :attr:`BindingProposal.decided_by` — that is the provenance, and it is real: it changes
when the model changes the answer.

Honesty / D-023: a proposal carries a **machine rationale code**, never a server-authored merchant
sentence, and pdpd never claims the stub *measured* a relationship it did not.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.normalized import WRITABLE_FIELDS, PdpField
from pdpd.db.models.binding import SourceFieldBinding
from pdpd.db.models.catalog import FieldMapping
from pdpd.db.models.sources import ExternalSource
from pdpd.seams.model_gateway import ModelGateway, ModelResult
from pdpd.sources.identifiers import canonical_id_for_label

#: The model tier the binding "ask" would call at go-live. Recorded on a proposal
#: (:attr:`BindingProposal.decided_by`) whenever that tier — not the heuristic — chose the pairing,
#: and carried on the ``usage_event`` the caller meters the call with.
BINDING_MODEL_TIER = "source-field-binding"

#: The provenance recorded on a proposal the free, deterministic heuristic decided.
HEURISTIC_TIER = "heuristic"

#: The ``usage_event.operation`` grouping key for a binding escalation — what the usage stream
#: records a model call on the proposal path as (spec 10). A ``usage_event`` is a *record*, not a
#: gate: D-022's spend caps read the credit ledger's ``meter_debit`` rows, which a binding ask does
#: not write, so nothing in the tree currently brakes on this.
BINDING_OPERATION = "source_binding_ask"

#: "One or two at a time" as a hard ceiling on a proposal batch, not a default a caller can raise.
MAX_PROPOSAL_BATCH = 2

BINDING_SYSTEM = (
    "You relate a manufacturer source's facts to a product page's fields. Reply with a single JSON "
    'object mapping each fact key to one field name, e.g. {"fitment": "bullets"}. The only allowed '
    "field names are the ones listed under allowed_fields in the prompt."
)


class RationaleCode(StrEnum):
    """Why the binder proposed relating a source fact to a field — a machine code (D-023)."""

    IDENTIFIER_FILLS_GAP = "identifier_fills_gap"  # a part number / UPC belongs in the copy
    INCLUSIONS_TO_BULLETS = "inclusions_to_bullets"  # fit / what's-in-the-box → a bullet list
    SEO_METADATA = "seo_metadata"  # a meta-description field → the SEO description
    SPEC_METADATA = "spec_metadata"  # a spec attribute → the main description
    MODEL_PAIRED = "model_paired"  # the model tier resolved an otherwise-ambiguous fact


class BindingReason(StrEnum):
    """The machine-readable reason a confirm was refused (D-023)."""

    UNKNOWN_FIELD = "unknown_field"
    TITLE_IS_READONLY = "title_is_readonly"  # never the title (hard constraint 2)
    FIELD_NOT_MAPPED = "field_not_mapped"  # pdpd writes only user-mapped fields
    UNKNOWN_SOURCE_KEY = "unknown_source_key"  # the fact is not in the source
    SOURCE_NOT_FOUND = "source_not_found"


class BindingError(Exception):
    """A binding could not be confirmed for a machine-stateable reason (carries a code)."""

    def __init__(self, reason: BindingReason, *, detail: str | None = None) -> None:
        super().__init__(detail or reason.value)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class SourceFact:
    """One fact a source carries: a key, the source's own value, and whether it is an identifier.

    A fact comes from the source's ``identifiers``, its named ``fields``, or a **column of its
    rows** — a multi-row spreadsheet has no ``fields`` at all, so the columns are the only facts it
    has. ``value`` is the source's own text (echoed, never authored).
    """

    key: str
    value: str
    is_identifier: bool = False


@dataclass(frozen=True)
class BindingProposal:
    """A *proposed* pairing the user has not yet confirmed (inert until :func:`confirm_binding`)."""

    source_key: str
    pdp_field: str
    rationale_code: RationaleCode
    value_preview: str  # the source's own value, echoed for the picker — not server-authored copy
    #: Which tier decided this pairing — :data:`HEURISTIC_TIER` or :data:`BINDING_MODEL_TIER`.
    decided_by: str = HEURISTIC_TIER


class AskCache(Protocol):
    """The store the binding "ask" is cached in — one model call per unseen question.

    Mirrors the tier-2 triage cache's discipline (``pdpd.stores.triage_cache``): a repeated question
    about the same source costs nothing, so refreshing the proposals screen is not repeated spend.
    """

    def get(self, fingerprint: str) -> str | None:
        """The cached reply text for ``fingerprint``, or ``None`` on a miss."""
        ...

    def put(self, fingerprint: str, *, prompt: str, answer: str, model: str) -> None:
        """Record a fresh reply so the next identical question is a hit."""
        ...


# --- what facts does a source carry? ---------------------------------------------------------
def source_facts(
    fields: Mapping[str, str],
    identifiers: Mapping[str, str],
    rows: Sequence[Mapping[str, str]] = (),
) -> tuple[SourceFact, ...]:
    """Every fact a source carries, in proposal order: identifiers, then fields, then row columns.

    A **spreadsheet** — the preferred source kind — puts everything in ``rows`` and has no
    ``fields`` at all, so its columns are its facts: one per column, valued by the first non-empty
    cell in that column. A column that is empty in every row carries no fact and is skipped. So is a
    column that merely restates an identifier already detected at the source level (a single-row
    sheet's ``MPN`` column beside the detected ``mpn``), so a fact is never offered twice.
    Identifier-shaped columns sort ahead of the rest — the part number is the most-requested
    relation.
    """
    facts: list[SourceFact] = []
    seen: set[str] = set()

    for key, value in identifiers.items():
        facts.append(SourceFact(key=key, value=str(value), is_identifier=True))
        seen.add(key)
    for key, value in fields.items():
        if key in seen:
            continue
        facts.append(SourceFact(key=key, value=str(value)))
        seen.add(key)

    # Row columns, in header order, valued by the first non-empty cell.
    columns: list[str] = []
    first_value: dict[str, str] = {}
    for row in rows:
        for key, value in row.items():
            if key not in first_value:
                columns.append(key)
                first_value[key] = ""
            text = str(value).strip()
            if text and not first_value[key]:
                first_value[key] = text

    identifier_columns: list[str] = []
    other_columns: list[str] = []
    for key in columns:
        if key in seen or not first_value[key]:
            continue
        canonical = canonical_id_for_label(key)
        if canonical is not None:
            if canonical in identifiers:
                continue  # already offered as a source-level identifier
            identifier_columns.append(key)
        else:
            other_columns.append(key)
    for key in [*identifier_columns, *other_columns]:
        facts.append(
            SourceFact(
                key=key,
                value=first_value[key],
                is_identifier=canonical_id_for_label(key) is not None,
            )
        )
    return tuple(facts)


def payload_facts(payload: Mapping[str, object] | None) -> tuple[SourceFact, ...]:
    """:func:`source_facts` over a stored ``external_source.payload`` (the JSONB extract)."""
    data = payload or {}
    fields = data.get("fields") or {}
    identifiers = data.get("identifiers") or {}
    rows = data.get("rows") or ()
    return source_facts(fields, identifiers, rows)  # type: ignore[arg-type]


# --- the deterministic pairing heuristic -----------------------------------------------------
_IDENTIFIER_KEYS = frozenset({"mpn", "upc", "gtin", "sku", "ean", "part_number", "partno"})
_INCLUSIONS_MARKERS = (
    "fit",
    "fitment",
    "compat",
    "inclusion",
    "includes",
    "included",
    "in_the_box",
    "box_contents",
    "whats_in",
    "package_contents",
)
_SEO_MARKERS = ("seo", "meta_description", "meta_desc", "metadescription")


def _target_for(source_key: str, *, is_identifier: bool) -> tuple[PdpField, RationaleCode]:
    """Map one source fact to a writable target and a rationale — deterministic, order-free."""
    key = source_key.lower()
    if is_identifier or key in _IDENTIFIER_KEYS:
        return PdpField.DESCRIPTION, RationaleCode.IDENTIFIER_FILLS_GAP
    if any(marker in key for marker in _SEO_MARKERS):
        return PdpField.SEO_DESCRIPTION, RationaleCode.SEO_METADATA
    if any(marker in key for marker in _INCLUSIONS_MARKERS):
        return PdpField.BULLETS, RationaleCode.INCLUSIONS_TO_BULLETS
    return PdpField.DESCRIPTION, RationaleCode.SPEC_METADATA


#: The rationale the heuristic emits when **no** marker recognized the fact — the ambiguous middle,
#: and the only case that escalates to the model tier.
_AMBIGUOUS = RationaleCode.SPEC_METADATA


# --- the model tier: one cached, metered call for the ambiguous middle ------------------------
def build_binding_prompt(facts: Sequence[SourceFact], mapped_fields: frozenset[str]) -> str:
    """A compact, deterministic question for the model tier — fact **keys**, never a raw dump.

    The source's own values never reach the model here (the same discipline the usability judge
    keeps): the question is which *field* each unrecognized key belongs in, which needs the key and
    the allowed targets, nothing more.
    """
    return json.dumps(
        {
            "ambiguous_keys": sorted(f.key for f in facts),
            "allowed_fields": sorted(mapped_fields),
        },
        sort_keys=True,
    )


def ask_fingerprint(source_hash: str, prompt: str) -> str:
    """The cache key for one binding ask: the source's content address plus the exact question."""
    return hashlib.sha256(f"{source_hash}\x00{prompt}".encode()).hexdigest()


def _parse_pairings(reply: str, mapped_fields: frozenset[str]) -> dict[str, str]:
    """Interpret a model reply — trusted only as strict JSON naming a *writable, mapped* field.

    Anything else (the stub's digest, a malformed object, a field the user did not map, the
    read-only title) yields no pairing at all, so the heuristic stands. pdpd never lets a model
    widen what it may write.
    """
    try:
        parsed = json.loads((reply or "").strip())
    except (ValueError, TypeError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    writable = {f.value for f in WRITABLE_FIELDS}
    out: dict[str, str] = {}
    for key, value in parsed.items():
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        if value in writable and value in mapped_fields:
            out[key] = value
    return out


def _ask_the_model(
    ambiguous: Sequence[SourceFact],
    gateway: ModelGateway,
    *,
    mapped_fields: frozenset[str],
    source_hash: str,
    cache: AskCache | None,
    on_model_call: Callable[[ModelResult], None] | None,
) -> dict[str, str]:
    """One call for the whole ambiguous batch — cached on the question, metered by the caller."""
    prompt = build_binding_prompt(ambiguous, mapped_fields)
    fingerprint = ask_fingerprint(source_hash, prompt)
    if cache is not None:
        cached = cache.get(fingerprint)
        if cached is not None:
            return _parse_pairings(cached, mapped_fields)
    result = gateway.complete(prompt, system=BINDING_SYSTEM)
    if on_model_call is not None:
        on_model_call(result)
    if cache is not None:
        cache.put(fingerprint, prompt=prompt, answer=result.text, model=result.model)
    return _parse_pairings(result.text, mapped_fields)


def propose_bindings(
    fields: Mapping[str, str],
    identifiers: Mapping[str, str],
    gateway: ModelGateway,
    *,
    mapped_fields: frozenset[str],
    rows: Sequence[Mapping[str, str]] = (),
    already_bound: frozenset[str] = frozenset(),
    limit: int = MAX_PROPOSAL_BATCH,
    source_hash: str = "",
    cache: AskCache | None = None,
    on_model_call: Callable[[ModelResult], None] | None = None,
) -> tuple[BindingProposal, ...]:
    """Propose up to ``limit`` bindings for the user to confirm — "one or two at a time".

    ``fields`` / ``identifiers`` / ``rows`` are the source's normalized extract (from the stored
    payload); :func:`source_facts` turns them into the candidate facts, so a **multi-row
    spreadsheet's columns are proposable** like any other fact. Only facts whose target is a
    **mapped** writable field are proposed (an unmapped target is not actionable — the user maps it
    first); a fact already bound is skipped; the batch is clamped to :data:`MAX_PROPOSAL_BATCH`.

    The model tier is consulted **only if the selected batch contains a fact the heuristic did not
    recognize**, and then exactly once — so a source of purely recognized facts, or one with nothing
    to propose, costs **zero** model calls. Pass ``cache`` to make a repeat of the same question
    free, and ``on_model_call`` to meter a real call. A fact whose *heuristic* target is unmapped is
    never a candidate, so the model can only re-route facts that were already actionable — it can
    never widen what pdpd may write.
    """
    if limit < 1:
        return ()
    limit = min(limit, MAX_PROPOSAL_BATCH)

    candidates: list[tuple[SourceFact, PdpField, RationaleCode]] = []
    for fact in source_facts(fields, identifiers, rows):
        if fact.key in already_bound:
            continue
        target, rationale = _target_for(fact.key, is_identifier=fact.is_identifier)
        if target.value not in mapped_fields:
            continue  # not actionable — pdpd binds only to a user-mapped field
        candidates.append((fact, target, rationale))
        if len(candidates) >= limit:
            break

    ambiguous = [fact for fact, _, rationale in candidates if rationale is _AMBIGUOUS]
    pairings: dict[str, str] = {}
    if ambiguous:
        pairings = _ask_the_model(
            ambiguous,
            gateway,
            mapped_fields=mapped_fields,
            source_hash=source_hash,
            cache=cache,
            on_model_call=on_model_call,
        )

    proposals: list[BindingProposal] = []
    for fact, target, rationale in candidates:
        field_value = target.value
        decided_by = HEURISTIC_TIER
        if rationale is _AMBIGUOUS and fact.key in pairings:
            field_value = pairings[fact.key]
            rationale = RationaleCode.MODEL_PAIRED
            decided_by = BINDING_MODEL_TIER
        proposals.append(
            BindingProposal(
                source_key=fact.key,
                pdp_field=field_value,
                rationale_code=rationale,
                value_preview=str(fact.value)[:200],
                decided_by=decided_by,
            )
        )
    return tuple(proposals)


# --- persistence: mark manufacturer, confirm a binding, list ---------------------------------
def _source_or_raise(db: DbSession, store_id: uuid.UUID, source_id: uuid.UUID) -> ExternalSource:
    row = db.scalar(
        select(ExternalSource).where(
            ExternalSource.id == source_id, ExternalSource.store_id == store_id
        )
    )
    if row is None:
        raise BindingError(BindingReason.SOURCE_NOT_FOUND, detail=str(source_id))
    return row


def source_or_raise(db: DbSession, store_id: uuid.UUID, source_id: uuid.UUID) -> ExternalSource:
    """The store's source, or :class:`BindingError` — the routers' lookup (public alias)."""
    return _source_or_raise(db, store_id, source_id)


def mark_manufacturer(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    is_manufacturer: bool = True,
) -> ExternalSource:
    """Mark (or unmark) a source as the manufacturer — the user's designation (spec 01 §16.1)."""
    row = _source_or_raise(db, store_id, source_id)
    row.is_manufacturer = is_manufacturer
    db.flush()
    return row


def _source_has_key(source: ExternalSource, source_key: str) -> bool:
    """Whether the source carries this fact — the *same* definition proposals are built from."""
    return any(fact.key == source_key for fact in payload_facts(source.payload))


def confirm_binding(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    source_key: str,
    pdp_field: str,
    user_id: uuid.UUID,
    rationale_code: str | None = None,
) -> SourceFieldBinding:
    """Confirm one binding (the user's per-binding act). Guards the two hard rules before writing.

    Refuses — with a machine code, never a merchant sentence — a target that is not a valid field,
    is the read-only title, or is not user-mapped; and a ``source_key`` the source does not carry.
    Idempotent per ``(store, source, source_key)``: a re-confirm updates the target in place.
    """
    source = _source_or_raise(db, store_id, source_id)

    # Guard 1: a real, writable target — never the title (hard constraint 2).
    try:
        field = PdpField(pdp_field)
    except ValueError as exc:
        raise BindingError(BindingReason.UNKNOWN_FIELD, detail=pdp_field) from exc
    if field is PdpField.TITLE_READONLY:
        raise BindingError(BindingReason.TITLE_IS_READONLY, detail=pdp_field)
    if field not in WRITABLE_FIELDS:  # defense in depth beyond the title check
        raise BindingError(BindingReason.UNKNOWN_FIELD, detail=pdp_field)

    # Guard 2: the fact must exist in the source.
    if not _source_has_key(source, source_key):
        raise BindingError(BindingReason.UNKNOWN_SOURCE_KEY, detail=source_key)

    # Guard 3: pdpd binds only to a user-mapped field (no mapping → refuse).
    mapping = db.scalar(
        select(FieldMapping).where(
            FieldMapping.store_id == store_id, FieldMapping.pdp_field == pdp_field
        )
    )
    if mapping is None:
        raise BindingError(BindingReason.FIELD_NOT_MAPPED, detail=pdp_field)

    row = db.scalar(
        select(SourceFieldBinding).where(
            SourceFieldBinding.store_id == store_id,
            SourceFieldBinding.source_id == source_id,
            SourceFieldBinding.source_key == source_key,
        )
    )
    if row is None:
        row = SourceFieldBinding(
            store_id=store_id,
            source_id=source_id,
            source_key=source_key,
            pdp_field=pdp_field,
            rationale_code=rationale_code,
            confirmed_by=user_id,
        )
        db.add(row)
    else:
        row.pdp_field = pdp_field
        row.rationale_code = rationale_code
        row.confirmed_by = user_id
    db.flush()
    return row


def list_bindings(
    db: DbSession, *, store_id: uuid.UUID, source_id: uuid.UUID
) -> Sequence[SourceFieldBinding]:
    """The confirmed bindings for a source, in creation order."""
    return list(
        db.scalars(
            select(SourceFieldBinding)
            .where(
                SourceFieldBinding.store_id == store_id,
                SourceFieldBinding.source_id == source_id,
            )
            .order_by(SourceFieldBinding.created_at, SourceFieldBinding.source_key)
        )
    )


__all__ = [
    "BINDING_MODEL_TIER",
    "BINDING_OPERATION",
    "BINDING_SYSTEM",
    "HEURISTIC_TIER",
    "MAX_PROPOSAL_BATCH",
    "RationaleCode",
    "BindingReason",
    "BindingError",
    "AskCache",
    "BindingProposal",
    "SourceFact",
    "ask_fingerprint",
    "build_binding_prompt",
    "source_facts",
    "payload_facts",
    "propose_bindings",
    "mark_manufacturer",
    "source_or_raise",
    "confirm_binding",
    "list_bindings",
]
