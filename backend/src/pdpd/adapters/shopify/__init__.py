"""The mock Shopify adapter (spec 04 §2, issue #22).

pdpd is local-first: until go-live there are no real platform credentials, so the mock Shopify
adapter — the full :class:`~pdpd.adapters.interface.PlatformAdapter` interface over a
synthetic, recorded-shape fixture store — *is* the Shopify platform for build and test. Its
fixtures follow the pinned GraphQL Admin API version (:data:`SHOPIFY_API_VERSION`); the
translation from those raw shapes to the normalized model lives in
:mod:`pdpd.adapters.shopify.mapping`, and the only "platform API" surface (the fixture-backed
transport) lives in :mod:`pdpd.adapters.shopify.transport`.
"""

from __future__ import annotations

from pdpd.adapters.shopify.adapter import MockShopifyAdapter
from pdpd.adapters.shopify.api_version import SHOPIFY_API_VERSION
from pdpd.adapters.shopify.transport import MockShopifyTransport

__all__ = ["MockShopifyAdapter", "MockShopifyTransport", "SHOPIFY_API_VERSION"]
