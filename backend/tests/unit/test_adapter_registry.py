"""The platform → adapter registry (spec 04 §1, ADR 0001)."""

from __future__ import annotations

import pytest

from pdpd.adapters.bigcommerce import MockBigCommerceAdapter
from pdpd.adapters.registry import (
    SUPPORTED_PLATFORMS,
    UnsupportedPlatformError,
    build_adapter,
)
from pdpd.adapters.shopify import MockShopifyAdapter

pytestmark = pytest.mark.unit


def test_shopify_resolves_to_the_mock_adapter() -> None:
    adapter = build_adapter("shopify")
    assert isinstance(adapter, MockShopifyAdapter)
    assert "shopify" in SUPPORTED_PLATFORMS


def test_bigcommerce_resolves_to_the_mock_adapter() -> None:
    # M9 (ADR 0007): v1.0.0's second platform is connectable — one line in the registry, and the
    # M1-M8 machinery runs against it unchanged.
    adapter = build_adapter("bigcommerce")
    assert isinstance(adapter, MockBigCommerceAdapter)
    assert "bigcommerce" in SUPPORTED_PLATFORMS


def test_unsupported_platform_is_refused_honestly() -> None:
    # WooCommerce is specced (spec 04 §4) but its adapter lands in a later build (ADR 0007).
    with pytest.raises(UnsupportedPlatformError):
        build_adapter("woocommerce")


def test_a_budget_is_passed_through() -> None:
    from pdpd.adapters.rate_budget import FixedRateBudget

    adapter = build_adapter("shopify", budget=FixedRateBudget(0))
    # The zero budget is wired in: the first platform call is refused (the seam is structural).
    from pdpd.adapters.errors import RateBudgetExceeded

    with pytest.raises(RateBudgetExceeded):
        adapter.list_catalog(None)
