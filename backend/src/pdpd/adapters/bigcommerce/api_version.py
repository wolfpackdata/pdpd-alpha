"""The pinned BigCommerce REST API version (ADR 0009, spec 04 §3).

The BigCommerce adapter is written against the **v3** REST Catalog API. As with the Shopify
adapter's GraphQL version pin (:mod:`pdpd.adapters.shopify.api_version`), pinning is a
correctness requirement rather than a nicety: fixture shapes and the raw→normalized mapping are
written against exactly this version, and round-trip fidelity is asserted per pinned version
(spec 09 §4). The mock never calls the network — the endpoint template exists for shape
reference and so the architectural-boundary grep (``tests/unit/test_adapter_boundary.py``) has a
real BigCommerce API marker to find under ``pdpd/adapters/``.

Recorded 2026-07-24 from BigCommerce's public REST API reference
(https://developer.bigcommerce.com/docs/rest-catalog), which serves ``v3`` as the current
catalog API.
"""

from __future__ import annotations

#: The REST Catalog API version this adapter is built against.
BIGCOMMERCE_API_VERSION = "v3"

#: The REST endpoint template for a store, for shape reference (the mock never calls it). The
#: ``store_hash`` addresses one store; the storefront itself serves from a subdomain (ADR 0008),
#: which is a *different* host from this control-plane API host.
CATALOG_REST_ENDPOINT = "https://api.bigcommerce.com/stores/{store_hash}/v3/catalog/products"

__all__ = ["BIGCOMMERCE_API_VERSION", "CATALOG_REST_ENDPOINT"]
