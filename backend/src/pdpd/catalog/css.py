"""CSS ingestion with the direct-upload fallback (spec 01 §2.3, spec 04 §1 ``read_theme_css``).

The editor renders a faithful preview in the merchant's own CSS, so pdpd must have a stylesheet
for a store before any preview is possible. This module is the one place a store's CSS enters
pdpd:

* :func:`ingest_theme_css` reads the theme stylesheets through the authenticated connection and
  stores the bundle. **Never written back** — there is no write counterpart anywhere (hard
  constraint 3).
* When the theme read is unavailable, the store falls back to :func:`ingest_uploaded_css` — the
  merchant uploads the stylesheet directly (spec 01 §2 failure mode). Same storage, ``source``
  = ``upload``.
* :func:`require_preview_css` is the editor's gate: **it will not render a preview without a
  stylesheet.** Until a css_template row exists (by read or by upload), preview is blocked.

The bytes live in the blob seam addressed by their content hash (ADR 0009); the row is metadata
plus a whitespace-insensitive ``variant_signature`` that is the CSS-consistency comparison key
(spec 01 §12.6) and the upsert key — a re-read of an unchanged theme never duplicates a row.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.interface import PlatformAdapter
from pdpd.db.models.catalog import CssTemplate
from pdpd.seams.blobstore import BlobStore

#: How a stylesheet bundle's bytes are assembled for hashing/storage (cascade order preserved).
_BUNDLE_SEPARATOR = "\n\n"

# Ingestion statuses.
INGESTED = "ingested"
UPLOAD_REQUIRED = "upload_required"


class PreviewBlockedError(Exception):
    """The editor cannot render a preview because the store has no stylesheet (spec 01 §2)."""


@dataclass(frozen=True)
class CssIngestionResult:
    """The outcome of a CSS-ingestion attempt.

    ``status`` is :data:`INGESTED` when a bundle was stored (``source``/``content_hash``/
    ``variant_signature`` populated) or :data:`UPLOAD_REQUIRED` when the theme read was
    unavailable and the caller must prompt for an upload.
    """

    status: str
    source: str | None = None
    content_hash: str | None = None
    variant_signature: str | None = None


def variant_signature(stylesheets: Sequence[str]) -> str:
    """A whitespace-insensitive signature of a stylesheet bundle.

    Collapsing runs of whitespace before hashing means two byte-different-but-equivalent reads
    of the same theme (a reformatted download, a trailing newline) share a signature and so
    resolve to one css_template row — while a genuine rule change shifts it. This is the key
    bulk compares a target PDP's CSS against the loaded one on (spec 01 §12.6).
    """
    normalized = "\n".join(" ".join(sheet.split()) for sheet in stylesheets)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:32]


def _store_bundle(
    db: DbSession,
    store_id,
    blobs: BlobStore,
    stylesheets: Sequence[str],
    *,
    source: str,
) -> CssIngestionResult:
    """Store the bundle in the blob seam and upsert its css_template row."""
    payload = _BUNDLE_SEPARATOR.join(stylesheets).encode("utf-8")
    content_hash = blobs.put(payload)  # content-addressed → the blob address is the digest
    signature = variant_signature(stylesheets)

    stmt = pg_insert(CssTemplate).values(
        store_id=store_id,
        source=source,
        content_hash=content_hash,
        variant_signature=signature,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["store_id", "variant_signature"],
        set_={
            "source": stmt.excluded.source,
            "content_hash": stmt.excluded.content_hash,
            "fetched_at": func.now(),
        },
    )
    db.execute(stmt)
    db.flush()
    return CssIngestionResult(
        status=INGESTED,
        source=source,
        content_hash=content_hash,
        variant_signature=signature,
    )


def ingest_theme_css(
    db: DbSession, store_id, adapter: PlatformAdapter, blobs: BlobStore
) -> CssIngestionResult:
    """Read the store's theme CSS through the connection and store the bundle (``source=api``).

    When the platform will not serve the CSS (``ThemeCss.available`` is False, or an empty
    bundle), returns :data:`UPLOAD_REQUIRED` and writes **nothing** — the caller prompts for the
    upload fallback and the editor stays preview-blocked until one arrives.
    """
    theme = adapter.read_theme_css()
    if not theme.available or not theme.stylesheets:
        return CssIngestionResult(status=UPLOAD_REQUIRED)
    return _store_bundle(db, store_id, blobs, theme.stylesheets, source="api")


def ingest_uploaded_css(
    db: DbSession, store_id, blobs: BlobStore, stylesheets: Sequence[str]
) -> CssIngestionResult:
    """The direct-upload fallback: store a merchant-supplied stylesheet bundle (``source=upload``).

    Taken when :func:`ingest_theme_css` reported :data:`UPLOAD_REQUIRED`. Raises ``ValueError``
    on an empty upload — an empty bundle would leave the editor unable to render, exactly the
    state the upload is meant to resolve.
    """
    sheets = tuple(s for s in stylesheets if s and s.strip())
    if not sheets:
        raise ValueError("the CSS upload is empty; the editor cannot render a preview without it")
    return _store_bundle(db, store_id, blobs, sheets, source="upload")


def store_has_preview_css(db: DbSession, store_id) -> bool:
    """True iff the store has at least one stylesheet — the precondition for any preview."""
    count = db.scalar(
        select(func.count()).select_from(CssTemplate).where(CssTemplate.store_id == store_id)
    )
    return bool(count)


def require_preview_css(db: DbSession, store_id) -> None:
    """Raise :class:`PreviewBlockedError` unless the store has a stylesheet (the editor's gate)."""
    if not store_has_preview_css(db, store_id):
        raise PreviewBlockedError(
            "the editor will not render a preview without a stylesheet — "
            "read the theme CSS or upload one first (spec 01 §2)"
        )


__all__ = [
    "INGESTED",
    "UPLOAD_REQUIRED",
    "PreviewBlockedError",
    "CssIngestionResult",
    "variant_signature",
    "ingest_theme_css",
    "ingest_uploaded_css",
    "store_has_preview_css",
    "require_preview_css",
]
