"""Reset-to-fresh safety rails (spec 07 §5).

Every test uses throwaway directories and a *monkeypatched* production default — nothing
here can touch the real platform-default directory.
"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from pdpd.config import resolve_config
from pdpd.layout import ensure_layout, first_init
from pdpd.reset import ResetRefused, reset_instance

pytestmark = pytest.mark.unit


def _pin_production_default(monkeypatch, path) -> None:
    """Make ``is_production_default`` treat ``path`` as the production default directory."""
    monkeypatch.setattr("pdpd.config.platform_default_data_dir", lambda: path)


def test_refuses_production_default_directory(monkeypatch, tmp_path):
    config = resolve_config(data_dir=tmp_path / "prod", port=8776)
    first_init(config)  # give it a marker, to prove the prod rail fires *first*
    _pin_production_default(monkeypatch, config.data_dir)

    with pytest.raises(ResetRefused, match="production default"):
        reset_instance(config)

    assert config.marker_path.exists()  # nothing deleted


def test_refuses_directory_without_marker(monkeypatch, tmp_path):
    config = resolve_config(data_dir=tmp_path / "notpdpd", port=8777)
    _pin_production_default(monkeypatch, tmp_path / "elsewhere")
    ensure_layout(config)  # subdirs exist but NO marker written

    with pytest.raises(ResetRefused, match="marker"):
        reset_instance(config)

    assert config.pgdata.exists()  # nothing deleted


def test_refuses_running_instance(monkeypatch, tmp_path):
    config = resolve_config(data_dir=tmp_path / "test", port=8777)
    _pin_production_default(monkeypatch, tmp_path / "elsewhere")
    first_init(config)

    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        config.lock_path.write_text(json.dumps({"pid": proc.pid}), encoding="utf-8")
        with pytest.raises(ResetRefused, match="running"):
            reset_instance(config)
        assert config.marker_path.exists()  # nothing deleted
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_successful_reset_deletes_only_pdpd_contents(monkeypatch, tmp_path):
    config = resolve_config(data_dir=tmp_path / "test", port=8777)
    _pin_production_default(monkeypatch, tmp_path / "elsewhere")
    first_init(config)
    # seed some content pdpd would have created
    (config.blobs_dir / "ab").mkdir(parents=True)
    (config.blobs_dir / "ab" / "deadbeef").write_bytes(b"blob")

    reset_instance(config)

    assert not config.marker_path.exists()
    assert not config.blobs_dir.exists()
    assert not config.pgdata.exists()
    # the data dir itself remains (reset returns it to empty, not deleted)
    assert config.data_dir.exists()
