"""Auth config: code defaults, the Ry-editable override file, and cookie-secure derivation."""

from __future__ import annotations

import json

import pytest

from pdpd.auth.config import (
    DEFAULT_MAX_FAILED_ATTEMPTS,
    DEFAULT_SESSION_LIFETIME_DAYS,
    AuthConfig,
    load_auth_config,
    resolve_cookie_secure,
)
from pdpd.config import resolve_config

pytestmark = pytest.mark.unit


def _config(tmp_path):
    return resolve_config(data_dir=tmp_path / "d", port=8776)


def test_defaults_when_no_file(tmp_path):
    cfg = load_auth_config(_config(tmp_path))
    assert cfg.session_lifetime_days == DEFAULT_SESSION_LIFETIME_DAYS
    assert cfg.max_failed_attempts == DEFAULT_MAX_FAILED_ATTEMPTS


def test_override_file_is_read(tmp_path):
    config = _config(tmp_path)
    config.config_dir.mkdir(parents=True, exist_ok=True)
    (config.config_dir / "auth.json").write_text(
        json.dumps({"max_failed_attempts": 3, "session_lifetime_days": 7, "unknown": "ignored"}),
        encoding="utf-8",
    )
    cfg = load_auth_config(config)
    assert cfg.max_failed_attempts == 3
    assert cfg.session_lifetime_days == 7
    # untouched keys keep their defaults
    assert cfg.lockout_window_seconds == AuthConfig().lockout_window_seconds


def test_malformed_file_falls_back_to_defaults(tmp_path):
    config = _config(tmp_path)
    config.config_dir.mkdir(parents=True, exist_ok=True)
    (config.config_dir / "auth.json").write_text("not json{", encoding="utf-8")
    assert load_auth_config(config) == AuthConfig()


def test_cookie_secure_derivation():
    cfg = AuthConfig()
    assert resolve_cookie_secure(cfg, "127.0.0.1") is False
    assert resolve_cookie_secure(cfg, "localhost") is False
    assert resolve_cookie_secure(cfg, "pdpd.ai") is True
    # explicit override wins over derivation
    assert resolve_cookie_secure(AuthConfig(cookie_secure=True), "127.0.0.1") is True
