"""The media service — additive-only pdpd media (spec 01 §5, hard constraint 4, issue #34).

The backend of the editor's assets surface. Everything here is **sandboxed by construction**:
the only collaborators are the ORM and the **blob seam** — *no adapter is imported*, so no media
path can reach a live store (the platform's own media-upload capability is unreachable from
here). An image's bytes land in the content-addressed blob store; a YouTube link is stored as
its own kind. Nothing is ever pushed to a platform in M2.

The rules this module enforces (hard constraint 4):

* **Video files are refused** — any file type *except* a video file is accepted; a video file
  is refused with the YouTube alternative stated (:class:`VideoFileRefused`).
* **Placement** — an upload is either *placed on this PDP* or *stored for later* (the two-door
  placement prompt, :data:`PLACEMENT_PROMPT`).
* **Additive only** — a placed item is **appended after all existing** pdpd media (the next
  free position), and the **primary slot is untouchable** (pdpd-added positions are always
  ``>= 1``, never ``0``).
* **Reorder is for non-primary carousel items only** — a reorder never targets or vacates the
  primary slot.
* **Provenance** — every pdpd upload carries ``added_by_pdpd = True``.
* **Draft-media lifetime follows its draft** — media bound to a draft version is removed with
  the draft (a database ``ON DELETE CASCADE``).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.media import MediaItem
from pdpd.db.models.versions import PdpVersion
from pdpd.seams.blobstore import BlobStore

__all__ = [
    "PLACEMENT_PROMPT",
    "IMAGE_KIND",
    "YOUTUBE_KIND",
    "PLACE_ON_PDP",
    "STORE_FOR_LATER",
    "MediaError",
    "VideoFileRefused",
    "InvalidPlacementError",
    "MediaNotFoundError",
    "PrimarySlotError",
    "add_image",
    "add_youtube_link",
    "list_pdp_media",
    "reorder",
    "delete_media",
    "is_video",
]

IMAGE_KIND = "image"
YOUTUBE_KIND = "youtube_link"

PLACE_ON_PDP = "this_pdp"
STORE_FOR_LATER = "store_for_later"

#: The two-door placement prompt the frontend renders after an upload (spec 01 §5). The API
#: takes the chosen target on the create call; this is the shape of the choice offered.
PLACEMENT_PROMPT = {
    "question": "Where should this go?",
    "options": [
        {"target": PLACE_ON_PDP, "label": "Place it on this PDP"},
        {"target": STORE_FOR_LATER, "label": "Store it for later"},
    ],
}

#: The YouTube alternative stated when a video file is refused (spec 01 §5 failure mode).
_VIDEO_REFUSAL = (
    "video files aren't accepted — paste a YouTube link instead and it rides the carousel "
    "and/or body as its own media kind"
)

# Video content is refused by MIME prefix or by a known video extension. Everything else — any
# file type — is accepted (spec 01 §5).
_VIDEO_EXTENSIONS = frozenset(
    {
        "mp4",
        "mov",
        "avi",
        "wmv",
        "flv",
        "mkv",
        "webm",
        "m4v",
        "mpeg",
        "mpg",
        "3gp",
        "ogv",
        "m2ts",
        "mts",
        "ts",
    }
)


class MediaError(Exception):
    """Base class for media-service errors."""


class VideoFileRefused(MediaError):
    """A video file was uploaded; refused with the YouTube alternative stated."""

    def __init__(self) -> None:
        super().__init__(_VIDEO_REFUSAL)


class InvalidPlacementError(MediaError):
    """The placement request is malformed (unknown target, or this-PDP without a pdp)."""


class MediaNotFoundError(MediaError):
    """The referenced media item does not exist in this store."""


class PrimarySlotError(MediaError):
    """A reorder tried to touch the primary slot — untouchable for pdpd-added media."""


@dataclass(frozen=True)
class PlacedMedia:
    """The result of a create/reorder — the row plus its assigned carousel position."""

    item: MediaItem


def is_video(*, content_type: str | None, filename: str | None) -> bool:
    """True iff the upload looks like a video (by MIME prefix or a known video extension)."""
    if content_type and content_type.strip().lower().startswith("video/"):
        return True
    if filename and "." in filename:
        ext = filename.rsplit(".", 1)[-1].strip().lower()
        if ext in _VIDEO_EXTENSIONS:
            return True
    return False


def _next_position(db: DbSession, pdp_id: uuid.UUID) -> int:
    """The append position for a new placed item: after all existing pdpd media on this PDP.

    Positions are ``>= 1`` (``0`` is the frozen primary slot pdpd never writes), so the first
    placed item lands at 1 and each subsequent one after the current maximum.
    """
    current_max = db.scalar(
        select(func.max(MediaItem.position)).where(
            MediaItem.pdp_id == pdp_id, MediaItem.position.isnot(None)
        )
    )
    return 1 if current_max is None else int(current_max) + 1


def _resolve_placement(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    target: str,
    pdp_id: uuid.UUID | None,
    draft_version_id: uuid.UUID | None,
) -> tuple[uuid.UUID | None, uuid.UUID | None, int | None]:
    """Validate the placement and return ``(pdp_id, draft_version_id, position)`` to persist.

    ``store_for_later`` → unplaced (no PDP, no position). ``this_pdp`` → appended after existing
    media (``position >= 1``); an optional owning draft binds the media's lifetime to that draft.
    """
    if target == STORE_FOR_LATER:
        return None, None, None
    if target != PLACE_ON_PDP:
        raise InvalidPlacementError(f"unknown placement target {target!r}")
    if pdp_id is None:
        raise InvalidPlacementError("placing on this PDP requires a pdp_id")

    if draft_version_id is not None:
        draft = db.get(PdpVersion, draft_version_id)
        if (
            draft is None
            or draft.store_id != store_id
            or draft.pdp_id != pdp_id
            or draft.kind != "draft"
        ):
            raise InvalidPlacementError(
                "draft_version_id must be a draft version of this PDP in this store"
            )
    return pdp_id, draft_version_id, _next_position(db, pdp_id)


def add_image(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    data: bytes,
    filename: str | None,
    content_type: str | None,
    target: str,
    blobs: BlobStore,
    pdp_id: uuid.UUID | None = None,
    draft_version_id: uuid.UUID | None = None,
) -> MediaItem:
    """Add an image: refuse a video file, store the bytes in the blob seam, place it.

    The bytes are content-addressed in the blob store (identical images dedupe); the row keeps
    only the pointer. Provenance is stamped ``added_by_pdpd = True``.
    """
    if is_video(content_type=content_type, filename=filename):
        raise VideoFileRefused()

    blob_ref = blobs.put(data)
    resolved_pdp, owning_draft, position = _resolve_placement(
        db,
        store_id=store_id,
        target=target,
        pdp_id=pdp_id,
        draft_version_id=draft_version_id,
    )
    item = MediaItem(
        store_id=store_id,
        pdp_id=resolved_pdp,
        draft_version_id=owning_draft,
        kind=IMAGE_KIND,
        blob_ref=blob_ref,
        youtube_url=None,
        filename=filename,
        content_type=content_type,
        added_by_pdpd=True,
        state="draft",
        position=position,
    )
    db.add(item)
    db.flush()
    return item


def add_youtube_link(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    youtube_url: str,
    target: str,
    pdp_id: uuid.UUID | None = None,
    draft_version_id: uuid.UUID | None = None,
) -> MediaItem:
    """Add a YouTube link as its own media kind (carousel and/or body), placed like any media."""
    url = (youtube_url or "").strip()
    if not url:
        raise InvalidPlacementError("a YouTube link requires a url")

    resolved_pdp, owning_draft, position = _resolve_placement(
        db,
        store_id=store_id,
        target=target,
        pdp_id=pdp_id,
        draft_version_id=draft_version_id,
    )
    item = MediaItem(
        store_id=store_id,
        pdp_id=resolved_pdp,
        draft_version_id=owning_draft,
        kind=YOUTUBE_KIND,
        blob_ref=None,
        youtube_url=url,
        filename=None,
        content_type=None,
        added_by_pdpd=True,
        state="draft",
        position=position,
    )
    db.add(item)
    db.flush()
    return item


def list_pdp_media(db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID) -> list[MediaItem]:
    """All pdpd media placed on a PDP, in carousel order (includes greyed-out items for M3)."""
    return list(
        db.scalars(
            select(MediaItem)
            .where(MediaItem.store_id == store_id, MediaItem.pdp_id == pdp_id)
            .order_by(MediaItem.position.asc().nulls_last(), MediaItem.created_at.asc())
        )
    )


def _get_owned(db: DbSession, *, store_id: uuid.UUID, media_id: uuid.UUID) -> MediaItem:
    item = db.get(MediaItem, media_id)
    if item is None or item.store_id != store_id:
        raise MediaNotFoundError(f"no media item {media_id} in this store")
    return item


def reorder(
    db: DbSession, *, store_id: uuid.UUID, media_id: uuid.UUID, new_position: int
) -> MediaItem:
    """Reorder a **non-primary** carousel item to ``new_position`` (spec 01 §5).

    Reordering is for non-primary carousel items only: the target position must be ``>= 1`` (the
    primary slot at ``0`` is untouchable) and only placed items (``position >= 1``) can move. The
    move renumbers the affected items so positions stay contiguous and the primary slot is never
    vacated or overwritten.
    """
    item = _get_owned(db, store_id=store_id, media_id=media_id)
    if item.position is None or item.pdp_id is None:
        raise PrimarySlotError("only a placed (non-primary) carousel item can be reordered")
    if new_position < 1:
        raise PrimarySlotError("the primary slot is untouchable — a reorder target must be >= 1")

    siblings = [
        m
        for m in list_pdp_media(db, store_id=store_id, pdp_id=item.pdp_id)
        if m.position is not None
    ]
    # Rebuild the ordered ring without the moved item, then insert it at the clamped target.
    others = [m for m in siblings if m.id != item.id]
    target_index = min(max(new_position, 1), len(others) + 1) - 1
    others.insert(target_index, item)
    for index, m in enumerate(others, start=1):
        m.position = index
    db.flush()
    return item


def delete_media(db: DbSession, *, store_id: uuid.UUID, media_id: uuid.UUID) -> None:
    """Remove a pdpd media item — always its own explicit act (spec 01 §11, §5)."""
    item = _get_owned(db, store_id=store_id, media_id=media_id)
    pdp_id = item.pdp_id
    was_placed = item.position is not None
    db.delete(item)
    db.flush()
    if was_placed and pdp_id is not None:
        # Keep placed positions contiguous after a removal.
        remaining = [
            m
            for m in list_pdp_media(db, store_id=store_id, pdp_id=pdp_id)
            if m.position is not None
        ]
        for index, m in enumerate(remaining, start=1):
            m.position = index
        db.flush()
