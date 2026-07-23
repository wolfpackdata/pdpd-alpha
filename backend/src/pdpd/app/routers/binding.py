"""Source field-binding endpoints (spec 01 §16.3, ADR 0003 decision 2, issue #97).

The store-scoped surface for the step after ingest: mark a source the manufacturer, ask the AI what
to relate, confirm bindings one or two at a time, and inspect *what the binding path actually reads*
— which, for metafields, is **only the user-designated ones** (default none).

Every mutation takes a seat (``require_membership``) plus the CSRF token, matching the ingest route.
Refusals are machine-readable (D-023): a bad binding is a **422** carrying a ``reason`` code, never
a server-authored sentence.

* ``POST /stores/{id}/sources/{sid}/manufacturer`` — mark/unmark the manufacturer source.
* ``GET  /stores/{id}/sources/{sid}/binding/proposals`` — the AI's proposed pairings (stub gateway),
  capped at one or two; nothing is bound by fetching them.
* ``GET  /stores/{id}/sources/{sid}/binding/context`` — the metafields the binding path would read:
  discovered count vs. **admitted** (designated-only). Proves "zero metafields until designated".
* ``POST /stores/{id}/sources/{sid}/bindings`` — confirm one binding (guards: writable, mapped,
  never the title).
* ``GET  /stores/{id}/sources/{sid}/bindings`` — the confirmed bindings.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.registry import UnsupportedPlatformError, build_adapter
from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    get_db,
    require_csrf,
    require_membership,
)
from pdpd.db.models.identity import Store, StoreUser
from pdpd.seams import Seams
from pdpd.sources import binding as binding_service
from pdpd.sources import metafields as metafield_service
from pdpd.sources.binding import BindingError
from pdpd.stores import mapping as mapping_service

router = APIRouter(prefix="/stores", tags=["source-binding"])


# --- seam access -----------------------------------------------------------------------------
def get_seams(request: Request) -> Seams:
    return request.app.state.seams


def _adapter_for_store(db: DbSession, store_id: uuid.UUID):
    store = db.get(Store, store_id)
    if store is None:  # pragma: no cover - a membership guard guarantees the store exists
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="store not found")
    try:
        return build_adapter(store.platform)
    except UnsupportedPlatformError as exc:  # pragma: no cover - a stored store has a real platform
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


# --- schemas ---------------------------------------------------------------------------------
class ManufacturerIn(BaseModel):
    is_manufacturer: bool = True


class ManufacturerOut(BaseModel):
    source_id: str
    is_manufacturer: bool


class ProposalOut(BaseModel):
    source_key: str
    pdp_field: str
    rationale_code: str
    value_preview: str


class ProposalsOut(BaseModel):
    source_id: str
    proposals: list[ProposalOut]


class AdmittedOut(BaseModel):
    address: str
    pdp_field: str
    via_fallback: bool


class BindingContextOut(BaseModel):
    source_id: str
    discovered_count: int
    admitted: list[AdmittedOut]


class ConfirmIn(BaseModel):
    source_key: str
    pdp_field: str
    rationale_code: str | None = None


class BindingOut(BaseModel):
    id: str
    source_id: str
    source_key: str
    pdp_field: str
    rationale_code: str | None


class BindingsOut(BaseModel):
    source_id: str
    bindings: list[BindingOut]


def _binding_out(row) -> BindingOut:
    return BindingOut(
        id=str(row.id),
        source_id=str(row.source_id),
        source_key=row.source_key,
        pdp_field=row.pdp_field,
        rationale_code=row.rationale_code,
    )


def _binding_error(exc: BindingError) -> HTTPException:
    code = status.HTTP_422_UNPROCESSABLE_ENTITY
    if exc.reason is binding_service.BindingReason.SOURCE_NOT_FOUND:
        code = status.HTTP_404_NOT_FOUND
    return HTTPException(status_code=code, detail={"reason": exc.reason.value})


# --- manufacturer marking --------------------------------------------------------------------
@router.post("/{store_id}/sources/{source_id}/manufacturer", response_model=ManufacturerOut)
def mark_manufacturer(
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    payload: ManufacturerIn,
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> ManufacturerOut:
    """Mark (or unmark) which source is the manufacturer (spec 01 §16.1)."""
    try:
        row = binding_service.mark_manufacturer(
            db, store_id=store_id, source_id=source_id, is_manufacturer=payload.is_manufacturer
        )
    except BindingError as exc:
        raise _binding_error(exc) from exc
    return ManufacturerOut(source_id=str(row.id), is_manufacturer=row.is_manufacturer)


# --- proposals -------------------------------------------------------------------------------
@router.get("/{store_id}/sources/{source_id}/binding/proposals", response_model=ProposalsOut)
def get_proposals(
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    limit: int = 2,
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
) -> ProposalsOut:
    """The AI's proposed pairings (stub gateway) — capped; fetching binds nothing."""
    try:
        source = binding_service._source_or_raise(db, store_id, source_id)
    except BindingError as exc:
        raise _binding_error(exc) from exc
    payload = source.payload or {}
    mapped = frozenset(mapping_service.effective_mappings(db, store_id))
    already = frozenset(
        b.source_key
        for b in binding_service.list_bindings(db, store_id=store_id, source_id=source_id)
    )
    proposals = binding_service.propose_bindings(
        payload.get("fields") or {},
        payload.get("identifiers") or {},
        seams.model,
        mapped_fields=mapped,
        already_bound=already,
        limit=limit,
    )
    return ProposalsOut(
        source_id=str(source_id),
        proposals=[
            ProposalOut(
                source_key=p.source_key,
                pdp_field=p.pdp_field,
                rationale_code=p.rationale_code.value,
                value_preview=p.value_preview,
            )
            for p in proposals
        ],
    )


# --- binding context: what the path actually reads (metafields: designated-only) -------------
@router.get("/{store_id}/sources/{source_id}/binding/context", response_model=BindingContextOut)
def get_binding_context(
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    product_id: str | None = None,
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> BindingContextOut:
    """The metafields the binding path would read for a product — **only the designated ones**.

    Discovers the product's metafields through the adapter, then admits **only** those the user has
    designated (a field-mapping to that address). With no such mapping, ``admitted`` is empty no
    matter how many metafields the store has — the no-metafields-by-default guarantee, observable.
    """
    try:
        binding_service._source_or_raise(db, store_id, source_id)
    except BindingError as exc:
        raise _binding_error(exc) from exc

    adapter = _adapter_for_store(db, store_id)
    pid = product_id
    if pid is None:
        page = adapter.list_catalog(None)
        if not page.items:
            return BindingContextOut(source_id=str(source_id), discovered_count=0, admitted=[])
        pid = page.items[0].platform_product_id
    product = adapter.read_product(pid)
    mappings = mapping_service.list_mappings(db, store_id)
    admitted = metafield_service.admit_metafields(product.discovered_metafields, mappings)
    return BindingContextOut(
        source_id=str(source_id),
        discovered_count=len(product.discovered_metafields),
        admitted=[
            AdmittedOut(address=a.address, pdp_field=a.pdp_field, via_fallback=a.via_fallback)
            for a in admitted
        ],
    )


# --- confirm / list --------------------------------------------------------------------------
@router.post("/{store_id}/sources/{source_id}/bindings", response_model=BindingOut)
def confirm_binding(
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    payload: ConfirmIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> BindingOut:
    """Confirm one binding — the user's per-binding act. Guards writable/mapped/never-title."""
    try:
        row = binding_service.confirm_binding(
            db,
            store_id=store_id,
            source_id=source_id,
            source_key=payload.source_key,
            pdp_field=payload.pdp_field,
            user_id=ctx.user.id,
            rationale_code=payload.rationale_code,
        )
    except BindingError as exc:
        raise _binding_error(exc) from exc
    return _binding_out(row)


@router.get("/{store_id}/sources/{source_id}/bindings", response_model=BindingsOut)
def get_bindings(
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> BindingsOut:
    """The confirmed bindings for a source."""
    rows = binding_service.list_bindings(db, store_id=store_id, source_id=source_id)
    return BindingsOut(source_id=str(source_id), bindings=[_binding_out(r) for r in rows])


__all__ = ["router"]
