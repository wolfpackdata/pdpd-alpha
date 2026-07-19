"""Auth configuration — defaults in code, optionally overridden by a Ry-editable file.

The anti-abuse guardrails (spec 06 §5, spec 08 §1/§9) are **never hard-coded**: thresholds
live in a config file Ry can edit. This module carries the *defaults in code* and reads an
optional JSON override at ``<data-dir>/config/auth.json`` (per-instance, under the data-dir
seam — spec 07). Only the keys present in the file override; everything else keeps its
default.

**M7 hardens this.** v1.0.0 ships the minimal read + an in-memory lockout (see
:mod:`pdpd.auth.lockout`); the durable, distributed guardrails are M7 work. The seam that
survives is this file: the thresholds already come from config, so hardening is an
implementation swap, not a schema or API change.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from pdpd.config import InstanceConfig

AUTH_CONFIG_FILE = "auth.json"

# 30-day rolling session lifetime is the accepted default (spec 06 §1, ratified 2026-07-17).
DEFAULT_SESSION_LIFETIME_DAYS = 30
# Minimal lockout: N failures inside a window locks the account for a cooldown. Sized so no
# honest human hits it (spec 06 §5); a real person mistypes a few times, not five-plus.
DEFAULT_MAX_FAILED_ATTEMPTS = 5
DEFAULT_LOCKOUT_WINDOW_SECONDS = 15 * 60
DEFAULT_LOCKOUT_COOLDOWN_SECONDS = 15 * 60


@dataclass(frozen=True)
class AuthConfig:
    """Resolved auth knobs for one instance (defaults overlaid by the optional file)."""

    session_lifetime_days: int = DEFAULT_SESSION_LIFETIME_DAYS
    max_failed_attempts: int = DEFAULT_MAX_FAILED_ATTEMPTS
    lockout_window_seconds: int = DEFAULT_LOCKOUT_WINDOW_SECONDS
    lockout_cooldown_seconds: int = DEFAULT_LOCKOUT_COOLDOWN_SECONDS
    # None → derive from the host (loopback/http ⇒ insecure so the local dev cookie works;
    # anything else ⇒ Secure). An explicit bool in the file wins.
    cookie_secure: bool | None = None


_KNOWN_KEYS = {
    "session_lifetime_days",
    "max_failed_attempts",
    "lockout_window_seconds",
    "lockout_cooldown_seconds",
    "cookie_secure",
}


def load_auth_config(config: InstanceConfig) -> AuthConfig:
    """Read ``<data-dir>/config/auth.json`` over the code defaults.

    A missing or unreadable file yields the code defaults unchanged.
    """
    path = config.config_dir / AUTH_CONFIG_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return AuthConfig()
    if not isinstance(raw, dict):
        return AuthConfig()
    overrides = {k: v for k, v in raw.items() if k in _KNOWN_KEYS}
    return AuthConfig(**{**AuthConfig().__dict__, **overrides})


def resolve_cookie_secure(auth_config: AuthConfig, host: str) -> bool:
    """Whether the session cookie carries ``Secure``.

    Explicit config wins; otherwise a loopback host (local http dev) yields ``False`` so the
    cookie is actually stored, and every other host yields ``True``.
    """
    if auth_config.cookie_secure is not None:
        return auth_config.cookie_secure
    return host not in ("127.0.0.1", "localhost", "::1")
