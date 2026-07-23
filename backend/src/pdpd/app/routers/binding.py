"""Source field-binding endpoints (spec 01 §16.3, ADR 0003 decision 2, issue #97).

The store-scoped surface for the step after ingest: mark a source the manufacturer, ask the AI what
to relate, confirm bindings one or two at a time, and inspect *what the binding path actually reads*
— which, for metafields, is **only the user-designated ones** (default none).

Every mutation takes a seat (``require_membership``) plus the CSRF token, matching the ingest route.
Refusals are machine-readable (D-023): a bad binding is a **422** carrying a ``reason`` code, never
a server-authored sentence.

* ``POST /stores/{id}/sources/{sid}/manufacturer`` — mark/unmark the manufacturer source.
* ``GET  /stores/{id}/sources/{sid}/binding/proposals`` — the AI's proposed pairings, **capped at
  one or two** (``limit`` is validated at this boundary: a larger value is refused, not clamped
  silently). Nothing is bound by fetching them. The metafield admission gate runs *here*, on the
  proposal path: a mapped field whose platform address is a metafield is proposable only if that
  address was designated **and** admitted.
* ``GET  /stores/{id}/sources/{sid}/binding/context`` — the same admission, reported: discovered
  count vs. **admitted** (designated-only). Proves "zero metafields until designated".
* ``POST /stores/{id}/sources/{sid}/bindings`` — confirm one binding (guards: writable, mapped,
  never the title).
* ``GET  /stores/{id}/sources/{sid}/bindings`` — the confirmed bindings.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.normalized import DiscoveredMetafield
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
from pdpd.seams.model_gateway import ModelResult
from pdpd.sources import binding as binding_service
from pdpd.sources import metafields as metafield_service
from pdpd.sources.ask_cache import DbBindingAskCache
from pdpd.sources.binding import MAX_PROPOSAL_BATCH, BindingError
from pdpd.stores import mapping as mapping_service
from pdpd.stores.usage import record_usage_event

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


def _discovered_for(adapter, product_id: str | None) -> tuple[DiscoveredMetafield, ...]:
    """The metafields the platform *offers* for one product (the first catalog item by default).

    Discovery only offers — nothing here is read into use; :func:`admit_metafields` decides that.
    An empty catalog offers nothing, which admits nothing.
    """
    pid = product_id
    if pid is None:
        page = adapter.list_catalog(None)
        if not page.items:
            return ()
        pid = page.items[0].platform_product_id
    return adapter.read_product(pid).discovered_metafields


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
    #: Which tier decided this pairing — ``heuristic`` or the binding model tier (provenance).
    decided_by: str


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
    #: The pdpd fields binding may target given that admission — the gate's observable consumer.
    bindable_fields: list[str]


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


def _bindable_fields(db: DbSession, store_id: uuid.UUID, product_id: str | None = None):
    """The pdpd fields binding may target, and the admission that produced them.

    The metafield gate, on the path that matters. Natively-addressed mappings need no admission; a
    mapping pointing at a **metafield** address enters the bindable set only if
    :func:`~pdpd.sources.metafields.admit_metafields` admitted it — i.e. the user designated it and
    it is actually readable. Discovery is only consulted when the store has at least one
    metafield-addressed mapping, so a store with none makes no platform read at all — and reads
    zero metafields, which is the default posture.
    """
    adapter = _adapter_for_store(db, store_id)
    native = adapter.capabilities().native_addresses
    mappings = list(mapping_service.list_mappings(db, store_id))
    has_metafield_mapping = any(
        metafield_service.is_metafield_address(m.platform_address, native_addresses=native)
        for m in mappings
    )
    discovered: tuple[DiscoveredMetafield, ...] = ()
    if has_metafield_mapping:
        discovered = _discovered_for(adapter, product_id)
    admitted = metafield_service.admit_metafields(discovered, mappings, native_addresses=native)
    fields = metafield_service.bindable_target_fields(mappings, admitted, native_addresses=native)
    return fields, admitted, discovered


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
    limit: int = Query(MAX_PROPOSAL_BATCH, ge=1, le=MAX_PROPOSAL_BATCH),
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
) -> ProposalsOut:
    """The AI's proposed pairings — **capped** at one or two; fetching binds nothing.

    ``limit`` is validated at the boundary: anything above :data:`MAX_PROPOSAL_BATCH` is a 422, so
    "one or two at a time" is a cap a client cannot talk past, not a default it can raise.

    Any model-tier call this makes (only for facts the heuristic did not recognize, at most one per
    request, cached per store on the question) is recorded on the usage stream as a ``usage_event``
    (spec 10). That is a **record, not a gate** — D-022's spend caps read the credit ledger's
    ``meter_debit`` rows, which this path does not write, so no cap brakes a binding ask today.
    """
    try:
        source = binding_service.source_or_raise(db, store_id, source_id)
    except BindingError as exc:
        raise _binding_error(exc) from exc
    payload = source.payload or {}
    bindable, _admitted, _discovered = _bindable_fields(db, store_id)
    already = frozenset(
        b.source_key
        for b in binding_service.list_bindings(db, store_id=store_id, source_id=source_id)
    )

    def _meter(result: ModelResult) -> None:
        record_usage_event(
            db,
            store_id=store_id,
            kind="model_call",
            operation=binding_service.BINDING_OPERATION,
            user_id=ctx.user.id,
            model=result.model,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            attributes={
                "model_tier": binding_service.BINDING_MODEL_TIER,
                "cache": "miss",
                "source_id": str(source_id),
            },
        )

    proposals = binding_service.propose_bindings(
        payload.get("fields") or {},
        payload.get("identifiers") or {},
        seams.model,
        mapped_fields=bindable,
        rows=payload.get("rows") or (),
        already_bound=already,
        limit=limit,
        source_hash=source.content_hash,
        cache=DbBindingAskCache(db, store_id),
        on_model_call=_meter,
    )
    return ProposalsOut(
        source_id=str(source_id),
        proposals=[
            ProposalOut(
                source_key=p.source_key,
                pdp_field=p.pdp_field,
                rationale_code=p.rationale_code.value,
                value_preview=p.value_preview,
                decided_by=p.decided_by,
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

    Reports exactly what the proposal path computes (:func:`_bindable_fields`): the discovered
    offer, the admitted subset, and the bindable target fields that admission produced. With no
    designation, ``admitted`` is empty no matter how many metafields the store has, and no
    metafield-addressed field is bindable — the no-metafields-by-default guarantee, observable on
    the consumer, not only on a report.
    """
    try:
        binding_service.source_or_raise(db, store_id, source_id)
    except BindingError as exc:
        raise _binding_error(exc) from exc

    # The context view always discovers (that is what it reports), even when nothing is designated.
    adapter = _adapter_for_store(db, store_id)
    native = adapter.capabilities().native_addresses
    discovered = _discovered_for(adapter, product_id)
    mappings = list(mapping_service.list_mappings(db, store_id))
    admitted = metafield_service.admit_metafields(discovered, mappings, native_addresses=native)
    bindable = metafield_service.bindable_target_fields(mappings, admitted, native_addresses=native)
    return BindingContextOut(
        source_id=str(source_id),
        discovered_count=len(discovered),
        admitted=[
            AdmittedOut(address=a.address, pdp_field=a.pdp_field, via_fallback=a.via_fallback)
            for a in admitted
        ],
        bindable_fields=sorted(bindable),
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
    """The confirmed bindings for a source (404 for a source this store does not have)."""
    try:
        binding_service.source_or_raise(db, store_id, source_id)
    except BindingError as exc:
        raise _binding_error(exc) from exc
    rows = binding_service.list_bindings(db, store_id=store_id, source_id=source_id)
    return BindingsOut(source_id=str(source_id), bindings=[_binding_out(r) for r in rows])


__all__ = ["router"]
