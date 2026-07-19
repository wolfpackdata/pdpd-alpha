"""Minimal auth lockout / rate-limit (spec 06 §5, spec 08 §1/§9).

A per-process, in-memory failed-attempt tracker keyed by login identifier. It reads its
thresholds from :class:`~pdpd.auth.config.AuthConfig` (the Ry-editable file) — so the numbers
are never hard-coded even though the *mechanism* is intentionally minimal here.

**M7 hardens this.** In-memory means the counter is per-process and resets on restart — fine
as the honest-human guardrail v1.0.0 needs, wrong as a determined-attacker defense. M7 makes
it durable and distributed behind this same interface; nothing above the tracker changes.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict

from pdpd.auth.config import AuthConfig


class LockoutTracker:
    """Counts recent failed logins per identifier and reports when one is locked out."""

    def __init__(self, auth_config: AuthConfig) -> None:
        self._config = auth_config
        self._lock = threading.Lock()
        # identifier -> list of failure epoch-seconds within the active window
        self._failures: dict[str, list[float]] = defaultdict(list)

    def _prune(self, key: str, now: float) -> None:
        window = self._config.lockout_window_seconds
        self._failures[key] = [t for t in self._failures[key] if now - t < window]

    def is_locked(self, identifier: str) -> bool:
        """True iff ``identifier`` has reached the failure threshold inside the window."""
        key = identifier.lower()
        now = time.monotonic()
        with self._lock:
            self._prune(key, now)
            return len(self._failures[key]) >= self._config.max_failed_attempts

    def record_failure(self, identifier: str) -> None:
        """Register one failed attempt for ``identifier``."""
        key = identifier.lower()
        now = time.monotonic()
        with self._lock:
            self._prune(key, now)
            self._failures[key].append(now)

    def reset(self, identifier: str) -> None:
        """Clear the failure history for ``identifier`` (a successful login)."""
        key = identifier.lower()
        with self._lock:
            self._failures.pop(key, None)
