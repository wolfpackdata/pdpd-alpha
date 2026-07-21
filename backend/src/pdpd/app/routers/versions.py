"""Version-store endpoints — history, temporal, bulk-run grouping, diff, tags (spec 01 §10).

The Version Manager's API surface (issue #55), store-scoped (``require_membership``). Everything
here is a **read** except tagging and the baseline hydration, and none of it can rewrite history:
``pdp_version`` is append-only at the database layer, tags are pointers in their own table, and
baseline capture is idempotent.

* ``GET  /stores/{store_id}/changed-products`` — the Version Manager's list: only pages pdpd
  has actually changed (spec 01 §10). The first screen of the surface, so it is paged and
  index-shaped by construction.
* ``GET  /stores/{store_id}/changed-products/{pdp_id}`` — one row of that list by id, so a
  hand-off pointing at a page can land on it even when it sorts off the first page (issue #72).
* ``GET  /stores/{store_id}/pdps/{pdp_id}/versions`` — per-PDP history, newest first.
* ``GET  /stores/{store_id}/pdps/{pdp_id}/versions/live-at?at=...`` — what was live at an instant.
* ``GET  /stores/{store_id}/pdps/{pdp_id}/versions/{version_id}`` — one version, body rehydrated.
* ``GET  /stores/{store_id}/pdps/{pdp_id}/versions/diff?from=...&to=...`` — a field-scoped diff.
* ``GET  /stores/{store_id}/bulk-runs/{bulk_run_id}/versions`` — what changed in a bulk run.
* ``PUT/DELETE /stores/{store_id}/pdps/{pdp_id}/tags/{name}`` — move or drop a tag pointer.
* ``POST /stores/{store_id}/pdps/{pdp_id}/baseline`` — capture the pristine original at first
  edit. This is the one route here that touches the platform, and it is a **read**; it exists
  because the original is irreplaceable once anything publishes.

Revert is not here — it appends a new version and belongs to the revert unit (spec 01 §11).
"""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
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
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.identity import Store, StoreUser
from pdpd.seams import Seams
from pdpd.stores import baseline as baseline_service
from pdpd.stores import versions as version_service

router = APIRouter(prefix="/stores", tags=["versions"])


def get_seams(request: Request) -> Seams:
    return request.app.state.seams


def _require_pdp(db: DbSession, store_id: uuid.UUID, pdp_id: uuid.UUID) -> Pdp:
    pdp = db.get(Pdp, pdp_id)
    if pdp is None or pdp.store_id != store_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="PDP not found")
    return pdp


# --- schemas ----------------------------------------------------------------------------------
class VersionOut(BaseModel):
    version_id: str
    pdp_id: str
    kind: str
    provenance: str
    content_hash: str
    live_from: str
    live_until: str | None
    is_live: bool
    bulk_run_id: str | None
    revert_of_version_id: str | None
    created_by: str | None
    created_at: str
    spilled: bool
    tags: list[str]


class VersionContentOut(VersionOut):
    fields: dict


class FieldDiffOut(BaseModel):
    field: str
    before: str
    after: str
    unified: str


class DiffOut(BaseModel):
    from_version_id: str
    to_version_id: str
    changed_fields: list[str]
    fields: list[FieldDiffOut]


class BulkRunOut(BaseModel):
    bulk_run_id: str
    version_count: int
    pdp_count: int
    pdp_ids: list[str]
    first_at: str | None
    last_at: str | None
    versions: list[VersionOut]


class TagOut(BaseModel):
    name: str
    version_id: str
    pdp_id: str
    created_at: str


class TagIn(BaseModel):
    version_id: uuid.UUID


class ChangedProductOut(BaseModel):
    pdp_id: str
    sku: str | None
    title: str | None
    url: str | None
    change_count: int
    first_changed_at: str
    last_changed_at: str
    live_version_id: str | None
    live_since: str | None


class ChangedProductsOut(BaseModel):
    """The list plus its total, so the table can page without guessing where the end is."""

    total: int
    limit: int
    offset: int
    products: list[ChangedProductOut]


class BaselineOut(BaseModel):
    version_id: str
    created: bool
    content_hash: str
    captured_at: str


def _changed_product_out(r: version_service.ChangedProduct) -> ChangedProductOut:
    return ChangedProductOut(
        pdp_id=str(r.pdp_id),
        sku=r.sku,
        title=r.title,
        url=r.url,
        change_count=r.change_count,
        first_changed_at=r.first_changed_at.isoformat(),
        last_changed_at=r.last_changed_at.isoformat(),
        live_version_id=str(r.live_version_id) if r.live_version_id else None,
        live_since=r.live_since.isoformat() if r.live_since else None,
    )


def _version_out(summary: version_service.VersionSummary) -> VersionOut:
    return VersionOut(
        version_id=str(summary.version_id),
        pdp_id=str(summary.pdp_id),
        kind=summary.kind,
        provenance=summary.provenance,
        content_hash=summary.content_hash,
        live_from=summary.live_from.isoformat(),
        live_until=summary.live_until.isoformat() if summary.live_until else None,
        is_live=summary.is_live,
        bulk_run_id=str(summary.bulk_run_id) if summary.bulk_run_id else None,
        revert_of_version_id=(
            str(summary.revert_of_version_id) if summary.revert_of_version_id else None
        ),
        created_by=str(summary.created_by) if summary.created_by else None,
        created_at=summary.created_at.isoformat(),
        spilled=summary.spilled,
        tags=list(summary.tags),
    )


# --- the Version Manager's list -----------------------------------------------------------------
@router.get("/{store_id}/changed-products", response_model=ChangedProductsOut)
def changed_products(
    store_id: uuid.UUID,
    q: str | None = Query(None, description="Search this list by SKU, title, or URL."),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> ChangedProductsOut:
    """Products **pdpd has changed** since account inception — the Version Manager's list.

    Deliberately not a catalog listing: the version store decides membership, so a page is here
    only because pdpd published something to it. An empty list is the honest "pdpd hasn't changed
    anything on this store yet" state, not an error.
    """
    rows = version_service.changed_products(db, store_id=store_id, q=q, limit=limit, offset=offset)
    total = version_service.count_changed_products(db, store_id=store_id, q=q)
    return ChangedProductsOut(
        total=total,
        limit=limit,
        offset=offset,
        products=[_changed_product_out(r) for r in rows],
    )


@router.get("/{store_id}/changed-products/{pdp_id}", response_model=ChangedProductOut)
def changed_product(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> ChangedProductOut:
    """One row of that list, fetched by id — the landing row for a hand-off (issue #72).

    The list above is paged and sorted most-recently-changed-first, so a page a merchant followed
    a link to is often not on the page they land on. This route lets the surface show *that* page
    without walking the list. Membership is the same fact: a page pdpd has published nothing to is
    a **404**, not a fabricated empty row.
    """
    row = version_service.changed_product(db, store_id=store_id, pdp_id=pdp_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="pdpd has not changed that page on this store.",
        )
    return _changed_product_out(row)


# --- history ----------------------------------------------------------------------------------
@router.get("/{store_id}/pdps/{pdp_id}/versions", response_model=list[VersionOut])
def history(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    include_drafts: bool = Query(True),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> list[VersionOut]:
    """This PDP's version history, newest first — the Version Manager's dropdown (spec 01 §10).

    Paged by construction: history is per-PDP and index-anchored, so this never scans the store.
    """
    _require_pdp(db, store_id, pdp_id)
    rows = version_service.pdp_history(
        db,
        store_id=store_id,
        pdp_id=pdp_id,
        include_drafts=include_drafts,
        limit=limit,
        offset=offset,
    )
    return [_version_out(r) for r in rows]


@router.get("/{store_id}/pdps/{pdp_id}/versions/live-at", response_model=VersionOut | None)
def live_at(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    at: dt.datetime | None = Query(None),
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> VersionOut | None:
    """*What was live on this page at ``at``* — the temporal chain (ADR 0002).

    ``null`` is a real answer, not a 404: before the baseline was captured, pdpd did not know the
    page and will not pretend otherwise. Omitting ``at`` asks about now.
    """
    _require_pdp(db, store_id, pdp_id)
    summary = (
        version_service.live_version(db, store_id=store_id, pdp_id=pdp_id)
        if at is None
        else version_service.version_live_at(db, store_id=store_id, pdp_id=pdp_id, at=at)
    )
    return _version_out(summary) if summary is not None else None


@router.get("/{store_id}/pdps/{pdp_id}/versions/diff", response_model=DiffOut)
def diff(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    from_version: uuid.UUID = Query(..., alias="from"),
    to_version: uuid.UUID = Query(..., alias="to"),
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
) -> DiffOut:
    """A field-scoped, text-level diff of two versions — spilled bodies rehydrated transparently."""
    _require_pdp(db, store_id, pdp_id)
    try:
        result = version_service.diff_versions(
            db,
            store_id=store_id,
            from_version_id=from_version,
            to_version_id=to_version,
            blobs=seams.blobs,
        )
    except version_service.VersionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return DiffOut(
        from_version_id=str(result.from_version_id),
        to_version_id=str(result.to_version_id),
        changed_fields=list(result.changed_fields),
        fields=[
            FieldDiffOut(field=f.field, before=f.before, after=f.after, unified=f.unified)
            for f in result.fields
        ],
    )


@router.get("/{store_id}/pdps/{pdp_id}/versions/{version_id}", response_model=VersionContentOut)
def version_content(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    version_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
) -> VersionContentOut:
    """One version with its content — a body over the spill threshold is rehydrated from blobs."""
    _require_pdp(db, store_id, pdp_id)
    try:
        version = version_service.get_version(db, store_id=store_id, version_id=version_id)
    except version_service.VersionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if version.pdp_id != pdp_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="version not found")

    summaries = version_service.pdp_history(db, store_id=store_id, pdp_id=pdp_id)
    summary = next(s for s in summaries if s.version_id == version.id)
    return VersionContentOut(
        **_version_out(summary).model_dump(),
        fields=version_service.rehydrate_fields(version, seams.blobs),
    )


# --- bulk-run grouping ------------------------------------------------------------------------
@router.get("/{store_id}/bulk-runs/{bulk_run_id}/versions", response_model=BulkRunOut)
def bulk_run(
    store_id: uuid.UUID,
    bulk_run_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> BulkRunOut:
    """*What changed in this bulk run* — the grouping that makes a run one revertable unit."""
    summary = version_service.bulk_run_summary(db, store_id=store_id, bulk_run_id=bulk_run_id)
    rows = version_service.bulk_run_versions(db, store_id=store_id, bulk_run_id=bulk_run_id)
    return BulkRunOut(
        bulk_run_id=str(summary.bulk_run_id),
        version_count=summary.version_count,
        pdp_count=summary.pdp_count,
        pdp_ids=[str(p) for p in summary.pdp_ids],
        first_at=summary.first_at.isoformat() if summary.first_at else None,
        last_at=summary.last_at.isoformat() if summary.last_at else None,
        versions=[_version_out(r) for r in rows],
    )


# --- tags -------------------------------------------------------------------------------------
@router.get("/{store_id}/pdps/{pdp_id}/tags", response_model=list[TagOut])
def tags(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> list[TagOut]:
    _require_pdp(db, store_id, pdp_id)
    return [
        TagOut(
            name=t.name,
            version_id=str(t.version_id),
            pdp_id=str(t.pdp_id),
            created_at=t.created_at.isoformat(),
        )
        for t in version_service.list_tags(db, store_id=store_id, pdp_id=pdp_id)
    ]


@router.put("/{store_id}/pdps/{pdp_id}/tags/{name}", response_model=TagOut)
def put_tag(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    name: str,
    payload: TagIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> TagOut:
    """Point ``name`` at a version — creating the tag, or **moving** it. History is untouched."""
    _require_pdp(db, store_id, pdp_id)
    try:
        tag = version_service.tag_version(
            db,
            store_id=store_id,
            version_id=payload.version_id,
            name=name,
            user_id=ctx.user.id,
        )
    except version_service.InvalidTagNameError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except version_service.VersionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if tag.pdp_id != pdp_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="that version belongs to another PDP"
        )
    return TagOut(
        name=tag.name,
        version_id=str(tag.version_id),
        pdp_id=str(tag.pdp_id),
        created_at=tag.created_at.isoformat(),
    )


@router.delete("/{store_id}/pdps/{pdp_id}/tags/{name}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tag(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    name: str,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> None:
    """Drop a tag. The version it named stays in history — deleting a label deletes no evidence."""
    _require_pdp(db, store_id, pdp_id)
    try:
        version_service.untag_version(db, store_id=store_id, pdp_id=pdp_id, name=name)
    except version_service.TagNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


# --- baseline capture at first edit -------------------------------------------------------------
@router.post("/{store_id}/pdps/{pdp_id}/baseline", response_model=BaselineOut)
def capture_baseline(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
) -> BaselineOut:
    """Capture this PDP's pristine original — **the first-edit hook** (issue #55, FR-7).

    Called before a page enters the editor. Idempotent and safe to call repeatedly: ``created``
    tells the caller whether *this* call took the capture, and a PDP can only ever have one
    baseline (a partial unique index enforces it, not just this code).
    """
    _require_pdp(db, store_id, pdp_id)
    store = db.get(Store, store_id)
    try:
        adapter = build_adapter(store.platform)
    except UnsupportedPlatformError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    outcome = baseline_service.ensure_baseline(
        db,
        store_id=store_id,
        pdp_id=pdp_id,
        adapter=adapter,
        blobs=seams.blobs,
        user_id=ctx.user.id,
    )
    return BaselineOut(
        version_id=str(outcome.version.id),
        created=outcome.created,
        content_hash=outcome.version.content_hash,
        captured_at=outcome.version.live_from.isoformat(),
    )
