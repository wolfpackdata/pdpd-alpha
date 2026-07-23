"""Field binding — relate a source's facts to a PDP's writable fields, one or two at a time.

Spec 01 §16.3, ADR 0003 decision 2, issue #97. The step *after* a source is ingested and judged
usable: pdpd's AI (the **stub** ModelGateway until go-live) asks *what to relate* — a part number, a
fitment/inclusions field, missing spec metadata — and the user **confirms each binding**. There is
no bulk auto-bind: a proposal is inert until :func:`confirm_binding` writes it, and proposals arrive
in small batches (``limit`` defaults to two — "one or two at a time").

The confirm path is where the product's two hard rules become structural, not documentation:

* the target must be a **writable** field — never ``title_readonly`` (pdpd never writes the title);
* the target must be **user-mapped** — a field with no :class:`FieldMapping` is refused, so a
  binding can never write a field the user did not map.

Honesty / D-023: a proposal carries a **machine rationale code**, never a server-authored merchant
sentence. The stub gateway is consulted for provenance (the "ask"), but the deterministic heuristic
decides the pairing — pdpd never claims the stub *measured* a relationship it did not.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.normalized import WRITABLE_FIELDS, PdpField
from pdpd.db.models.binding import SourceFieldBinding
from pdpd.db.models.catalog import FieldMapping
from pdpd.db.models.sources import ExternalSource
from pdpd.seams.model_gateway import ModelGateway

#: The model tier the binding "ask" would call at go-live — provenance recorded on a proposal.
BINDING_MODEL_TIER = "source-field-binding"

BINDING_SYSTEM = (
    "You relate a manufacturer source's facts to a product page's fields. For each fact, name the "
    "single writable field it best enriches (description, bullets, seo_description, tags, media)."
)


class RationaleCode(StrEnum):
    """Why the binder proposed relating a source fact to a field — a machine code (D-023)."""

    IDENTIFIER_FILLS_GAP = "identifier_fills_gap"  # a part number / UPC belongs in the copy
    INCLUSIONS_TO_BULLETS = "inclusions_to_bullets"  # fit / what's-in-the-box → a bullet list
    SEO_METADATA = "seo_metadata"  # a meta-description field → the SEO description
    SPEC_METADATA = "spec_metadata"  # a spec attribute → the main description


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
class BindingProposal:
    """A *proposed* pairing the user has not yet confirmed (inert until :func:`confirm_binding`)."""

    source_key: str
    pdp_field: str
    rationale_code: RationaleCode
    value_preview: str  # the source's own value, echoed for the picker — not server-authored copy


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


def propose_bindings(
    fields: Mapping[str, str],
    identifiers: Mapping[str, str],
    gateway: ModelGateway,
    *,
    mapped_fields: frozenset[str],
    already_bound: frozenset[str] = frozenset(),
    limit: int = 2,
) -> tuple[BindingProposal, ...]:
    """Propose up to ``limit`` bindings for the user to confirm — "one or two at a time".

    Only facts whose natural target is a **mapped** writable field are proposed (an unmapped target
    is not actionable — the user maps it first). A fact already bound is skipped. The gateway is
    consulted once for provenance (the real model's "ask"); the pairing itself is the deterministic
    heuristic, so the stub's non-JSON reply changes nothing — pdpd never claims a measurement it did
    not make.

    ``fields`` / ``identifiers`` are the source's normalized extract (from the stored payload).
    """
    if limit < 1:
        return ()
    # The "ask" — one call, recorded as the tier that would resolve this at go-live. Deterministic
    # stub: its content does not drive the pairing (honesty rule); it exists so the seam is wired.
    gateway.complete(
        "\n".join(sorted([*identifiers.keys(), *fields.keys()])) or "(no facts)",
        system=BINDING_SYSTEM,
    )

    proposals: list[BindingProposal] = []
    # Identifiers first (the strongest, most-requested relation: the part number), then fields.
    ordered: list[tuple[str, str, bool]] = [(k, v, True) for k, v in identifiers.items()]
    ordered += [(k, v, False) for k, v in fields.items()]
    for key, value, is_identifier in ordered:
        if key in already_bound:
            continue
        target, rationale = _target_for(key, is_identifier=is_identifier)
        if target.value not in mapped_fields:
            continue  # not actionable — pdpd binds only to a user-mapped field
        proposals.append(
            BindingProposal(
                source_key=key,
                pdp_field=target.value,
                rationale_code=rationale,
                value_preview=str(value)[:200],
            )
        )
        if len(proposals) >= limit:
            break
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
    payload = source.payload or {}
    fields = payload.get("fields") or {}
    identifiers = payload.get("identifiers") or {}
    return source_key in fields or source_key in identifiers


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
    "BINDING_SYSTEM",
    "RationaleCode",
    "BindingReason",
    "BindingError",
    "BindingProposal",
    "propose_bindings",
    "mark_manufacturer",
    "confirm_binding",
    "list_bindings",
]
