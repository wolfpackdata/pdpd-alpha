"""The pinned Shopify GraphQL Admin API version.

Every fixture shape and every mapping in this adapter is written against exactly this
version. Pinning is a correctness requirement, not a nicety: Shopify ships quarterly versions
and deprecates old ones, and round-trip fidelity is asserted "per pinned API version"
(spec 09 §4). Bump this deliberately, re-record the fixtures against the new version, and
re-run the round-trip tests — never let it drift implicitly.

Recorded 2026-07-19 from Shopify's public GraphQL Admin API reference
(https://shopify.dev/docs/api/admin-graphql), which served ``2026-07`` as the current
version.
"""

from __future__ import annotations

#: The GraphQL Admin API version this adapter is built against (``YYYY-MM``).
SHOPIFY_API_VERSION = "2026-07"

#: The GraphQL endpoint template for a store, for shape reference (the mock never calls it).
ADMIN_GRAPHQL_ENDPOINT = "https://{shop}.myshopify.com/admin/api/{version}/graphql.json"

__all__ = ["SHOPIFY_API_VERSION", "ADMIN_GRAPHQL_ENDPOINT"]
