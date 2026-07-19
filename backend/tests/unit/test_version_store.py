"""Unit: content addressing and the large-body spill helpers (version_store.py)."""

from __future__ import annotations

import pytest

from pdpd.db.version_store import (
    SPILL_THRESHOLD_BYTES,
    content_hash,
    maybe_spill,
)
from pdpd.seams.blobstore import FilesystemBlobStore, content_digest

pytestmark = pytest.mark.unit


def test_content_hash_is_stable_and_order_independent():
    a = content_hash({"description": "hi", "tags": ["x", "y"]})
    b = content_hash({"tags": ["x", "y"], "description": "hi"})
    assert a == b  # canonical (sorted keys) → identical payloads hash identically
    assert len(a) == 64 and all(c in "0123456789abcdef" for c in a)


def test_content_hash_differs_on_different_content():
    assert content_hash({"description": "a"}) != content_hash({"description": "b"})


def test_small_body_stays_inline(tmp_path):
    blobs = FilesystemBlobStore(tmp_path / "blobs")
    body = b"x" * 1024
    inline, ref = maybe_spill(body, blobs)
    assert inline == body
    assert ref is None


def test_large_body_spills_to_blob(tmp_path):
    blobs = FilesystemBlobStore(tmp_path / "blobs")
    body = b"y" * (SPILL_THRESHOLD_BYTES + 1)
    inline, ref = maybe_spill(body, blobs)
    assert inline is None
    assert ref == content_digest(body)
    assert blobs.get(ref) == body  # the body is recoverable from the pointer


def test_body_exactly_at_threshold_stays_inline(tmp_path):
    blobs = FilesystemBlobStore(tmp_path / "blobs")
    body = b"z" * SPILL_THRESHOLD_BYTES
    inline, ref = maybe_spill(body, blobs)
    assert inline == body
    assert ref is None
