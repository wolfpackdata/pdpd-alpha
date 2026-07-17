"""DB port derivation: app port + 1000, overridable by PDPD_DB_PORT / --db-port (spec 07 §2)."""

from __future__ import annotations

import pytest

from pdpd.config import DB_PORT_OFFSET, DEFAULT_APP_PORT, resolve_config

pytestmark = pytest.mark.unit


def test_db_port_derives_from_app_port(clean_env, tmp_path):
    config = resolve_config(data_dir=tmp_path, port=8776)
    assert config.db_port == 8776 + DB_PORT_OFFSET == 9776


def test_default_ports(clean_env, tmp_path):
    config = resolve_config(data_dir=tmp_path)
    assert config.app_port == DEFAULT_APP_PORT
    assert config.db_port == DEFAULT_APP_PORT + DB_PORT_OFFSET


def test_db_port_env_override_breaks_derivation(clean_env, monkeypatch, tmp_path):
    monkeypatch.setenv("PDPD_DB_PORT", "12345")
    config = resolve_config(data_dir=tmp_path, port=8776)
    assert config.db_port == 12345  # explicit override, not 9776


def test_db_port_flag_wins_over_env(clean_env, monkeypatch, tmp_path):
    monkeypatch.setenv("PDPD_DB_PORT", "12345")
    config = resolve_config(data_dir=tmp_path, port=8776, db_port=22222)
    assert config.db_port == 22222


def test_test_instance_alternate_port_set(clean_env, tmp_path):
    """The test launcher's 8777 set derives 9777 for the DB (spec 07 §4)."""
    config = resolve_config(data_dir=tmp_path, port=8777)
    assert config.app_port == 8777
    assert config.db_port == 9777
