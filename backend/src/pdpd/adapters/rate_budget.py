"""The per-store rate-budget seam (spec 04 §1).

Every adapter call passes through a per-store budget: "the bulk fan-out's throttle lives at
this seam." An adapter is constructed with a :class:`RateBudget` and calls ``consume`` at the
top of every capability method, so the throttle is enforced in one place and a caller cannot
route around it. The seam is deliberately synchronous and simple here — the real workers will
select a token-bucket implementation tuned to each platform's declared ``rate_limit_model``
without changing a single call site (the same seam discipline as :mod:`pdpd.seams`).
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pdpd.adapters.errors import RateBudgetExceeded


@runtime_checkable
class RateBudget(Protocol):
    """A per-store call budget an adapter consults on every platform call."""

    def consume(self, call: str, cost: int = 1) -> None:
        """Charge ``cost`` for ``call``; raise :class:`RateBudgetExceeded` if over budget."""
        ...

    @property
    def remaining(self) -> int | None:
        """Remaining budget, or ``None`` for an unlimited budget."""
        ...


class UnlimitedRateBudget:
    """The default budget: never throttles. Used wherever throttling is not being exercised
    (most tests, single-item interactive reads)."""

    def consume(self, call: str, cost: int = 1) -> None:  # noqa: ARG002 - protocol shape
        return None

    @property
    def remaining(self) -> int | None:
        return None


class FixedRateBudget:
    """A simple depleting budget of ``capacity`` total call-cost, per store.

    Deterministic and dependency-free — enough to prove the seam is honored (a budget of 0
    blocks the first call) and to let the bulk tests assert the throttle is consulted. A
    real leaky-bucket/refill model drops in behind the same :class:`RateBudget` protocol.
    """

    def __init__(self, capacity: int) -> None:
        if capacity < 0:
            raise ValueError("capacity must be >= 0")
        self._capacity = capacity
        self._spent = 0

    def consume(self, call: str, cost: int = 1) -> None:  # noqa: ARG002 - call named for real impls
        if cost < 0:
            raise ValueError("cost must be >= 0")
        if self._spent + cost > self._capacity:
            raise RateBudgetExceeded(
                f"rate budget exhausted on {call!r}: "
                f"{self._spent}/{self._capacity} spent, need {cost}"
            )
        self._spent += cost

    @property
    def remaining(self) -> int | None:
        return self._capacity - self._spent


__all__ = ["RateBudget", "UnlimitedRateBudget", "FixedRateBudget"]
