"""Omnibox endpoints — URL resolve and identifier search (spec 01 §3, spec 06, FR-10, issue #32).

The topbar omnibox as an API. Store-scoped (``require_membership``) and **read-only over the
identifier index** — no route here reaches a store (the sandbox guarantee). The plagiarism gate
lives in the service: a URL from a store the caller hasn't proven access to is ``refused``, not
loaded.

* ``GET /stores/{store_id}/omnibox/resolve?url=…`` — a pasted public URL resolves to
  ``loaded`` (straight-to-load), ``not_in_this_store`` (with a switch hint when it belongs to
  another store the caller can access), or ``refused`` (the plagiarism gate).
* ``GET /stores/{store_id}/omnibox/search?q=…`` — ranked identifier matches (variant/parent/
  product id, SKU, UPC, title, URL).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from pdpd.auth.dependencies import AuthContext, current_session, get_db, require_membership
from pdpd.catalog import omnibox as omnibox_service
from pdpd.db.models.identity import StoreUser

router = APIRouter(prefix="/stores", tags=["omnibox"])


# --- schemas ---------------------------------------------------------------------------------
class PdpMatchOut(BaseModel):
    pdp_id: str
    platform_product_id: str
    platform_variant_id: str | None
    sku: str | None
    upc: str | None
    parent_id: str | None
    title: str | None
    url: str | None


class ResolveOut(BaseModel):
    outcome: str  # loaded | not_in_this_store | refused
    pdp: PdpMatchOut | None
    switch_to_store_id: str | None
    message: str | None


class SearchHitOut(BaseModel):
    pdp: PdpMatchOut
    matched_field: str
    score: int


class SearchOut(BaseModel):
    store_id: str
    query: str
    matches: list[SearchHitOut]


# --- serializers -----------------------------------------------------------------------------
def _match_out(m: omnibox_service.PdpMatch) -> PdpMatchOut:
    return PdpMatchOut(
        pdp_id=str(m.pdp_id),
        platform_product_id=m.platform_product_id,
        platform_variant_id=m.platform_variant_id,
        sku=m.sku,
        upc=m.upc,
        parent_id=m.parent_id,
        title=m.title,
        url=m.url,
    )


# --- endpoints -------------------------------------------------------------------------------
@router.get("/{store_id}/omnibox/resolve", response_model=ResolveOut)
def resolve(
    store_id: uuid.UUID,
    url: str = Query(..., description="The pasted public URL to resolve."),
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> ResolveOut:
    """Resolve a pasted URL — straight-to-load, not-in-this-store, or the plagiarism refusal."""
    result = omnibox_service.resolve_url(db, store_id, ctx.user.id, url)
    return ResolveOut(
        outcome=result.outcome.value,
        pdp=_match_out(result.pdp) if result.pdp is not None else None,
        switch_to_store_id=(
            str(result.switch_to_store_id) if result.switch_to_store_id is not None else None
        ),
        message=result.message,
    )


@router.get("/{store_id}/omnibox/search", response_model=SearchOut)
def search(
    store_id: uuid.UUID,
    q: str = Query("", description="The identifier or title text to search for."),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> SearchOut:
    """Ranked identifier matches over this store's index (empty query → no matches)."""
    hits = omnibox_service.search_identifiers(db, store_id, q)
    return SearchOut(
        store_id=str(store_id),
        query=q.strip(),
        matches=[
            SearchHitOut(pdp=_match_out(h.pdp), matched_field=h.matched_field, score=h.score)
            for h in hits
        ],
    )
