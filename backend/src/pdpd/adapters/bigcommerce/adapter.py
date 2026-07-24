"""The mock BigCommerce adapter (spec 04 §3).

Implements the full :class:`~pdpd.adapters.interface.PlatformAdapter` spine over the
fixture-backed :class:`~pdpd.adapters.bigcommerce.transport.MockBigCommerceTransport`, translating
raw BigCommerce REST v3 shapes to the normalized model via
:mod:`pdpd.adapters.bigcommerce.mapping`. It is the build-and-test double for BigCommerce until real
credentials exist at go-live (a real sandbox is a §9 go-live item) — the conformance suite runs
against exactly this object, the *same* suite the Shopify adapter passes, which is the whole measure
of ADR 0001's "a platform is a plugin" claim.
"""

from __future__ import annotations

import json

from pdpd.adapters.bigcommerce import mapping
from pdpd.adapters.bigcommerce.api_version import BIGCOMMERCE_API_VERSION
from pdpd.adapters.bigcommerce.transport import NATIVE_ADDRESSES, MockBigCommerceTransport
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

#: The exact write scopes pdpd requests at the BigCommerce write authorization (spec 04 §3/§49).
#: Products/custom-fields/metafields/images all write through ``store_v2_products`` on the REST v3
#: API; there is **no theme-write scope here, and there never is one** (hard constraint 3) —
#: BigCommerce's ``store_themes_manage`` is exactly the scope pdpd must never hold. This is the one
#: place the list is written: both :meth:`MockBigCommerceAdapter.required_write_scopes` and the
#: ``write_scopes`` field of :meth:`MockBigCommerceAdapter.capabilities` read it, so the request
#: makes and the capability it declares can never disagree, and the build-time scope test fails the
#: moment a theme scope appears.
BIGCOMMERCE_WRITE_SCOPES: tuple[str, ...] = ("store_v2_products",)


class MockBigCommerceWebhookChannel(WebhookChannel):
    """The mock's subscribe/verify/handle webhook surface (spec 04 §1)."""

    def __init__(self, budget: RateBudget, transport: MockBigCommerceTransport) -> None:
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
            platform_product_id=str(body["product_id"]),
        )


class MockBigCommerceAdapter(PlatformAdapter):
    """The full BigCommerce interface over the synthetic fixture store."""

    def __init__(
        self,
        budget: RateBudget | None = None,
        *,
        transport: MockBigCommerceTransport | None = None,
    ) -> None:
        super().__init__(budget)
        self.transport = transport if transport is not None else MockBigCommerceTransport()

    # --- connect ---------------------------------------------------------------------------

    def _connect(self, oauth: OAuthGrant) -> ConnectionGrant:
        # The platform can only return an authenticating identity it recognizes as associated with
        # this store's account; if it cannot, that is IdentityCheckFailed (spec 04 §7). pdpd still
        # performs the final "is this the official store account?" verification upstream.
        recognized = {self.transport.store_info()["admin_email"]}
        if oauth.consenting_email not in recognized:
            raise IdentityCheckFailed(
                f"{oauth.consenting_email!r} is not an identity associated with the store account"
            )
        return ConnectionGrant(
            scope=oauth.scope,
            identity_email=oauth.consenting_email,
            granted_scopes=oauth.granted_scopes,
            token=f"mock-bc-token-{oauth.scope.value}",
        )

    def _connect_read(self, oauth: OAuthGrant) -> ConnectionGrant:
        return self._connect(oauth)

    def _connect_write(self, oauth: OAuthGrant) -> ConnectionGrant:
        return self._connect(oauth)

    @classmethod
    def required_write_scopes(cls) -> tuple[str, ...]:
        # The designated write surfaces, from the single source above — never a theme scope.
        return BIGCOMMERCE_WRITE_SCOPES

    # --- reads -----------------------------------------------------------------------------

    def _list_catalog(self, cursor: str | None) -> CatalogPage:
        page, next_cursor = self.transport.products_page(cursor)
        items = tuple(item for product in page for item in mapping.product_catalog_items(product))
        return CatalogPage(items=items, next_cursor=next_cursor)

    def _read_product(self, platform_product_id: str) -> NormalizedProduct:
        node = self.transport.product(platform_product_id)
        if node is None:
            raise KeyError(platform_product_id)
        # Discovery reads only the metafields our app may see — another app's app_only metafields
        # are never surfaced (ADR 0003). The readable set is fetched here and handed to the mapping.
        readable = self.transport.product_metafields(platform_product_id)
        return mapping.product_to_normalized(node, readable)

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
        url = f"bigcommerce-cdn://{media.content_hash}"
        result = self.transport.append_image(platform_product_id, url, media.alt)
        return MediaUploadResult(
            platform_media_id=result["id"],
            position=result["position"],
            is_primary=False,  # append-only, never the thumbnail/primary (hard constraint 4)
        )

    # --- reports / rules / webhooks --------------------------------------------------------

    def _read_reports(self, skus: tuple[str, ...], window: ReportWindow) -> ReportResult:
        snapshot = self.transport.report_snapshot(window.value)
        if snapshot is None:
            # The platform serves no report for this window — absent, never zero-filled.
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
        return MockBigCommerceWebhookChannel(self._budget, self.transport)

    # --- capabilities ----------------------------------------------------------------------

    def capabilities(self) -> Capabilities:
        # The declared KPI set and proof-query support come from the transport (the platform
        # config), so BigCommerce's thinner reporting is declared honestly rather than overstated —
        # a caller branches on this, never on the platform name (ADR 0001). ``supports_proof_query``
        # is a *separate* honest declaration, not inferred from the KPI set: BigCommerce can report
        # revenue in its metrics mirror yet still lack the native best-seller-by-revenue proof
        # query, which is exactly why the F2 ladder degrades to units by default here (spec 04 §3).
        kpi_set = self.transport.report_kpis()
        return Capabilities(
            platform="bigcommerce",
            api_version=BIGCOMMERCE_API_VERSION,
            kpi_set=kpi_set,
            # BigCommerce carries both legacy custom fields and namespaced metafields; cross-app
            # metafields sit behind ``permission_set`` (ADR 0003) — declared, so a caller degrades
            # on the semantics rather than the name.
            metafield_semantics="custom_fields_and_permissioned_metafields",
            native_addresses=NATIVE_ADDRESSES,
            rate_limit_model=RateLimitModel.CALLS_PER_SECOND,  # BigCommerce's per-window quota
            supports_proof_query=self.transport.supports_proof_query(),
            supports_theme_css_read=self.transport.serves_theme_css(),
            write_scopes=BIGCOMMERCE_WRITE_SCOPES,  # the one source; never a theme-write scope (#3)
            media_append_only=True,
            # BigCommerce surfaces per-product membership through its **categories** (mapped to the
            # normalized ``collections``), but category assignment is **static** — no server-side
            # dynamic set. Only Shopify has dynamic membership (ADR 0003), so this is declared False
            # while the surfaces flag is True: a caller reads collections here but must re-read to
            # keep them fresh rather than trusting the platform to maintain a rule (issue #80).
            surfaces_collection_membership=True,
            dynamic_collection_membership=False,
        )


__all__ = [
    "MockBigCommerceAdapter",
    "MockBigCommerceWebhookChannel",
    "BIGCOMMERCE_WRITE_SCOPES",
]
