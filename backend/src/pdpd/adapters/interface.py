"""The platform adapter interface (spec 04 §1).

Every platform implements one interface; **nothing outside an adapter touches a platform
API** (ADR 0001). This module defines that interface as an abstract base with a
template-method spine: each of the twelve public capability methods is concrete — it charges
the per-store rate budget, then delegates to an abstract ``_capability`` the platform
implements. That makes "every adapter call passes through a per-store budget" (spec 04 §1) a
*structural* guarantee, not a convention each adapter must remember to honor.

The twelve capabilities operate exclusively in normalized-model terms
(:mod:`pdpd.adapters.normalized`) — the only currency that crosses this boundary.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from pdpd.adapters.errors import ForbiddenScopeError, UnmappedFieldError
from pdpd.adapters.normalized import (
    WRITABLE_FIELDS,
    Capabilities,
    CatalogPage,
    ConnectionGrant,
    ConnectionScope,
    MappedFieldWrite,
    MediaUpload,
    MediaUploadResult,
    NormalizedProduct,
    OAuthGrant,
    PublicPage,
    ReportResult,
    ReportWindow,
    RulePredicate,
    RuleResolution,
    ThemeCss,
    WebhookEvent,
    WebhookSubscription,
    WebhookTopic,
    WriteResult,
)
from pdpd.adapters.rate_budget import RateBudget, UnlimitedRateBudget

#: The twelve capabilities every adapter declares (spec 04 §1). Named here so the conformance
#: suite can assert an adapter exposes exactly this set — the measure of ADR 0001's
#: "platform is a plugin" claim.
CAPABILITIES: tuple[str, ...] = (
    "connect_read",
    "connect_write",
    "list_catalog",
    "read_product",
    "read_public_page",
    "read_theme_css",
    "write_fields",
    "upload_media",
    "read_reports",
    "resolve_rule",
    "webhooks",
    "capabilities",
)

#: Scope substrings that must never be requested at connect — a theme-write scope, on any
#: platform (spec 04 §1, hard constraint 3). Matched case-insensitively against requested
#: scopes so ``write_themes`` / ``theme.write`` / ``write_online_store_themes`` all trip it.
_FORBIDDEN_SCOPE_MARKERS: tuple[str, ...] = ("theme",)


def _reject_theme_write(scopes: tuple[str, ...]) -> None:
    for scope in scopes:
        lowered = scope.lower()
        if any(marker in lowered for marker in _FORBIDDEN_SCOPE_MARKERS) and "write" in lowered:
            raise ForbiddenScopeError(
                f"refusing a theme-write scope {scope!r}: pdpd never holds one (spec 04 §1)"
            )


def _reject_out_of_scope(granted: tuple[str, ...], designated: tuple[str, ...]) -> None:
    """Refuse any granted scope outside the adapter's designated write surfaces (spec 04 §49).

    The second half of "scopes limited to the designated write surfaces": ``_reject_theme_write``
    forbids the one scope pdpd must *never* hold, and this forbids *everything* pdpd did not
    request. A platform (or a tampered callback) that returns a broader grant than pdpd asked for
    is refused rather than stored — the write connection only ever carries the exact surfaces the
    build declared, so an over-broad token can never come to rest in the secrets seam.
    """
    allowed = {s.lower() for s in designated}
    for scope in granted:
        if scope.lower() not in allowed:
            raise ForbiddenScopeError(
                f"refusing scope {scope!r}: outside the designated write surfaces "
                f"{tuple(designated)!r} (spec 04 §49)"
            )


class WebhookChannel(ABC):
    """The subscribe/verify/handle surface of the ``webhooks`` capability (spec 04 §1).

    Split out so the one capability's three operations each pass through the rate budget on
    the same template-method spine as the top-level capabilities.
    """

    def __init__(self, budget: RateBudget) -> None:
        self._budget = budget

    def subscribe(self, topic: WebhookTopic) -> WebhookSubscription:
        self._budget.consume("webhooks.subscribe")
        return self._subscribe(topic)

    def verify(self, payload: bytes, signature: str) -> bool:
        # Verification is local crypto, not a platform call — no budget charge.
        return self._verify(payload, signature)

    def handle(self, payload: bytes, signature: str) -> WebhookEvent:
        return self._handle(payload, signature)

    @abstractmethod
    def _subscribe(self, topic: WebhookTopic) -> WebhookSubscription: ...

    @abstractmethod
    def _verify(self, payload: bytes, signature: str) -> bool: ...

    @abstractmethod
    def _handle(self, payload: bytes, signature: str) -> WebhookEvent: ...


class PlatformAdapter(ABC):
    """The one interface every platform implements (spec 04 §1).

    Construct with the per-store :class:`RateBudget`; the default unlimited budget is for
    interactive single-item use where the fan-out throttle does not apply.
    """

    def __init__(self, budget: RateBudget | None = None) -> None:
        self._budget: RateBudget = budget if budget is not None else UnlimitedRateBudget()

    @property
    def budget(self) -> RateBudget:
        """The per-store budget every call on this adapter charges (spec 04 §1).

        Readable, not settable: a caller may ask how much room is left — the bulk fan-out does,
        so it never *starts* a page it cannot finish (:mod:`pdpd.workers.bulk_publish`) — but it
        cannot swap the budget out from under the calls it is about to make.
        """
        return self._budget

    # --- connect (spec 04 §1) --------------------------------------------------------------

    def connect_read(self, oauth: OAuthGrant) -> ConnectionGrant:
        """Complete the read-scope OAuth and return the authenticating identity.

        pdpd verifies the returned ``identity_email`` is associated with the official store
        account before storing the connection (spec 03 §1) — the adapter returns it, the
        caller decides.
        """
        if oauth.scope is not ConnectionScope.READ:
            raise ValueError("connect_read requires a READ-scope grant")
        _reject_theme_write(oauth.granted_scopes)
        self._budget.consume("connect_read")
        return self._connect_read(oauth)

    def connect_write(self, oauth: OAuthGrant) -> ConnectionGrant:
        """The second, explicit authorization; same identity requirement; write surfaces only
        — **never a theme-write scope** (spec 04 §1, hard constraint 3).

        The scope limiting is **structural**, not a comment (issue #88): pdpd's own request is
        :meth:`required_write_scopes`, verified theme-free here on every call, and the grant that
        comes back is refused unless it is bounded by that exact designated set. A theme-write
        scope, or any scope pdpd did not request, is rejected *before* the platform is touched and
        before anything is stored.
        """
        if oauth.scope is not ConnectionScope.WRITE:
            raise ValueError("connect_write requires a WRITE-scope grant")
        designated = self.required_write_scopes()
        # pdpd's own request can never carry a theme-write scope — assert it structurally, so a
        # future adapter that put one in its designated list trips here rather than in review.
        _reject_theme_write(designated)
        # The grant is refused unless it is theme-free and bounded by the designated surfaces.
        _reject_theme_write(oauth.granted_scopes)
        _reject_out_of_scope(oauth.granted_scopes, designated)
        self._budget.consume("connect_write")
        return self._connect_write(oauth)

    @classmethod
    @abstractmethod
    def required_write_scopes(cls) -> tuple[str, ...]:
        """The exact OAuth scopes pdpd **requests** at the write authorization (spec 04 §49).

        The single source of truth for this adapter's designated write surfaces — the same list
        :meth:`capabilities` reports as ``write_scopes``, so the two can never drift. Declared as a
        classmethod that consults **no** platform API, so build-time verification can assert the
        exact list (and that it carries no theme scope, on any platform) without a live connection.
        """
        ...

    # --- read (spec 04 §1) -----------------------------------------------------------------

    def list_catalog(self, cursor: str | None = None) -> CatalogPage:
        """Paged, resumable catalog read yielding normalized identifiers."""
        self._budget.consume("list_catalog")
        return self._list_catalog(cursor)

    def read_product(self, platform_product_id: str) -> NormalizedProduct:
        """Full product: fields, discovered (offered, not used) metafields, media with
        positions, template signal."""
        self._budget.consume("read_product")
        return self._read_product(platform_product_id)

    def read_public_page(self, url: str) -> PublicPage:
        """The rendered public page — a plain, self-rate-limited GET."""
        self._budget.consume("read_public_page")
        return self._read_public_page(url)

    def read_theme_css(self) -> ThemeCss:
        """Theme stylesheet(s), read-only. Unavailability → the upload fallback path.

        There is no write counterpart anywhere in the interface: pdpd never writes theme/CSS
        assets (hard constraint 3).
        """
        self._budget.consume("read_theme_css")
        return self._read_theme_css()

    # --- write (spec 04 §1) ----------------------------------------------------------------

    def write_fields(
        self, platform_product_id: str, payloads: tuple[MappedFieldWrite, ...]
    ) -> WriteResult:
        """Write **only** the explicitly mapped fields; return what the platform stored.

        Guards the two hard constraints structurally before any platform call: every payload
        must target a writable, user-mapped field — a ``title_readonly`` (or otherwise
        non-writable) target is refused (hard constraints 1 & 2). It never *creates* a page;
        it writes fields on an existing product.
        """
        for payload in payloads:
            if payload.field not in WRITABLE_FIELDS:
                raise UnmappedFieldError(
                    f"refusing to write non-writable field {payload.field.value!r} "
                    "(title is read-only; pdpd writes only mapped, writable fields)"
                )
        self._budget.consume("write_fields")
        return self._write_fields(platform_product_id, payloads)

    def upload_media(self, platform_product_id: str, media: MediaUpload) -> MediaUploadResult:
        """Append a media item to the merchant's library — append-position only, never
        primary (hard constraint 4)."""
        self._budget.consume("upload_media")
        result = self._upload_media(platform_product_id, media)
        if result.is_primary:  # defense in depth: the primary slot is never pdpd's to write
            raise ValueError("upload_media must never return a primary media item")
        return result

    # --- reports / rules / webhooks (spec 04 §1) -------------------------------------------

    def read_reports(self, skus: tuple[str, ...], window: ReportWindow) -> ReportResult:
        """Revenue/units/traffic (+ conversion where available) from the platform's own
        reports. The result declares which KPIs were actually supplied."""
        self._budget.consume("read_reports")
        return self._read_reports(skus, window)

    def resolve_rule(self, predicate: RulePredicate) -> RuleResolution:
        """Evaluate a platform-neutral group-rule predicate via the platform filter API
        (ADR 0003)."""
        self._budget.consume("resolve_rule")
        return self._resolve_rule(predicate)

    def webhooks(self) -> WebhookChannel:
        """The catalog-change webhook channel (subscribe/verify/handle)."""
        return self._webhooks()

    # --- static declaration (spec 04 §1) ---------------------------------------------------

    @abstractmethod
    def capabilities(self) -> Capabilities:
        """Static declaration: KPI set, metafield semantics, rate-limit model, proof-query
        support — how the product degrades per platform without ``if platform ==`` upstream.

        Local by construction: it consults no platform API, so it charges no budget.
        """
        ...

    # --- the platform-specific spine (implemented per adapter) -----------------------------

    @abstractmethod
    def _connect_read(self, oauth: OAuthGrant) -> ConnectionGrant: ...

    @abstractmethod
    def _connect_write(self, oauth: OAuthGrant) -> ConnectionGrant: ...

    @abstractmethod
    def _list_catalog(self, cursor: str | None) -> CatalogPage: ...

    @abstractmethod
    def _read_product(self, platform_product_id: str) -> NormalizedProduct: ...

    @abstractmethod
    def _read_public_page(self, url: str) -> PublicPage: ...

    @abstractmethod
    def _read_theme_css(self) -> ThemeCss: ...

    @abstractmethod
    def _write_fields(
        self, platform_product_id: str, payloads: tuple[MappedFieldWrite, ...]
    ) -> WriteResult: ...

    @abstractmethod
    def _upload_media(self, platform_product_id: str, media: MediaUpload) -> MediaUploadResult: ...

    @abstractmethod
    def _read_reports(self, skus: tuple[str, ...], window: ReportWindow) -> ReportResult: ...

    @abstractmethod
    def _resolve_rule(self, predicate: RulePredicate) -> RuleResolution: ...

    @abstractmethod
    def _webhooks(self) -> WebhookChannel: ...


__all__ = ["CAPABILITIES", "PlatformAdapter", "WebhookChannel"]
