"""Adapter error taxonomy.

Every adapter raises from this shared set, so callers handle failures in platform-neutral
terms (the point of ADR 0001). The conformance suite asserts these are what an adapter
raises for the corresponding conditions.
"""

from __future__ import annotations


class AdapterError(Exception):
    """Base class for every adapter-raised error."""


class IdentityCheckFailed(AdapterError):
    """The OAuth identity is not provably associated with the store account (spec 04 §7).

    A connection whose identity check fails is never stored (spec 03 §1).
    """


class ForbiddenScopeError(AdapterError):
    """A connect flow requested a scope pdpd must never hold — in particular a theme-write
    scope, on any platform (spec 04 §1 ``connect_write``, hard constraint 3)."""


class UnmappedFieldError(AdapterError):
    """A write targeted a field that is not user-mapped, or the read-only title field.

    pdpd writes only explicitly mapped fields and never the title (hard constraints 1 & 2).
    """


class WriteConflictError(AdapterError):
    """The live page diverged from the last-known version — the *your-page-changed* event,
    not an error in the ordinary sense (spec 04 §5). Surfaced so the orchestrator can
    re-present rather than blindly overwrite."""


class ThemeCssUnavailable(AdapterError):
    """The platform would not serve theme CSS — the signal to take the upload fallback path
    (spec 04 §1 ``read_theme_css``)."""


class CapabilityNotSupported(AdapterError):
    """The adapter's platform does not support this capability natively; the caller degrades
    per the declared ``capabilities()`` (e.g. the F2 proof ladder)."""


class RateBudgetExceeded(AdapterError):
    """The per-store rate budget for this adapter is exhausted (spec 04 §1 rate budgets).

    The bulk fan-out's throttle lives at the adapter seam; workers back off on this.
    """


class WebhookVerificationError(AdapterError):
    """A webhook delivery failed HMAC/signature verification and must be rejected."""


__all__ = [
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
