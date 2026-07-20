"""Platform adapters (spec 04, ADR 0001).

The per-platform plugin layer: a single normalized interface (:mod:`pdpd.adapters.interface`)
that every platform implements, speaking only the normalized model
(:mod:`pdpd.adapters.normalized`). **Nothing outside this package touches a platform API** —
that boundary is the whole architecture, and it is greppable: a platform base URL, a GraphQL
endpoint, or a platform transport lives only under ``pdpd/adapters/`` (asserted by
``tests/unit/test_adapter_boundary.py``).

v1.0.0's build-and-test double is the mock Shopify adapter
(:mod:`pdpd.adapters.shopify`), which implements the full interface over a synthetic,
recorded-shape fixture store until go-live.
"""

from __future__ import annotations

from pdpd.adapters.errors import (
    AdapterError,
    CapabilityNotSupported,
    ForbiddenScopeError,
    IdentityCheckFailed,
    RateBudgetExceeded,
    ThemeCssUnavailable,
    UnmappedFieldError,
    WebhookVerificationError,
    WriteConflictError,
)
from pdpd.adapters.interface import CAPABILITIES, PlatformAdapter, WebhookChannel
from pdpd.adapters.rate_budget import FixedRateBudget, RateBudget, UnlimitedRateBudget

__all__ = [
    "PlatformAdapter",
    "WebhookChannel",
    "CAPABILITIES",
    "RateBudget",
    "UnlimitedRateBudget",
    "FixedRateBudget",
    "AdapterError",
    "IdentityCheckFailed",
    "ForbiddenScopeError",
    "UnmappedFieldError",
    "WriteConflictError",
    "ThemeCssUnavailable",
    "CapabilityNotSupported",
    "RateBudgetExceeded",
    "WebhookVerificationError",
]
