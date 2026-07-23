"""Anti-abuse guardrails — the backstop of spec 01 §19 / spec 06 §5.

Guardrails on **every plan**, free and paid alike, sized so **no honest human hits one**. They are
not a second spend cap and not a quota: free editing stays truly unlimited as product policy
(spec 06 §5), the merchant's own brake is the spend cap (:mod:`pdpd.stores.credits`), and the
platform's own rate budget is the adapter seam (:mod:`pdpd.adapters.rate_budget`). These three are
*three different mechanisms, never conflated* — a guardrail exists only to stop abnormal,
abuse-level call volume before it costs the instance, and when one trips it says **exactly that**
rather than impersonating a cap the merchant set.

Two things this package holds, and only these two:

* :mod:`pdpd.guardrails.config` — the thresholds, **never hard-coded**: code defaults sized
  generously, overridable by Ry at ``<data-dir>/config/guardrails.json`` (the same seam as
  :mod:`pdpd.auth.config` and :mod:`pdpd.billing.rebate_config`).
* :mod:`pdpd.guardrails.limiter` — a per-process, in-memory sliding-window counter (exactly the
  shape of :class:`pdpd.auth.lockout.LockoutTracker`) that trips when a key's recent event count
  reaches its rule's limit. **M7 hardens this** into a durable/distributed limiter behind the same
  interface; nothing above the tracker changes.

The refusal it raises carries **codes only** (D-023): the wire payload names the guardrail, the
scope, the limit, the window and when to retry — no sentence, and deliberately no cap/limit/spend
field that a client could mistake for the merchant's own brake. The client authors the honest copy.
"""

from __future__ import annotations

from pdpd.guardrails.config import (
    BULK_RUN_OPEN,
    GUARDRAIL_CONFIG_FILE,
    NL_TURN,
    GuardrailConfig,
    GuardrailRule,
    default_guardrail_config,
    load_guardrail_config,
)
from pdpd.guardrails.limiter import (
    FAIR_USE_PAUSE,
    FairUseLimiter,
    GuardrailTripped,
)

__all__ = [
    "GUARDRAIL_CONFIG_FILE",
    "BULK_RUN_OPEN",
    "NL_TURN",
    "GuardrailConfig",
    "GuardrailRule",
    "default_guardrail_config",
    "load_guardrail_config",
    "FAIR_USE_PAUSE",
    "FairUseLimiter",
    "GuardrailTripped",
]
