"""Media endpoints — additive-only pdpd media in the editor (spec 01 §5, spec 06, issue #34).

The editor's assets surface as an API, store-scoped (``require_membership``) and **sandboxed at
every point** — no route here can reach a live store (no adapter is imported anywhere on the
media path; an image's bytes land in the **blob seam**, never on a platform, and the platform's
own media upload is unreachable). Mutating routes are CSRF-protected.

* ``GET  /stores/{store_id}/editor/media/placement`` — the two-door placement prompt shape.
* ``POST /stores/{store_id}/editor/media/image`` — add an image (base64 bytes → blob seam); a
  video file is refused **415** with the YouTube alternative stated.
* ``POST /stores/{store_id}/editor/media/youtube`` — add a YouTube link as its own kind.
* ``GET  /stores/{store_id}/editor/pdps/{pdp_id}/media`` — the PDP's media in carousel order.
* ``POST /stores/{store_id}/editor/media/{media_id}/reorder`` — reorder a non-primary item.
* ``DELETE /stores/{store_id}/editor/media/{media_id}`` — remove a media item (its own act).
"""

from __future__ import annotations

import base64
import binascii
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    get_db,
    require_csrf,
    require_membership,
)
from pdpd.db.models.identity import StoreUser
from pdpd.seams import Seams
from pdpd.stores import media as media_service

router = APIRouter(prefix="/stores", tags=["media"])


# --- seam access -----------------------------------------------------------------------------
def get_seams(request: Request) -> Seams:
    return request.app.state.seams


# --- schemas ---------------------------------------------------------------------------------
class ImageRequest(BaseModel):
    content_base64: str
    filename: str | None = None
    content_type: str | None = None
    target: str
    pdp_id: str | None = None
    draft_version_id: str | None = None


class YouTubeRequest(BaseModel):
    youtube_url: str
    target: str
    pdp_id: str | None = None
    draft_version_id: str | None = None


class ReorderRequest(BaseModel):
    new_position: int


class MediaOut(BaseModel):
    id: str
    pdp_id: str | None
    draft_version_id: str | None
    kind: str
    blob_ref: str | None
    youtube_url: str | None
    filename: str | None
    content_type: str | None
    added_by_pdpd: bool
    state: str
    position: int | None


class MediaListOut(BaseModel):
    items: list[MediaOut]


def _out(item: media_service.MediaItem) -> MediaOut:
    return MediaOut(
        id=str(item.id),
        pdp_id=str(item.pdp_id) if item.pdp_id is not None else None,
        draft_version_id=(
            str(item.draft_version_id) if item.draft_version_id is not None else None
        ),
        kind=item.kind,
        blob_ref=item.blob_ref,
        youtube_url=item.youtube_url,
        filename=item.filename,
        content_type=item.content_type,
        added_by_pdpd=item.added_by_pdpd,
        state=item.state,
        position=item.position,
    )


def _uuid_or_none(value: str | None) -> uuid.UUID | None:
    return uuid.UUID(value) if value else None


# --- endpoints -------------------------------------------------------------------------------
@router.get("/{store_id}/editor/media/placement")
def placement_prompt(
    store_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
) -> dict:
    """The two-door placement prompt (this PDP vs store for later) — spec 01 §5."""
    return media_service.PLACEMENT_PROMPT


@router.post("/{store_id}/editor/media/image", response_model=MediaOut)
def add_image(
    store_id: uuid.UUID,
    payload: ImageRequest,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
) -> MediaOut:
    """Add an image; a video file is refused 415 with the YouTube alternative (spec 01 §5)."""
    try:
        data = base64.b64decode(payload.content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="content_base64 is not valid base64",
        ) from exc

    try:
        item = media_service.add_image(
            db,
            store_id=store_id,
            data=data,
            filename=payload.filename,
            content_type=payload.content_type,
            target=payload.target,
            blobs=seams.blobs,
            pdp_id=_uuid_or_none(payload.pdp_id),
            draft_version_id=_uuid_or_none(payload.draft_version_id),
        )
    except media_service.VideoFileRefused as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(exc)
        ) from exc
    except media_service.InvalidPlacementError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return _out(item)


@router.post("/{store_id}/editor/media/youtube", response_model=MediaOut)
def add_youtube(
    store_id: uuid.UUID,
    payload: YouTubeRequest,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> MediaOut:
    """Add a YouTube link as its own media kind (carousel and/or body) — spec 01 §5."""
    try:
        item = media_service.add_youtube_link(
            db,
            store_id=store_id,
            youtube_url=payload.youtube_url,
            target=payload.target,
            pdp_id=_uuid_or_none(payload.pdp_id),
            draft_version_id=_uuid_or_none(payload.draft_version_id),
        )
    except media_service.InvalidPlacementError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return _out(item)


@router.get("/{store_id}/editor/pdps/{pdp_id}/media", response_model=MediaListOut)
def list_media(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> MediaListOut:
    """The PDP's pdpd media in carousel order (includes greyed-out items for M3 reconciliation)."""
    items = media_service.list_pdp_media(db, store_id=store_id, pdp_id=pdp_id)
    return MediaListOut(items=[_out(i) for i in items])


@router.post("/{store_id}/editor/media/{media_id}/reorder", response_model=MediaOut)
def reorder_media(
    store_id: uuid.UUID,
    media_id: uuid.UUID,
    payload: ReorderRequest,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> MediaOut:
    """Reorder a non-primary carousel item; the primary slot is untouchable (spec 01 §5)."""
    try:
        item = media_service.reorder(
            db, store_id=store_id, media_id=media_id, new_position=payload.new_position
        )
    except media_service.MediaNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except media_service.PrimarySlotError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _out(item)


@router.delete("/{store_id}/editor/media/{media_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_media(
    store_id: uuid.UUID,
    media_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> None:
    """Remove a pdpd media item — always its own explicit act (spec 01 §5, §11). 204 on success."""
    try:
        media_service.delete_media(db, store_id=store_id, media_id=media_id)
    except media_service.MediaNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
