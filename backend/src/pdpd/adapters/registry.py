"""Platform → adapter selection (spec 04 §1, ADR 0001).

The one place a platform name becomes a concrete :class:`~pdpd.adapters.interface.PlatformAdapter`.
Everything above the adapter layer asks for an adapter by platform and branches on the
adapter's declared ``capabilities()`` — never on the platform name (that is the whole point of
ADR 0001). This module is the sole exception: it maps the name to the plugin exactly once.

Until go-live there are **no real platform credentials** — the mock adapter *is* the platform
(standing ruling). So ``build_adapter("shopify")`` returns the fixture-backed
:class:`~pdpd.adapters.shopify.MockShopifyAdapter` and ``build_adapter("bigcommerce")`` returns the
fixture-backed :class:`~pdpd.adapters.bigcommerce.MockBigCommerceAdapter` — v1.0.0's two platforms
(ADR 0007). Both implement the same interface and pass the same conformance suite, which is the
whole measure of ADR 0001's "a platform is a plugin" claim: this registry is the *only* place a
platform name becomes a concrete adapter, and adding the second platform is one line here.
WooCommerce is specced (spec 04 §4) but its adapter lands in a later build; asking for it now is an
explicit, honest :class:`UnsupportedPlatformError`, never a silent wrong-platform fallback.
"""

from __future__ import annotations

from pdpd.adapters.bigcommerce import MockBigCommerceAdapter
from pdpd.adapters.errors import AdapterError
from pdpd.adapters.interface import PlatformAdapter
from pdpd.adapters.rate_budget import RateBudget
from pdpd.adapters.shopify import MockShopifyAdapter

#: Platforms this build can actually connect. A member of the ``platform`` enum absent here is
#: specced-but-not-yet-implemented (spec 04 §4), and is refused honestly at connect time.
SUPPORTED_PLATFORMS: frozenset[str] = frozenset({"shopify", "bigcommerce"})


class UnsupportedPlatformError(AdapterError):
    """A connect flow named a platform whose adapter is not implemented in this build."""


def build_adapter(platform: str, *, budget: RateBudget | None = None) -> PlatformAdapter:
    """Return a fresh adapter for ``platform`` over its (mock) platform surface.

    ``budget`` is the per-store rate budget the workers enforce (spec 04 §1); the interactive
    connect flow leaves it unset (the default unlimited budget), since a single connect is not
    the fan-out the throttle guards.
    """
    if platform == "shopify":
        return MockShopifyAdapter(budget)
    if platform == "bigcommerce":
        return MockBigCommerceAdapter(budget)
    raise UnsupportedPlatformError(
        f"platform {platform!r} is not connectable in this build "
        f"(supported: {sorted(SUPPORTED_PLATFORMS)})"
    )


__all__ = ["SUPPORTED_PLATFORMS", "UnsupportedPlatformError", "build_adapter"]
