"""The mock Shopify adapter (spec 04 §2).

Implements the full :class:`~pdpd.adapters.interface.PlatformAdapter` spine over the
fixture-backed :class:`~pdpd.adapters.shopify.transport.MockShopifyTransport`, translating raw
Shopify GraphQL (``2026-07``) shapes to the normalized model via
:mod:`pdpd.adapters.shopify.mapping`. It is the build-and-test double for Shopify until real
credentials exist at go-live — the conformance suite runs against exactly this object.
"""

from __future__ import annotations

import json

from pdpd.adapters.errors import IdentityCheckFailed, WebhookVerificationError
from pdpd.adapters.interface import PlatformAdapter, WebhookChannel
from pdpd.adapters.normalized import (
    Capabilities,
    CatalogPage,
    ConnectionGrant,
    MappedFieldWrite,
    MediaUpload,
    MediaUploadResult,
    NormalizedProduct,
    OAuthGrant,
    PublicPage,
    RateLimitModel,
    ReportResult,
    ReportRow,
    ReportWindow,
    RulePredicate,
    RuleResolution,
    StoredField,
    ThemeCss,
    WebhookEvent,
    WebhookSubscription,
    WebhookTopic,
    WriteResult,
)
from pdpd.adapters.rate_budget import RateBudget
from pdpd.adapters.shopify import mapping
from pdpd.adapters.shopify.api_version import SHOPIFY_API_VERSION
from pdpd.adapters.shopify.transport import NATIVE_ADDRESSES, MockShopifyTransport

#: The exact write scopes pdpd requests at the Shopify write authorization (spec 04 §2/§49).
#: Products/metafields/media all write through ``write_products`` on the pinned Admin API; there
#: is **no theme-write scope here, and there never is one** (hard constraint 3). This is the one
#: place the list is written: both :meth:`MockShopifyAdapter.required_write_scopes` and the
#: ``write_scopes`` field of :meth:`MockShopifyAdapter.capabilities` read it, so the request pdpd
#: makes and the capability it declares can never disagree. Adding a scope here is the single edit
#: a reviewer audits — and the build-time scope test fails the moment a theme scope appears.
SHOPIFY_WRITE_SCOPES: tuple[str, ...] = ("write_products",)


class MockShopifyWebhookChannel(WebhookChannel):
    """The mock's subscribe/verify/handle webhook surface (spec 04 §1)."""

    def __init__(self, budget: RateBudget, transport: MockShopifyTransport) -> None:
        super().__init__(budget)
        self._transport = transport

    def _subscribe(self, topic: WebhookTopic) -> WebhookSubscription:
        sub_id = self._transport.subscribe(topic.value)
        return WebhookSubscription(topic=topic, subscription_id=sub_id)

    def _verify(self, payload: bytes, signature: str) -> bool:
        return self._transport.verify(payload, signature)

    def _handle(self, payload: bytes, signature: str) -> WebhookEvent:
        if not self._transport.verify(payload, signature):
            raise WebhookVerificationError("webhook HMAC verification failed")
        body = json.loads(payload.decode("utf-8"))
        return WebhookEvent(
            topic=WebhookTopic(body["topic"]),
            platform_product_id=body["product_id"],
        )


class MockShopifyAdapter(PlatformAdapter):
    """The full Shopify interface over the synthetic fixture store."""

    def __init__(
        self,
        budget: RateBudget | None = None,
        *,
        transport: MockShopifyTransport | None = None,
    ) -> None:
        super().__init__(budget)
        self.transport = transport if transport is not None else MockShopifyTransport()

    # --- connect ---------------------------------------------------------------------------

    def _connect(self, oauth: OAuthGrant) -> ConnectionGrant:
        # The platform can only return an authenticating identity it recognizes as associated
        # with this store; if it cannot, that is IdentityCheckFailed (spec 04 §7). pdpd still
        # performs the final "is this the official store account?" verification (unit 2).
        recognized = {self.transport.shop()["email"]}
        if oauth.consenting_email not in recognized:
            raise IdentityCheckFailed(
                f"{oauth.consenting_email!r} is not an identity associated with the store account"
            )
        return ConnectionGrant(
            scope=oauth.scope,
            identity_email=oauth.consenting_email,
            granted_scopes=oauth.granted_scopes,
            token=f"mock-token-{oauth.scope.value}",
        )

    def _connect_read(self, oauth: OAuthGrant) -> ConnectionGrant:
        return self._connect(oauth)

    def _connect_write(self, oauth: OAuthGrant) -> ConnectionGrant:
        return self._connect(oauth)

    @classmethod
    def required_write_scopes(cls) -> tuple[str, ...]:
        # The designated write surfaces, from the single source above — never a theme scope.
        return SHOPIFY_WRITE_SCOPES

    # --- reads -----------------------------------------------------------------------------

    def _list_catalog(self, cursor: str | None) -> CatalogPage:
        page, next_cursor = self.transport.products_page(cursor)
        items = tuple(item for product in page for item in mapping.product_catalog_items(product))
        return CatalogPage(items=items, next_cursor=next_cursor)

    def _read_product(self, platform_product_id: str) -> NormalizedProduct:
        node = self.transport.product(platform_product_id)
        if node is None:
            raise KeyError(platform_product_id)
        return mapping.product_to_normalized(node)

    def _read_public_page(self, url: str) -> PublicPage:
        status, html = self.transport.public_page(url)
        return PublicPage(url=url, status_code=status, html=html)

    def _read_theme_css(self) -> ThemeCss:
        sheets = self.transport.theme_stylesheets()
        # Empty → the platform would not serve CSS: signal the upload fallback (spec 04 §1).
        return ThemeCss(available=bool(sheets), stylesheets=tuple(sheets))

    # --- writes ----------------------------------------------------------------------------

    def _write_fields(
        self, platform_product_id: str, payloads: tuple[MappedFieldWrite, ...]
    ) -> WriteResult:
        stored: list[StoredField] = []
        for payload in payloads:
            value = self.transport.write_product_field(
                platform_product_id, payload.platform_address, payload.value
            )
            stored.append(
                StoredField(
                    field=payload.field,
                    platform_address=payload.platform_address,
                    stored_value=value,
                )
            )
        return WriteResult(stored=tuple(stored))

    def _upload_media(self, platform_product_id: str, media: MediaUpload) -> MediaUploadResult:
        url = f"shopify-cdn://{media.content_hash}"
        result = self.transport.append_media(platform_product_id, url, media.alt)
        return MediaUploadResult(
            platform_media_id=result["id"],
            position=result["position"],
            is_primary=False,  # append-only, never primary (hard constraint 4)
        )

    # --- reports / rules / webhooks --------------------------------------------------------

    def _read_reports(self, skus: tuple[str, ...], window: ReportWindow) -> ReportResult:
        snapshot = self.transport.report_snapshot(window.value)
        if snapshot is None:
            # The platform serves no report for this window — absent, never zero-filled. No rows,
            # no supplied KPIs, no source report to attribute (report ingestion records nothing).
            return ReportResult(window=window, rows=(), supplied_kpis=frozenset(), report_id=None)
        raw_rows = snapshot["rows"]
        supplied = frozenset(snapshot["supplied_kpis"])
        rows: list[ReportRow] = []
        for sku in skus:
            if sku in raw_rows:
                rows.append(mapping.report_row(sku, raw_rows[sku], window))
        return ReportResult(
            window=window,
            rows=tuple(rows),
            supplied_kpis=supplied,
            report_id=snapshot["report_id"],
        )

    def _resolve_rule(self, predicate: RulePredicate) -> RuleResolution:
        matched = self.transport.resolve(predicate.kind.value, predicate.value)
        return RuleResolution(predicate=predicate, matched_product_ids=tuple(matched))

    def _webhooks(self) -> WebhookChannel:
        return MockShopifyWebhookChannel(self._budget, self.transport)

    # --- capabilities ----------------------------------------------------------------------

    def capabilities(self) -> Capabilities:
        # The declared KPI set comes from the transport (the platform config), so a thinner
        # report shape is declared honestly rather than overstated — a caller branches on this,
        # never on the platform name (ADR 0001). The native revenue proof is available only when
        # revenue is actually declared (the F2 ladder's honesty).
        kpi_set = self.transport.report_kpis()
        return Capabilities(
            platform="shopify",
            api_version=SHOPIFY_API_VERSION,
            kpi_set=kpi_set,
            metafield_semantics="namespaced_metafields_with_definitions",
            # Declared, not guessed: `seo.title` / `seo.description` are dotted *native* fields.
            native_addresses=NATIVE_ADDRESSES,
            rate_limit_model=RateLimitModel.LEAKY_BUCKET,
            supports_proof_query="revenue" in kpi_set,  # 90-day revenue-by-SKU (spec 04 §2)
            supports_theme_css_read=True,
            write_scopes=SHOPIFY_WRITE_SCOPES,  # the one source; never a theme-write scope (#3)
            media_append_only=True,
            # Shopify surfaces per-product collection membership (the ``collections`` connection),
            # and it is the one platform with **server-side dynamic** membership — smart collections
            # whose membership the platform maintains from a rule (ADR 0003, issue #80). Both are
            # declared honestly here; a caller branches on the capability, never the platform name.
            surfaces_collection_membership=True,
            dynamic_collection_membership=True,
        )


__all__ = ["MockShopifyAdapter", "MockShopifyWebhookChannel", "SHOPIFY_WRITE_SCOPES"]
