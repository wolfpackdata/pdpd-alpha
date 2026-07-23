"""The in-memory fair-use limiter — a sliding-window counter, exactly like the login lockout.

Per-process and in-memory (:class:`pdpd.auth.lockout.LockoutTracker`'s shape): it counts recent
events for a key inside the governing rule's window and trips when the count reaches the limit.
That is enough for the honest-human backstop v1.0.0 needs — the counter resets on restart, which
is fine for a guardrail whose whole job is to slow a burst, and **M7 hardens it** to durable and
distributed behind this same ``check`` interface.

**What a trip is, and what it is not.** A trip raises :class:`GuardrailTripped`, which carries
codes only (D-023): the guardrail's name, its scope, its limit, its window, and how long to wait.
It deliberately carries **no** ``cap``/``spent``/``balance`` field — nothing a client could render
as the merchant's own spend cap. The refusal code is :data:`FAIR_USE_PAUSE`, which the client turns
into copy that is honest about what happened: pdpd paused abnormally fast activity for a moment, it
is not a spending limit, and it costs nothing.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from dataclasses import dataclass

from pdpd.guardrails.config import GuardrailConfig, GuardrailRule

__all__ = ["FAIR_USE_PAUSE", "GuardrailTripped", "FairUseLimiter"]

#: The one refusal code every tripped guardrail carries. Named a **pause**, not a *cap* or a
#: *limit*, so nothing downstream mistakes an anti-abuse backstop for the merchant's spend cap — the
#: two are different mechanisms (spec 06 §5) and must never degrade to the same sentence.
FAIR_USE_PAUSE = "fair_use_pause"


@dataclass
class GuardrailTripped(Exception):
    """A guardrail paused an action, carried as data — codes and numbers, never a sentence.

    :meth:`payload` is what crosses the wire; the client composes the merchant copy from the code
    and the numbers. The absence of any money field is deliberate: this is not a cap.
    """

    action: str
    scope: str
    limit: int
    window_seconds: int
    retry_after_seconds: int
    code: str = FAIR_USE_PAUSE

    def __str__(self) -> str:  # pragma: no cover - debugging aid, never merchant copy
        return f"{self.code} (action={self.action}, limit={self.limit}/{self.window_seconds}s)"

    def payload(self) -> dict:
        """The wire shape: the guardrail's identity and timing, no prose and no money."""
        return {
            "error": self.code,
            "guardrail": self.action,
            "scope": self.scope,
            "limit": self.limit,
            "window_seconds": self.window_seconds,
            "retry_after_seconds": self.retry_after_seconds,
        }


class FairUseLimiter:
    """Counts recent events per key and trips a guardrail when a key reaches its rule's limit."""

    def __init__(self, config: GuardrailConfig) -> None:
        self._config = config
        self._lock = threading.Lock()
        # (action, key) -> monotonic event timestamps inside the active window
        self._events: dict[tuple[str, str], list[float]] = defaultdict(list)

    def config_rule(self, action: str) -> GuardrailRule | None:
        """The rule governing ``action``, or ``None`` — so a caller can build the key before
        counting, without reaching past the limiter into its config."""
        return self._config.rule(action)

    def _prune(self, bucket: tuple[str, str], rule: GuardrailRule, now: float) -> None:
        self._events[bucket] = [t for t in self._events[bucket] if now - t < rule.window_seconds]

    def check(self, action: str, key: str, *, now: float | None = None) -> None:
        """Record one event for ``(action, key)`` and **raise** if it reaches the guardrail.

        The record-then-decide order is what makes the guardrail trip on the event that reaches the
        limit rather than the one after it: the arriving request is counted, and if that pushes the
        window's count to the rule's ``limit`` it is the one paused. An action with no configured
        rule is never guarded — it returns immediately, recording nothing.
        """
        rule = self._config.rule(action)
        if rule is None:
            return
        at = time.monotonic() if now is None else now
        bucket = (action, key)
        with self._lock:
            self._prune(bucket, rule, at)
            events = self._events[bucket]
            if len(events) >= rule.limit:
                # The window is already full: this request is paused and **not** recorded, so a
                # client that retries immediately does not push the retry estimate ever further out.
                oldest = events[0]
                retry_after = max(1, int(rule.window_seconds - (at - oldest)) + 1)
                raise GuardrailTripped(
                    action=action,
                    scope=rule.scope,
                    limit=rule.limit,
                    window_seconds=rule.window_seconds,
                    retry_after_seconds=retry_after,
                )
            events.append(at)
