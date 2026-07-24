"""Build-time verification of the second write authorization's scope list (issue #88, spec 04 §49).

The security story pdpd sells is that the write authorization is *scoped* — limited to the
designated write surfaces — and **never** carries a theme-write scope, on any platform, ever.
Both halves are proved here at build time, against every platform the registry can actually
connect, so the guarantee is structural: a future edit that requests a broader surface, or slips
a theme scope into an adapter's designated list, fails this file rather than passing review.

Postgres-free by construction — the requested scope list is a classmethod that consults no
platform API, which is exactly why it can be asserted without a live connection.
"""

from __future__ import annotations

import pytest

from pdpd.adapters.bigcommerce.fixtures.generate import (
    STORE_ACCOUNT_EMAIL as BIGCOMMERCE_STORE_EMAIL,
)
from pdpd.adapters.errors import ForbiddenScopeError
from pdpd.adapters.interface import CAPABILITIES
from pdpd.adapters.normalized import ConnectionScope, OAuthGrant
from pdpd.adapters.registry import SUPPORTED_PLATFORMS, build_adapter
from pdpd.adapters.shopify.adapter import SHOPIFY_WRITE_SCOPES
from pdpd.adapters.shopify.fixtures.generate import (
    STORE_ACCOUNT_EMAIL as SHOPIFY_STORE_EMAIL,
)

pytestmark = pytest.mark.unit

#: Each connectable platform's fixture store-account email — the identity ``connect_write`` checks.
#: Kept beside the registry iteration so a platform added to the registry is covered here the day it
#: lands (a platform absent from this map trips a KeyError rather than passing on a wrong identity).
_STORE_EMAIL_BY_PLATFORM = {
    "shopify": SHOPIFY_STORE_EMAIL,
    "bigcommerce": BIGCOMMERCE_STORE_EMAIL,
}


def test_no_adapter_requests_a_theme_scope_on_any_platform() -> None:
    """Hard constraint 3: never a theme scope at the write authorization, on any platform.

    Iterates the *registry* — every platform this build can connect — not a hand-listed set, so a
    new adapter is covered the day it becomes connectable.
    """
    assert SUPPORTED_PLATFORMS, "the registry must expose at least one connectable platform"
    for platform in sorted(SUPPORTED_PLATFORMS):
        adapter = build_adapter(platform)
        requested = adapter.required_write_scopes()
        assert requested, f"{platform}: an adapter must declare the write surfaces it requests"
        for scope in requested:
            assert "theme" not in scope.lower(), f"{platform} requests a theme scope: {scope!r}"
        # The requested list and the declared capability are one source of truth, never two.
        assert tuple(requested) == tuple(adapter.capabilities().write_scopes), platform


def test_shopify_requests_exactly_write_products() -> None:
    """The exact requested scope list for Shopify (spec 04 §2/§49) — asserted to the letter.

    A test that fails if someone adds a scope later: the list is pinned here, so widening the
    write surface is a deliberate, reviewed change to both the adapter and this assertion.
    """
    assert SHOPIFY_WRITE_SCOPES == ("write_products",)
    assert build_adapter("shopify").required_write_scopes() == ("write_products",)


def test_the_interface_has_no_theme_write_capability() -> None:
    """There is a ``read_theme_css`` capability and **no** write counterpart, anywhere.

    The cheapest proof of hard constraint 3 is the absence of the ability itself: pdpd cannot
    request a theme-write scope for a capability it does not have.
    """
    for name in CAPABILITIES:
        lowered = name.lower()
        assert not ("theme" in lowered and "write" in lowered), name
    assert "read_theme_css" in CAPABILITIES  # read-only theme access exists...
    assert "write_theme_css" not in CAPABILITIES  # ...and no write twin ever will


def test_connect_write_refuses_a_theme_write_grant() -> None:
    """A grant carrying a theme-write scope is refused before the platform is touched."""
    for platform in sorted(SUPPORTED_PLATFORMS):
        adapter = build_adapter(platform)
        with pytest.raises(ForbiddenScopeError):
            adapter.connect_write(
                OAuthGrant(
                    scope=ConnectionScope.WRITE,
                    consenting_email=_STORE_EMAIL_BY_PLATFORM[platform],
                    granted_scopes=(*adapter.required_write_scopes(), "write_themes"),
                )
            )


def test_connect_write_refuses_a_scope_outside_the_designated_surfaces() -> None:
    """A grant broader than what pdpd requested is refused — scopes are *limited to* the surfaces.

    This is the non-theme half of the guarantee: even an innocuous extra scope pdpd never asked
    for is rejected, so an over-broad token can never come to rest in the secrets seam.
    """
    for platform in sorted(SUPPORTED_PLATFORMS):
        adapter = build_adapter(platform)
        with pytest.raises(ForbiddenScopeError):
            adapter.connect_write(
                OAuthGrant(
                    scope=ConnectionScope.WRITE,
                    consenting_email=_STORE_EMAIL_BY_PLATFORM[platform],
                    granted_scopes=(*adapter.required_write_scopes(), "write_orders"),
                )
            )


def test_connect_write_accepts_exactly_the_designated_surfaces() -> None:
    """The happy path: a grant that is exactly the designated write scopes is accepted.

    Guards against the refusal becoming vacuous — the checks above must reject *broader* grants
    without also rejecting the correct one.
    """
    for platform in sorted(SUPPORTED_PLATFORMS):
        adapter = build_adapter(platform)
        email = _STORE_EMAIL_BY_PLATFORM[platform]
        grant = adapter.connect_write(
            OAuthGrant(
                scope=ConnectionScope.WRITE,
                consenting_email=email,
                granted_scopes=adapter.required_write_scopes(),
            )
        )
        assert grant.scope is ConnectionScope.WRITE
        assert grant.identity_email == email
