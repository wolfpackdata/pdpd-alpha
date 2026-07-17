"""Resolution precedence: flag > env > platform default (spec 07 §1–2)."""

from __future__ import annotations

from pathlib import Path

import pytest

from pdpd import paths
from pdpd.config import DEFAULT_APP_PORT, resolve_config

pytestmark = pytest.mark.unit


def test_default_when_nothing_set(clean_env, monkeypatch):
    fake_default = Path("/fake/default/pdpd").resolve()
    monkeypatch.setattr(paths, "platform_default_data_dir", lambda: fake_default)
    # config imports the name into its own namespace; patch there too.
    monkeypatch.setattr("pdpd.config.platform_default_data_dir", lambda: fake_default)

    config = resolve_config()

    assert config.data_dir == fake_default
    assert config.app_port == DEFAULT_APP_PORT
    assert config.db_port == DEFAULT_APP_PORT + 1000


def test_env_overrides_default(clean_env, monkeypatch, tmp_path):
    monkeypatch.setenv("PDPD_DATA_DIR", str(tmp_path / "envdir"))
    monkeypatch.setenv("PDPD_PORT", "9001")

    config = resolve_config()

    assert config.data_dir == (tmp_path / "envdir").resolve()
    assert config.app_port == 9001
    assert config.db_port == 10001  # derived from the env port


def test_flag_overrides_env(clean_env, monkeypatch, tmp_path):
    monkeypatch.setenv("PDPD_DATA_DIR", str(tmp_path / "envdir"))
    monkeypatch.setenv("PDPD_PORT", "9001")

    config = resolve_config(data_dir=tmp_path / "flagdir", port=7777)

    assert config.data_dir == (tmp_path / "flagdir").resolve()
    assert config.app_port == 7777
    assert config.db_port == 8777  # derived from the flag port


def test_flag_wins_for_every_knob(clean_env, tmp_path):
    config = resolve_config(data_dir=tmp_path / "d", port=5000, db_port=5555, host="127.0.0.1")
    assert config.app_port == 5000
    assert config.db_port == 5555  # explicit db-port flag, not derived
    assert config.host == "127.0.0.1"
