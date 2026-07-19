"""The SPA mount is present-but-unbuilt-safe (M0 unit 4).

The backend must serve the built SPA when ``frontend/dist`` exists, and no-op gracefully
when it does not — so the API (and this suite) work without a Node build. These tests drive
:func:`pdpd.app.spa.mount_spa` through ``PDPD_SPA_DIR`` and never require a real build.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pdpd.app.factory import create_app
from pdpd.app.spa import spa_dist_dir
from pdpd.config import resolve_config

pytestmark = pytest.mark.unit


def _config(tmp_path: Path):
    return resolve_config(data_dir=tmp_path / "instance", port=8776, db_port=9776)


def test_spa_dist_dir_none_when_absent(tmp_path, monkeypatch):
    monkeypatch.setenv("PDPD_SPA_DIR", str(tmp_path / "does-not-exist"))
    assert spa_dist_dir() is None


def test_spa_dist_dir_none_without_index(tmp_path, monkeypatch):
    # a bare dist/ with no index.html must not count (it would shadow the API with 404s)
    empty = tmp_path / "dist"
    empty.mkdir()
    monkeypatch.setenv("PDPD_SPA_DIR", str(empty))
    assert spa_dist_dir() is None


def test_health_still_works_when_spa_absent(tmp_path, monkeypatch):
    monkeypatch.setenv("PDPD_SPA_DIR", str(tmp_path / "nope"))
    app = create_app(_config(tmp_path), engine=None)
    client = TestClient(app)

    # /health answers, and there is no SPA to serve, so unknown paths 404 (not index.html)
    assert client.get("/health").status_code == 200
    assert client.get("/some/spa/route").status_code == 404


def test_spa_served_when_built(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><title>pdpd</title>", encoding="utf-8")
    (dist / "app.js").write_text("console.log('pdpd')", encoding="utf-8")
    monkeypatch.setenv("PDPD_SPA_DIR", str(dist))

    app = create_app(_config(tmp_path), engine=None)
    client = TestClient(app)

    # the API route still wins over the SPA mount
    assert client.get("/health").status_code == 200
    # root serves the SPA
    root = client.get("/")
    assert root.status_code == 200
    assert "pdpd" in root.text
    # a real asset is served
    assert client.get("/app.js").status_code == 200
    # an unknown client-side route falls back to index.html (SPA deep-link)
    fallback = client.get("/login")
    assert fallback.status_code == 200
    assert "<!doctype html>" in fallback.text.lower()
