"""Where a per-store rate budget actually comes from (spec 04 §1).

:mod:`pdpd.adapters.rate_budget` defines the *seam* — the protocol an adapter charges on every
platform call, and two implementations. This module is the policy in front of it: the one place
that decides **how much budget a caller gets**, so "every adapter call passes through a per-store
budget" is true of real call sites and not only of the interface.

Two callers, two shapes, because the risk is different:

* :func:`interactive_budget` — a single HTTP request that happens to talk to the platform (bucket
  derivation reads one product per distinct product in the selection). It is bounded because an
  interactive request must not be able to spend a store's whole platform allowance; when it runs
  out the route says so and the user retries, which is a slower, honest answer rather than a
  throttled store.
* :func:`fan_out_budget` — one *claim* of a bulk run job. Exhausting it is not a failure: the
  worker parks the job with its resume cursor and the queue's cooldown brings it back
  (:func:`pdpd.workers.queue.pause_job`), so platform pressure **slows the run** instead of
  burning the allowance on retries (spec 01 §12 failure modes).

The capacities are **policy, not measurements** — deliberate ceilings chosen to bound a caller,
not numbers read off any platform. The real per-platform token bucket (each adapter declares a
``rate_limit_model``) drops in behind :class:`~pdpd.adapters.rate_budget.RateBudget` without
touching a call site, which is the whole point of the seam.
"""

from __future__ import annotations

from pdpd.adapters.rate_budget import FixedRateBudget, RateBudget

#: Platform calls one interactive request may spend. Bucket derivation over a large selection is
#: the caller that presses on this; past it the route refuses with a retry, never a 500.
INTERACTIVE_CALL_BUDGET = 2000

#: Platform calls one claim of a bulk-run job may spend. The per-page pipeline costs several
#: (pre-flight read, the write, the read-back), so this is thousands of pages per claim; a run
#: longer than that pauses and resumes rather than running the store's allowance down.
FAN_OUT_CALL_BUDGET = 20000


def interactive_budget(capacity: int | None = None) -> RateBudget:
    """The budget for one interactive, platform-touching request."""
    return FixedRateBudget(INTERACTIVE_CALL_BUDGET if capacity is None else capacity)


def fan_out_budget(capacity: int | None = None) -> RateBudget:
    """The budget for one claim of a fan-out job."""
    return FixedRateBudget(FAN_OUT_CALL_BUDGET if capacity is None else capacity)


__all__ = [
    "INTERACTIVE_CALL_BUDGET",
    "FAN_OUT_CALL_BUDGET",
    "interactive_budget",
    "fan_out_budget",
]
