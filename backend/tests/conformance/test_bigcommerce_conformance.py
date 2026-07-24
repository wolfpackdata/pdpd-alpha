"""The conformance suite bound to the mock BigCommerce adapter (spec 04 §1/§3).

This file is the Shopify conformance file with a different ``make_adapter`` and probes — the suite
itself (:class:`~tests.conformance.base.AdapterConformanceSuite`) does **not** change. That is the
M9 proof of ADR 0001: a new adapter passes the interface's semantics tests by supplying the small
probe surface, nothing more. Both this and ``test_shopify_conformance`` run in the same suite run,
so "conformance green for Shopify AND BigCommerce in the same run" is a fact the CI asserts.

Marked ``unit``: the mock needs no Postgres and no network, so conformance runs in the fast,
cluster-free subset (real-sandbox conformance is the nightly integration job, spec 09 §1/§6).
"""

from __future__ import annotations

import pytest

from conformance.base import AdapterConformanceSuite
from pdpd.adapters.bigcommerce import MockBigCommerceAdapter
from pdpd.adapters.bigcommerce.adapter import MockBigCommerceAdapter as _MockBigCommerceAdapter
from pdpd.adapters.bigcommerce.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.adapters.bigcommerce.transport import MockBigCommerceTransport
from pdpd.adapters.interface import PlatformAdapter
from pdpd.adapters.normalized import MappedFieldWrite, PdpField, PredicateKind, RulePredicate
from pdpd.adapters.rate_budget import RateBudget

pytestmark = pytest.mark.unit

_SAMPLE_PRODUCT_ID = "1000"


class TestMockBigCommerceConformance(AdapterConformanceSuite):
    """The mock BigCommerce adapter must satisfy the full interface contract."""

    def make_adapter(self, budget: RateBudget | None = None) -> PlatformAdapter:
        # Fresh transport per adapter → writes in one test never leak into another.
        return MockBigCommerceAdapter(budget, transport=MockBigCommerceTransport())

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
            platform_address="description",
            value="<p>Conformance-written description.</p>",
        )

    def present_sku(self) -> str:
        return "BC-001-0"

    def rule_with_matches(self) -> RulePredicate:
        return RulePredicate(kind=PredicateKind.BRAND, value="Bosch")

    def sign_webhook(self, adapter: PlatformAdapter, payload: bytes) -> str:
        assert isinstance(adapter, _MockBigCommerceAdapter)
        return adapter.transport.sign(payload)
