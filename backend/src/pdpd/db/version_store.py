"""Version-store helpers: content addressing and the large-body spill (ADR 0002, spec 03 §3).

A ``pdp_version`` carries the *mapped field payloads* inline as JSONB and content-addresses
them with a SHA-256 (:func:`content_hash`). A single large body (the description) can dwarf
everything else, so bodies over :data:`SPILL_THRESHOLD_BYTES` are pushed to the content-
addressed :class:`~pdpd.seams.blobstore.BlobStore` and the row keeps only the pointer in
``body_blob_ref`` (spec 02 §4). This module is the minimal, storage-engine-agnostic seam for
that decision — the row-writing code (a later unit) calls it; it never reaches for a blob
store directly.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pdpd.seams.blobstore import BlobStore

# ADR 0002 calls the exact number "a Tuesday"; spec 03 accepted ~256 KB (2026-07-17).
SPILL_THRESHOLD_BYTES = 256 * 1024


def canonical_json(fields: dict[str, Any]) -> bytes:
    """Serialize field payloads deterministically so identical content hashes identically."""
    return json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def content_hash(fields: dict[str, Any]) -> str:
    """The content address for a version's mapped field payloads: lowercase hex SHA-256."""
    return hashlib.sha256(canonical_json(fields)).hexdigest()


def maybe_spill(body: bytes, blobs: BlobStore) -> tuple[bytes | None, str | None]:
    """Decide inline-vs-blob for a single large body.

    Returns ``(inline_body, body_blob_ref)`` — exactly one is non-``None``. Bodies at or
    below :data:`SPILL_THRESHOLD_BYTES` stay inline; larger bodies are written to ``blobs``
    (content-addressed, so identical bodies dedupe) and only the digest is kept on the row.
    """
    if len(body) <= SPILL_THRESHOLD_BYTES:
        return body, None
    digest = blobs.put(body)
    return None, digest
