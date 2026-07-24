"""The conformance suite bound to the mock Shopify adapter (spec 04 §1-2).

Everything asserted here lives in :class:`~tests.conformance.base.AdapterConformanceSuite`;
this file only supplies *how to build the Shopify adapter* and a few known-good fixture
values. When M9 adds BigCommerce, its conformance file is this one with a different
``make_adapter`` and probes — the suite itself does not change.

Marked ``unit``: the mock needs no Postgres and no network, so conformance runs in the fast,
cluster-free subset (a deliberate call — real-sandbox conformance is the nightly integration
job, spec 09 §1/§6).
"""

from __future__ import annotations

import pytest

from conformance.base import AdapterConformanceSuite
from pdpd.adapters.interface import PlatformAdapter
from pdpd.adapters.normalized import MappedFieldWrite, PdpField, PredicateKind, RulePredicate
from pdpd.adapters.rate_budget import RateBudget
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.adapter import MockShopifyAdapter as _MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.adapters.shopify.transport import MockShopifyTransport

pytestmark = pytest.mark.unit

_SAMPLE_PRODUCT_ID = "gid://shopify/Product/1000"


class TestMockShopifyConformance(AdapterConformanceSuite):
    """The mock Shopify adapter must satisfy the full interface contract."""

    def make_adapter(self, budget: RateBudget | None = None) -> PlatformAdapter:
        # Fresh transport per adapter → writes in one test never leak into another.
        return MockShopifyAdapter(budget, transport=MockShopifyTransport())

    def store_account_email(self) -> str:
        return STORE_ACCOUNT_EMAIL

    def sample_product_id(self) -> str:
        return _SAMPLE_PRODUCT_ID

    def sample_product_url(self) -> str:
        product = self.make_adapter().read_product(_SAMPLE_PRODUCT_ID)
        assert product.identifiers.url is not None
        return product.identifiers.url

    def writable_mapping(self) -> MappedFieldWrite:
        return MappedFieldWrite(
            field=PdpField.DESCRIPTION,
            platform_address="descriptionHtml",
            value="<p>Conformance-written description.</p>",
        )

    def present_sku(self) -> str:
        return "FP-001-0"

    def rule_with_matches(self) -> RulePredicate:
        return RulePredicate(kind=PredicateKind.BRAND, value="Bosch")

    def sign_webhook(self, adapter: PlatformAdapter, payload: bytes) -> str:
        assert isinstance(adapter, _MockShopifyAdapter)
        return adapter.transport.sign(payload)

    def expects_dynamic_collections(self) -> bool:
        # Shopify has smart collections — the one platform with server-side dynamic membership.
        return True

    def multi_collection_product_id(self) -> str:
        # Fixture product 8 is in three collections (Electrical, New Arrivals, Sale) — issue #80.
        return "gid://shopify/Product/1008"
