"""Seam implementations: content-addressed blobs, deterministic model, keyring (ADR 0006/0009)."""

from __future__ import annotations

import pytest

from pdpd.seams import build_seams
from pdpd.seams.blobstore import BlobStore, FilesystemBlobStore
from pdpd.seams.model_gateway import ModelGateway, StubModelGateway
from pdpd.seams.secrets import DataDirKeyring, SecretStore

pytestmark = pytest.mark.unit


def test_blobstore_is_content_addressed(tmp_path):
    store = FilesystemBlobStore(tmp_path / "blobs")
    d1 = store.put(b"hello")
    d2 = store.put(b"hello")  # identical bytes dedupe to one address
    assert d1 == d2
    assert store.get(d1) == b"hello"
    assert store.exists(d1)
    assert not store.exists("0" * 64)
    with pytest.raises(KeyError):
        store.get("0" * 64)


def test_stub_model_is_deterministic_and_offline():
    gw = StubModelGateway()
    a = gw.complete("summarize this", system="be terse")
    b = gw.complete("summarize this", system="be terse")
    assert a == b  # same input -> identical output, no network
    assert a.model == "stub-deterministic-v0"


def test_keyring_roundtrip_and_get_or_create(tmp_path):
    ring = DataDirKeyring(tmp_path / "secrets")
    ring.set("token", "s3cr3t")
    assert ring.get("token") == "s3cr3t"
    # value is not stored as raw plaintext
    assert "s3cr3t" not in (tmp_path / "secrets" / "keyring.json").read_text()

    made = ring.get_or_create("auto")
    assert ring.get_or_create("auto") == made  # stable across calls
    ring.delete("token")
    assert ring.get("token") is None


def test_build_seams_selects_local_implementations(tmp_path):
    from pdpd.config import resolve_config

    config = resolve_config(data_dir=tmp_path / "d", port=8776)
    seams = build_seams(config)
    assert isinstance(seams.blobs, BlobStore)
    assert isinstance(seams.model, ModelGateway)
    assert isinstance(seams.secrets, SecretStore)
    assert isinstance(seams.blobs, FilesystemBlobStore)
