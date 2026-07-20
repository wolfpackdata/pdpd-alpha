"""Field-mapping endpoints — the onboarding no-defaults surface (spec 01 §1/§8, spec 03 §2).

The mapping step of the connect wizard, as an API. Store-scoped: reads take a seat
(``require_membership``), mutations take the ``admin`` seat plus the CSRF token (mapping is a
store-configuration act, like team roles). The contract every endpoint upholds:

* **No default, ever.** No field is mapped until an admin maps it; the picker's candidates are
  *offered*, never applied. An unmapped field is invisible to read/write paths (spec 08 §8).
* **Title is required, read-only by construction.** ``title_readonly`` says where the title is
  *read*; it is never a write target. The wizard cannot finish until it is mapped.
* **The writable set is the v1.0.0 set** (description, bullets, SEO description, tags, media —
  never the title); it is offered, never forced.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.registry import UnsupportedPlatformError, build_adapter
from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    get_db,
    require_admin,
    require_csrf,
    require_membership,
)
from pdpd.db.models.catalog import FieldMapping
from pdpd.db.models.identity import Store, StoreUser
from pdpd.stores import mapping as mapping_service

router = APIRouter(prefix="/stores", tags=["field-mappings"])


# --- schemas ---------------------------------------------------------------------------------
class FieldSlotOut(BaseModel):
    key: str
    label: str
    writable: bool
    required: bool
    help: str


class MappingOut(BaseModel):
    pdp_field: str
    platform_address: str
    mapped_at: str | None


class MappingCollection(BaseModel):
    store_id: str
    slots: list[FieldSlotOut]
    mappings: list[MappingOut]
    # The onboarding gate, inlined so the wizard needs one call.
    title_mapped: bool
    can_finish: bool


class CandidateOut(BaseModel):
    address: str
    name: str | None
    type: str | None
    description: str | None
    source: str


class DiscoveryOut(BaseModel):
    store_id: str
    slots: list[FieldSlotOut]
    candidates: list[CandidateOut]


class MappingWrite(BaseModel):
    platform_address: str


# --- serializers -----------------------------------------------------------------------------
def _slot_out(slot: mapping_service.FieldSlot) -> FieldSlotOut:
    return FieldSlotOut(
        key=slot.key,
        label=slot.label,
        writable=slot.writable,
        required=slot.required,
        help=slot.help,
    )


def _slots_out() -> list[FieldSlotOut]:
    return [_slot_out(slot) for slot in mapping_service.FIELD_SLOTS]


def _mapping_out(row: FieldMapping) -> MappingOut:
    return MappingOut(
        pdp_field=row.pdp_field,
        platform_address=row.platform_address,
        mapped_at=row.mapped_at.isoformat() if row.mapped_at else None,
    )


def _collection(db: DbSession, store_id: uuid.UUID) -> MappingCollection:
    status_view = mapping_service.mapping_status(db, store_id)
    return MappingCollection(
        store_id=str(store_id),
        slots=_slots_out(),
        mappings=[_mapping_out(r) for r in mapping_service.list_mappings(db, store_id)],
        title_mapped=status_view["title_mapped"],
        can_finish=status_view["can_finish"],
    )


def _adapter_for_store(db: DbSession, store_id: uuid.UUID):
    store = db.get(Store, store_id)
    if store is None:  # pragma: no cover - a membership guard guarantees the store exists
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="store not found")
    try:
        return build_adapter(store.platform)
    except UnsupportedPlatformError as exc:  # pragma: no cover - a stored store has a real platform
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def _validate_field(pdp_field: str) -> str:
    if pdp_field not in mapping_service.VALID_FIELDS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"unknown field {pdp_field!r}; must be one of "
            f"{sorted(mapping_service.VALID_FIELDS)}",
        )
    return pdp_field


# --- endpoints -------------------------------------------------------------------------------
@router.get("/{store_id}/field-mappings", response_model=MappingCollection)
def get_mappings(
    store_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> MappingCollection:
    """The current mappings, the field-slot catalog, and the onboarding completion gate."""
    return _collection(db, store_id)


@router.get("/{store_id}/field-mappings/discovery", response_model=DiscoveryOut)
def discover(
    store_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> DiscoveryOut:
    """The *offered* mapping targets (discovered metafields) plus the field-slot catalog.

    Discovery only offers — it creates no mapping and reads nothing into use (ADR 0003).
    """
    adapter = _adapter_for_store(db, store_id)
    candidates = mapping_service.discover_candidates(adapter)
    return DiscoveryOut(
        store_id=str(store_id),
        slots=_slots_out(),
        candidates=[
            CandidateOut(
                address=c.address,
                name=c.name,
                type=c.type,
                description=c.description,
                source=c.source,
            )
            for c in candidates
        ],
    )


@router.put("/{store_id}/field-mappings/{pdp_field}", response_model=MappingCollection)
def put_mapping(
    store_id: uuid.UUID,
    pdp_field: str,
    payload: MappingWrite,
    ctx: AuthContext = Depends(current_session),
    _admin: StoreUser = Depends(require_admin),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> MappingCollection:
    """Map ``pdp_field`` to a platform address (create or update). Admin-only, CSRF-protected."""
    _validate_field(pdp_field)
    address = payload.platform_address.strip()
    if not address:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="platform_address must not be empty",
        )
    mapping_service.upsert_mapping(db, store_id, pdp_field, address, mapped_by=ctx.user.id)
    return _collection(db, store_id)


@router.delete("/{store_id}/field-mappings/{pdp_field}", response_model=MappingCollection)
def remove_mapping(
    store_id: uuid.UUID,
    pdp_field: str,
    _admin: StoreUser = Depends(require_admin),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> MappingCollection:
    """Unmap ``pdp_field`` (pdpd stops reading/writing it). Admin-only, CSRF-protected."""
    _validate_field(pdp_field)
    mapping_service.delete_mapping(db, store_id, pdp_field)
    return _collection(db, store_id)
