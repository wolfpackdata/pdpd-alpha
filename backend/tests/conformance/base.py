"""Reusable adapter conformance base (spec 04 §1).

``AdapterConformanceSuite`` is an abstract set of interface-semantics tests. It is **not**
collected directly (its name is not ``Test*``); a per-adapter test file subclasses it as
``Test<Platform>Conformance``, implements the small abstract probe surface (how to build the
adapter and a few known-good fixture values), and pytest then collects every inherited
``test_*`` against that adapter. This is the structure M9's BigCommerce adapter reuses
unchanged — the promise that the interface, not the platform, is what tests assert.

The probe surface is deliberately tiny: a factory plus a handful of "a value known to exist
in this adapter's fixture store" accessors. Everything else — pagination, read-back, the hard
constraints, the rate-budget seam — is asserted generically here.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import pytest

from pdpd.adapters.errors import (
    ForbiddenScopeError,
    IdentityCheckFailed,
    RateBudgetExceeded,
    UnmappedFieldError,
    WebhookVerificationError,
)
from pdpd.adapters.interface import CAPABILITIES, PlatformAdapter
from pdpd.adapters.normalized import (
    Capabilities,
    CatalogItem,
    CatalogPage,
    ConnectionGrant,
    ConnectionScope,
    MappedFieldWrite,
    MediaKind,
    MediaUpload,
    MediaUploadResult,
    NormalizedProduct,
    OAuthGrant,
    PdpField,
    PublicPage,
    ReportResult,
    ReportWindow,
    RulePredicate,
    RuleResolution,
    ThemeCss,
    WebhookEvent,
    WebhookTopic,
    WriteResult,
)
from pdpd.adapters.rate_budget import FixedRateBudget, RateBudget


class AdapterConformanceSuite(ABC):
    """Interface-semantics every adapter must satisfy. Subclass, don't instantiate."""

    # --- probe surface a concrete adapter must supply --------------------------------------

    @abstractmethod
    def make_adapter(self, budget: RateBudget | None = None) -> PlatformAdapter:
        """Return a fresh adapter over an isolated fixture store."""

    @abstractmethod
    def store_account_email(self) -> str:
        """An email the platform recognizes as the store account (identity check passes)."""

    @abstractmethod
    def sample_product_id(self) -> str:
        """A platform product id known to exist in the fixture store."""

    @abstractmethod
    def sample_product_url(self) -> str:
        """A public URL that resolves to a product page (status 200)."""

    @abstractmethod
    def writable_mapping(self) -> MappedFieldWrite:
        """A valid mapped-field write for :meth:`sample_product_id`."""

    @abstractmethod
    def present_sku(self) -> str:
        """A SKU present in the 90-day report window."""

    @abstractmethod
    def rule_with_matches(self) -> RulePredicate:
        """A predicate that resolves to at least one product."""

    @abstractmethod
    def sign_webhook(self, adapter: PlatformAdapter, payload: bytes) -> str:
        """Produce a valid delivery signature for ``payload`` (platform-specific crypto)."""

    def expects_theme_css(self) -> bool:
        """Whether this adapter's fixture serves theme CSS (default: yes)."""
        return True

    def expects_dynamic_collections(self) -> bool:
        """Whether this platform maintains membership server-side dynamically (default: no).

        Only Shopify (smart collections) does; BigCommerce categories are static (ADR 0003)."""
        return False

    def multi_collection_product_id(self) -> str | None:
        """A product id known to be a member of **two or more** collections, or ``None`` if this
        adapter's fixture has none — the probe for the multi-collection case (issue #80)."""
        return None

    # --- capability declaration ------------------------------------------------------------

    def test_exposes_all_twelve_capabilities(self) -> None:
        adapter = self.make_adapter()
        assert len(CAPABILITIES) == 12
        for name in CAPABILITIES:
            assert callable(getattr(adapter, name)), f"missing capability {name}"

    def test_capabilities_declaration_is_typed(self) -> None:
        caps = self.make_adapter().capabilities()
        assert isinstance(caps, Capabilities)
        assert caps.platform and caps.api_version
        assert caps.media_append_only is True

    def test_declares_no_theme_write_scope(self) -> None:
        # Hard constraint 3 / spec 04 §1: never a theme-write scope, on any platform.
        for scope in self.make_adapter().capabilities().write_scopes:
            lowered = scope.lower()
            assert not ("theme" in lowered and "write" in lowered), scope

    def test_required_write_scopes_are_theme_free_and_match_capabilities(self) -> None:
        # The scopes pdpd *requests* at the write authorization (spec 04 §49). No theme scope of
        # any kind, on any platform (hard constraint 3), and the single source: the requested list
        # and the declared ``write_scopes`` must be the same object of truth, never two that drift.
        adapter = self.make_adapter()
        requested = adapter.required_write_scopes()
        assert requested, "an adapter must declare the write surfaces it requests"
        for scope in requested:
            assert "theme" not in scope.lower(), scope
        assert tuple(requested) == tuple(adapter.capabilities().write_scopes)

    def test_connect_write_refuses_a_scope_outside_the_designated_surfaces(self) -> None:
        # "Scopes limited to the designated write surfaces": a grant carrying a scope pdpd did not
        # request is refused before the platform is touched — an over-broad token never lands.
        adapter = self.make_adapter()
        extra = tuple(adapter.required_write_scopes()) + ("read_orders_that_was_never_requested",)
        with pytest.raises(ForbiddenScopeError):
            adapter.connect_write(
                OAuthGrant(
                    scope=ConnectionScope.WRITE,
                    consenting_email=self.store_account_email(),
                    granted_scopes=extra,
                )
            )

    # --- connect ---------------------------------------------------------------------------

    def test_connect_read_returns_authenticating_identity(self) -> None:
        adapter = self.make_adapter()
        grant = adapter.connect_read(
            OAuthGrant(
                scope=ConnectionScope.READ,
                consenting_email=self.store_account_email(),
                granted_scopes=("read_products",),
            )
        )
        assert isinstance(grant, ConnectionGrant)
        assert grant.identity_email == self.store_account_email()
        assert grant.scope is ConnectionScope.READ
        assert grant.token

    def test_connect_read_rejects_write_scope_grant(self) -> None:
        adapter = self.make_adapter()
        with pytest.raises(ValueError):
            adapter.connect_read(
                OAuthGrant(scope=ConnectionScope.WRITE, consenting_email=self.store_account_email())
            )

    def test_connect_write_refuses_theme_write_scope(self) -> None:
        adapter = self.make_adapter()
        with pytest.raises(ForbiddenScopeError):
            adapter.connect_write(
                OAuthGrant(
                    scope=ConnectionScope.WRITE,
                    consenting_email=self.store_account_email(),
                    granted_scopes=("write_products", "write_themes"),
                )
            )

    def test_connect_fails_identity_check_for_unknown_email(self) -> None:
        adapter = self.make_adapter()
        with pytest.raises(IdentityCheckFailed):
            adapter.connect_read(
                OAuthGrant(
                    scope=ConnectionScope.READ,
                    consenting_email="stranger@nowhere.invalid",
                    granted_scopes=("read_products",),
                )
            )

    # --- catalog ---------------------------------------------------------------------------

    def test_list_catalog_paginates_resumably(self) -> None:
        adapter = self.make_adapter()
        seen: list[CatalogItem] = []
        cursor: str | None = None
        pages = 0
        while True:
            page = adapter.list_catalog(cursor)
            assert isinstance(page, CatalogPage)
            for item in page.items:
                assert isinstance(item, CatalogItem)
            seen.extend(page.items)
            pages += 1
            if page.next_cursor is None:
                break
            cursor = page.next_cursor
            assert pages < 1000, "pagination did not terminate"
        assert pages >= 2, "fixture should span multiple pages"
        variant_ids = [i.platform_variant_id for i in seen if i.platform_variant_id]
        assert len(variant_ids) == len(set(variant_ids)), "duplicate variant ids across pages"

    def test_list_catalog_resumes_from_cursor(self) -> None:
        adapter = self.make_adapter()
        first = adapter.list_catalog(None)
        assert first.next_cursor is not None
        resumed = adapter.list_catalog(first.next_cursor)
        assert resumed.items and resumed.items[0] not in first.items

    # --- collection membership (issue #80) -------------------------------------------------

    def test_capabilities_declares_collection_membership_semantics(self) -> None:
        # Both flags are declared, and declared honestly: a platform cannot maintain a *dynamic*
        # membership it does not surface at all. The dynamic flag matches this adapter's probe —
        # only Shopify has server-side dynamic membership (ADR 0003).
        caps = self.make_adapter().capabilities()
        assert isinstance(caps.surfaces_collection_membership, bool)
        assert isinstance(caps.dynamic_collection_membership, bool)
        if caps.dynamic_collection_membership:
            assert caps.surfaces_collection_membership, "dynamic membership implies surfacing it"
        assert caps.dynamic_collection_membership is self.expects_dynamic_collections()

    def test_read_product_yields_collection_membership_when_surfaced(self) -> None:
        adapter = self.make_adapter()
        surfaces = adapter.capabilities().surfaces_collection_membership
        product = adapter.read_product(self.sample_product_id())
        # Always a tuple of names, never None; no duplicates.
        assert isinstance(product.collections, tuple)
        assert len(product.collections) == len(set(product.collections))
        if not surfaces:
            # A platform that does not surface membership yields none — never a fabricated set.
            assert product.collections == ()
            return
        # A surfaced platform names the collections this product belongs to.
        multi_id = self.multi_collection_product_id()
        if multi_id is not None:
            multi = adapter.read_product(multi_id)
            assert len(multi.collections) >= 2, "a multi-collection product carries ≥2 collections"

    # --- product read ----------------------------------------------------------------------

    def test_read_product_returns_normalized_shape(self) -> None:
        adapter = self.make_adapter()
        product = adapter.read_product(self.sample_product_id())
        assert isinstance(product, NormalizedProduct)
        assert product.platform_product_id == self.sample_product_id()
        # Media positions are 1-based and strictly increasing; at most one primary.
        positions = [m.position for m in product.media]
        assert positions == sorted(positions)
        assert len(positions) == len(set(positions))
        assert sum(1 for m in product.media if m.is_primary) <= 1
        # Discovered metafields are offered as addresses, not read into use.
        for mf in product.discovered_metafields:
            assert "." in mf.address

    # --- writes: the hard constraints ------------------------------------------------------

    def test_write_fields_writes_only_mapped_and_reads_back(self) -> None:
        adapter = self.make_adapter()
        mapping = self.writable_mapping()
        result = adapter.write_fields(self.sample_product_id(), (mapping,))
        assert isinstance(result, WriteResult)
        stored = {s.platform_address: s.stored_value for s in result.stored}
        assert mapping.platform_address in stored

    def test_write_fields_refuses_title(self) -> None:
        # Hard constraint 2: pdpd never writes the title (title is read-only by construction).
        adapter = self.make_adapter()
        with pytest.raises(UnmappedFieldError):
            adapter.write_fields(
                self.sample_product_id(),
                (
                    MappedFieldWrite(
                        field=PdpField.TITLE_READONLY,
                        platform_address="title",
                        value="Should never be written",
                    ),
                ),
            )

    def test_upload_media_is_append_only_never_primary(self) -> None:
        # Hard constraint 4: pdpd-added media is additive-only and never the primary slot.
        adapter = self.make_adapter()
        pid = self.sample_product_id()
        before = adapter.read_product(pid)
        first = adapter.upload_media(pid, MediaUpload(kind=MediaKind.IMAGE, content_hash="hash-1"))
        second = adapter.upload_media(pid, MediaUpload(kind=MediaKind.IMAGE, content_hash="hash-2"))
        assert isinstance(first, MediaUploadResult)
        assert first.is_primary is False and second.is_primary is False
        assert second.position > first.position > len(before.media)

    # --- public page / theme ---------------------------------------------------------------

    def test_read_public_page(self) -> None:
        adapter = self.make_adapter()
        page = adapter.read_public_page(self.sample_product_url())
        assert isinstance(page, PublicPage)
        assert page.status_code == 200 and page.html
        missing = adapter.read_public_page("https://example.invalid/nope")
        assert missing.status_code == 404

    def test_read_theme_css_is_read_only_signal(self) -> None:
        adapter = self.make_adapter()
        theme = adapter.read_theme_css()
        assert isinstance(theme, ThemeCss)
        assert theme.available is self.expects_theme_css()
        if theme.available:
            assert theme.stylesheets

    # --- reports ---------------------------------------------------------------------------

    def test_read_reports_declares_supplied_kpis(self) -> None:
        adapter = self.make_adapter()
        result = adapter.read_reports((self.present_sku(),), ReportWindow.DAYS_90)
        assert isinstance(result, ReportResult)
        assert result.window is ReportWindow.DAYS_90
        assert result.supplied_kpis
        assert result.supplied_kpis <= adapter.capabilities().kpi_set
        assert any(row.sku == self.present_sku() for row in result.rows)
        # A read that returned rows names its source report — the provenance every ingested
        # observation records (spec 03 §6). Absent only when the platform served no report.
        assert result.report_id is not None

    # --- rule resolution -------------------------------------------------------------------

    def test_resolve_rule_returns_matches(self) -> None:
        adapter = self.make_adapter()
        resolution = adapter.resolve_rule(self.rule_with_matches())
        assert isinstance(resolution, RuleResolution)
        assert resolution.matched_product_ids
        # Every matched id is a real product this adapter can read.
        first = resolution.matched_product_ids[0]
        assert adapter.read_product(first).platform_product_id == first

    # --- webhooks --------------------------------------------------------------------------

    def test_webhooks_subscribe_verify_handle(self) -> None:
        import json

        adapter = self.make_adapter()
        channel = adapter.webhooks()
        subscription = channel.subscribe(WebhookTopic.PRODUCT_UPDATE)
        assert subscription.topic is WebhookTopic.PRODUCT_UPDATE
        payload = json.dumps(
            {"topic": "product.update", "product_id": self.sample_product_id()}
        ).encode("utf-8")
        signature = self.sign_webhook(adapter, payload)
        assert channel.verify(payload, signature) is True
        event = channel.handle(payload, signature)
        assert isinstance(event, WebhookEvent)
        assert event.platform_product_id == self.sample_product_id()

    def test_webhooks_reject_tampered_delivery(self) -> None:
        import json

        adapter = self.make_adapter()
        channel = adapter.webhooks()
        payload = json.dumps({"topic": "product.update", "product_id": "x"}).encode("utf-8")
        assert channel.verify(payload, "not-a-valid-signature") is False
        with pytest.raises(WebhookVerificationError):
            channel.handle(payload, "not-a-valid-signature")

    # --- the rate-budget seam --------------------------------------------------------------

    def test_rate_budget_is_enforced_on_every_call(self) -> None:
        # spec 04 §1: every adapter call passes through a per-store budget. A zero budget
        # blocks the first platform call — proving the seam is structural, not optional.
        adapter = self.make_adapter(FixedRateBudget(0))
        with pytest.raises(RateBudgetExceeded):
            adapter.read_product(self.sample_product_id())

    def test_rate_budget_depletes_across_calls(self) -> None:
        budget = FixedRateBudget(1)
        adapter = self.make_adapter(budget)
        adapter.list_catalog(None)  # spends the single unit
        with pytest.raises(RateBudgetExceeded):
            adapter.list_catalog(None)
