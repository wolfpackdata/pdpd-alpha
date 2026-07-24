"""The mock BigCommerce adapter (spec 04 §3, ADR 0007 — v1.0.0's second platform).

pdpd is local-first: until go-live there are no real platform credentials, so the mock BigCommerce
adapter — the full :class:`~pdpd.adapters.interface.PlatformAdapter` interface over a synthetic,
recorded-shape fixture store — *is* the BigCommerce platform for build and test. Its fixtures follow
the pinned REST v3 Catalog API (:data:`BIGCOMMERCE_API_VERSION`); the translation from those raw
shapes to the normalized model lives in :mod:`pdpd.adapters.bigcommerce.mapping`, and the only
"platform API" surface (the fixture-backed transport) lives in
:mod:`pdpd.adapters.bigcommerce.transport`.

The whole point of this second adapter is the plugin claim (ADR 0001): it implements the *same*
interface the Shopify adapter does and passes the *same* conformance suite, and the machinery above
it (connect → ingest → CSS → edit → judge → publish → read-back → version → revert → metrics → bulk
→ sources) runs against it unchanged.
"""

from __future__ import annotations

from pdpd.adapters.bigcommerce.adapter import MockBigCommerceAdapter
from pdpd.adapters.bigcommerce.api_version import BIGCOMMERCE_API_VERSION
from pdpd.adapters.bigcommerce.transport import MockBigCommerceTransport

__all__ = ["MockBigCommerceAdapter", "MockBigCommerceTransport", "BIGCOMMERCE_API_VERSION"]
