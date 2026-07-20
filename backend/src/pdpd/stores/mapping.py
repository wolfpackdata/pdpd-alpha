"""Field mapping — the onboarding no-defaults surface (spec 01 §1/§8, spec 03 §2, ADR 0003).

pdpd reads and writes a store field **only** once the user has mapped it. The rule is absolute
(R7 Q15): **no row in ``field_mapping`` = pdpd neither reads nor writes that field.** There is
no default map — not for the title, not for the description, not for anything. This module is
the whole of that contract on the backend:

* :func:`list_mappings` / :func:`upsert_mapping` / :func:`delete_mapping` — the CRUD the
  onboarding wizard's mapping step drives (one row per ``(store, pdp_field)``).
* :func:`effective_mappings` — the **read resolver** every read/write path consults: it returns
  only the fields that carry a row, so an unmapped field is *invisible* by construction (the
  no-default-invisibility guarantee, tested directly).
* :func:`mapping_status` — the onboarding completion gate: **Title is required** (read-only by
  construction — a ``title_readonly`` mapping says where to *read* the title, never to write
  it), the writable set is offered but never forced.
* :func:`discover_candidates` — the *offered* platform fields for the picker. Discovery only
  offers; it never creates a mapping (ADR 0003). It reads a sample product through the adapter
  interface (``read_product``) and surfaces that product's **discovered metafields** — the
  interface-pure discovery surface. Richer catalog-dimension/native-field detection is unit 4's
  remit (issue #25); this offers what the adapter already exposes, so the picker is never empty
  of the store's own metafields.

Nothing here writes the title, creates a page, touches theme/CSS, or replaces media — the four
hard constraints are upstream preconditions; this module simply records *where* a mapped field
lives.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.interface import PlatformAdapter
from pdpd.adapters.normalized import PdpField
from pdpd.db.models.catalog import FieldMapping


@dataclass(frozen=True)
class FieldSlot:
    """One pdpd field the user can map, with its onboarding semantics.

    ``writable`` is the v1.0.0 writable set membership (spec 01 §8: description, bullets, SEO
    fields, tags, images — never the title). ``required`` marks the one mapping onboarding
    cannot finish without: the title (read-only by construction).
    """

    key: str
    label: str
    writable: bool
    required: bool
    help: str


#: The pdpd field slots the mapping surface presents, in display order. Title first (the
#: required, read-only slot), then the v1.0.0 writable set. This is the *shape* of the picker;
#: the candidate *targets* come from discovery. No slot ever carries a default (R7 Q15).
FIELD_SLOTS: tuple[FieldSlot, ...] = (
    FieldSlot(
        key=PdpField.TITLE_READONLY.value,
        label="Title",
        writable=False,
        required=True,
        help="Which store field holds your product title. pdpd reads it, never writes it — "
        "it may be a metafield. Required to finish setup.",
    ),
    FieldSlot(
        key=PdpField.DESCRIPTION.value,
        label="Description",
        writable=True,
        required=False,
        help="The main product description pdpd edits and publishes.",
    ),
    FieldSlot(
        key=PdpField.BULLETS.value,
        label="Bullets",
        writable=True,
        required=False,
        help="A bulleted feature/spec list, if your store keeps one as its own field.",
    ),
    FieldSlot(
        key=PdpField.SEO_DESCRIPTION.value,
        label="SEO description",
        writable=True,
        required=False,
        help="The meta description search engines show.",
    ),
    FieldSlot(
        key=PdpField.TAGS.value,
        label="Tags",
        writable=True,
        required=False,
        help="Product tags pdpd may add to.",
    ),
    FieldSlot(
        key=PdpField.MEDIA.value,
        label="Images / media",
        writable=True,
        required=False,
        help="Where pdpd appends images. Additive only — your primary image is never touched.",
    ),
)

_SLOTS_BY_KEY: dict[str, FieldSlot] = {slot.key: slot for slot in FIELD_SLOTS}
#: The valid ``pdp_field`` keys a mapping may target — exactly the enum's values.
VALID_FIELDS: frozenset[str] = frozenset(_SLOTS_BY_KEY)
#: The one field onboarding requires be mapped before the wizard can complete.
REQUIRED_FIELD = PdpField.TITLE_READONLY.value


class UnknownFieldError(ValueError):
    """A mapping was requested for a field that is not a valid pdpd field slot."""


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _require_valid(pdp_field: str) -> str:
    if pdp_field not in VALID_FIELDS:
        raise UnknownFieldError(
            f"unknown field {pdp_field!r}; must be one of {sorted(VALID_FIELDS)}"
        )
    return pdp_field


def slot_for(pdp_field: str) -> FieldSlot:
    """The :class:`FieldSlot` metadata for a field key (raises :class:`UnknownFieldError`)."""
    return _SLOTS_BY_KEY[_require_valid(pdp_field)]


def list_mappings(db: DbSession, store_id: uuid.UUID) -> list[FieldMapping]:
    """Every field-mapping row for a store, in the slot display order."""
    rows = db.scalars(select(FieldMapping).where(FieldMapping.store_id == store_id)).all()
    order = {slot.key: i for i, slot in enumerate(FIELD_SLOTS)}
    return sorted(rows, key=lambda r: order.get(r.pdp_field, len(order)))


def get_mapping(db: DbSession, store_id: uuid.UUID, pdp_field: str) -> FieldMapping | None:
    """The mapping row for one field on a store, or ``None`` if that field is unmapped."""
    return db.scalar(
        select(FieldMapping).where(
            FieldMapping.store_id == store_id, FieldMapping.pdp_field == pdp_field
        )
    )


def upsert_mapping(
    db: DbSession,
    store_id: uuid.UUID,
    pdp_field: str,
    platform_address: str,
    *,
    mapped_by: uuid.UUID | None,
) -> FieldMapping:
    """Create or update the mapping for ``pdp_field`` on ``store_id`` (one row per field).

    Idempotent per ``(store, field)``: re-mapping an already-mapped field updates its address
    in place rather than duplicating it (the unique constraint would reject a duplicate). The
    stored address is the platform's field/metafield handle the adapter later reads/writes.
    """
    _require_valid(pdp_field)
    address = platform_address.strip()
    if not address:
        raise ValueError("platform_address must not be empty")

    row = get_mapping(db, store_id, pdp_field)
    if row is None:
        row = FieldMapping(
            store_id=store_id,
            pdp_field=pdp_field,
            platform_address=address,
            mapped_by=mapped_by,
            mapped_at=_now(),
        )
        db.add(row)
    else:
        row.platform_address = address
        row.mapped_by = mapped_by
        row.mapped_at = _now()
    db.flush()
    return row


def delete_mapping(db: DbSession, store_id: uuid.UUID, pdp_field: str) -> bool:
    """Remove a field's mapping (so pdpd stops reading/writing it). Returns whether one existed."""
    _require_valid(pdp_field)
    row = get_mapping(db, store_id, pdp_field)
    if row is None:
        return False
    db.delete(row)
    db.flush()
    return True


def effective_mappings(db: DbSession, store_id: uuid.UUID) -> dict[str, str]:
    """The read resolver: ``pdp_field -> platform_address`` for **mapped fields only**.

    This is the single function read/write paths consult to learn where a field lives. An
    unmapped field is simply **absent** from the returned dict — never a default, never a
    guess. That absence *is* the no-default-invisibility guarantee: a caller iterating this
    dict can never see, read, or write a field the user did not map.
    """
    return {
        row.pdp_field: row.platform_address
        for row in db.scalars(select(FieldMapping).where(FieldMapping.store_id == store_id))
    }


def mapping_status(db: DbSession, store_id: uuid.UUID) -> dict:
    """The onboarding gate: is the required Title mapped, and can the wizard finish?

    Returns a plain dict (the router serializes it): ``title_mapped`` (the one required
    mapping), the map of mapped fields → addresses, and ``can_finish`` — which is exactly
    ``title_mapped`` (the writable set is offered, never forced).
    """
    mapped = effective_mappings(db, store_id)
    title_mapped = REQUIRED_FIELD in mapped
    return {
        "title_mapped": title_mapped,
        "can_finish": title_mapped,
        "mapped": mapped,
    }


@dataclass(frozen=True)
class DiscoveredCandidate:
    """One platform field/metafield the picker offers as a mapping target (never a default)."""

    address: str
    name: str | None
    type: str | None
    description: str | None
    source: str  # "metafield" (discovered) — the interface-pure discovery surface


def discover_candidates(adapter: PlatformAdapter) -> list[DiscoveredCandidate]:
    """The *offered* mapping targets — the store's discovered metafields (ADR 0003).

    Discovery **offers, never uses**: it creates no mapping and reads nothing into effect. It
    reads a single sample product through the adapter interface (``list_catalog`` → the first
    id → ``read_product``) and surfaces that product's discovered metafields. An empty catalog
    or a read failure yields an empty candidate list — the picker still lets the admin enter a
    native field address by hand; discovery only enriches it.

    Native-field and catalog-dimension auto-detection (template variants, taxonomy) is unit 4's
    remit (issue #25); this stays inside the adapter interface that exists today.
    """
    try:
        page = adapter.list_catalog(None)
    except Exception:  # noqa: BLE001 — discovery is best-effort; a thin store still onboards
        return []
    if not page.items:
        return []

    sample_id = page.items[0].platform_product_id
    try:
        product = adapter.read_product(sample_id)
    except Exception:  # noqa: BLE001 — a single unreadable product must not block onboarding
        return []

    seen: set[str] = set()
    candidates: list[DiscoveredCandidate] = []
    for mf in product.discovered_metafields:
        if mf.address in seen:
            continue
        seen.add(mf.address)
        candidates.append(
            DiscoveredCandidate(
                address=mf.address,
                name=mf.name,
                type=mf.type,
                description=mf.description,
                source="metafield",
            )
        )
    return candidates


__all__ = [
    "FieldSlot",
    "FIELD_SLOTS",
    "VALID_FIELDS",
    "REQUIRED_FIELD",
    "UnknownFieldError",
    "DiscoveredCandidate",
    "slot_for",
    "list_mappings",
    "get_mapping",
    "upsert_mapping",
    "delete_mapping",
    "effective_mappings",
    "mapping_status",
    "discover_candidates",
]
