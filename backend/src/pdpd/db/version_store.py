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

import difflib
import hashlib
import json
from typing import Any

from pdpd.seams.blobstore import BlobStore

# ADR 0002 calls the exact number "a Tuesday"; spec 03 accepted ~256 KB (2026-07-17).
SPILL_THRESHOLD_BYTES = 256 * 1024

#: The one field big enough to be worth spilling — the description body (spec 02 §4).
BODY_FIELD = "description"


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


def store_fields(
    fields: dict[str, Any], blobs: BlobStore
) -> tuple[dict[str, Any], str | None, str]:
    """The write half of the spill seam: logical field payloads → what actually goes on the row.

    Returns ``(stored_fields, body_blob_ref, content_hash)``. The content hash is always taken
    over the **logical** fields — the body's storage location must never change a version's
    content address, or an identical body would dedupe differently either side of the threshold.
    When the body spills, it is dropped from ``stored_fields`` and only the pointer survives on
    the row; :func:`load_fields` puts it back.
    """
    logical = dict(fields)
    digest = content_hash(logical)
    body = str(logical.get(BODY_FIELD, ""))
    _inline, body_blob_ref = maybe_spill(body.encode("utf-8"), blobs)
    stored = dict(logical)
    if body_blob_ref is not None:
        stored.pop(BODY_FIELD, None)
    return stored, body_blob_ref, digest


def load_fields(
    stored_fields: dict[str, Any] | None, body_blob_ref: str | None, blobs: BlobStore
) -> dict[str, Any]:
    """The read half of the spill seam: rehydrate a spilled body transparently.

    Callers get the logical field payloads back whichever side of the threshold the body landed
    on — spill is a storage decision, never a shape the rest of pdpd has to know about.
    """
    fields = dict(stored_fields or {})
    if body_blob_ref:
        fields[BODY_FIELD] = blobs.get(body_blob_ref).decode("utf-8")
    return fields


def unified_diff_text(
    old: str, new: str, *, fromfile: str = "predecessor", tofile: str = "published"
) -> str:
    """The one text-diff artifact pdpd produces — filed to the blobs on publish, and re-derived
    on demand for any version pair (issue #55).

    Both the publish path (:func:`pdpd.stores.publish.make_diff`) and the version-pair diff go
    through here, so a diff shown in the Version Manager is byte-for-byte the artifact the
    publish that created it filed.
    """
    return "\n".join(
        difflib.unified_diff(
            (old or "").splitlines(),
            (new or "").splitlines(),
            fromfile=fromfile,
            tofile=tofile,
            lineterm="",
        )
    )
