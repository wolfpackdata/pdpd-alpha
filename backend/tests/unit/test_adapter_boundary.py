"""The architectural boundary: nothing outside an adapter touches a platform API.

ADR 0001 / spec 04 §1 make this the load-bearing structural claim of the whole design, and
it was specced to be *greppable*. This test is that grep, enforced: raw platform-API
markers — a myshopify domain, a GraphQL Admin endpoint, an admin/api path — may appear only
under ``pdpd/adapters/``. If a future unit reaches a platform API from a service, a router, or
a job, this fails and names the file.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import pdpd

pytestmark = pytest.mark.unit

# Substrings that mean "raw platform API access". Kept small and unambiguous. Both platforms are
# covered (ADR 0001 / spec 04 §1): a Shopify marker (a myshopify domain, a GraphQL Admin endpoint,
# an admin/api path) and a BigCommerce marker (a mybigcommerce control-plane host, the v3 REST
# endpoint) — so a future unit that reaches *either* platform API from a service, router, or job
# fails this and is named. The "exercised" test below proves each marker genuinely exists under
# ``pdpd/adapters/``, so neither half can rot into a vacuous pass.
_PLATFORM_API_MARKERS = (
    "myshopify.com",
    "graphql.json",
    "/admin/api/",
    "mybigcommerce.com",
    "api.bigcommerce.com",
)

_PKG_ROOT = Path(pdpd.__file__).resolve().parent
_ADAPTERS_ROOT = _PKG_ROOT / "adapters"


def _source_files() -> list[Path]:
    return [p for p in _PKG_ROOT.rglob("*.py") if "__pycache__" not in p.parts]


def test_platform_api_markers_only_under_adapters() -> None:
    offenders: dict[str, list[str]] = {}
    for path in _source_files():
        if _ADAPTERS_ROOT in path.parents or path == _ADAPTERS_ROOT:
            continue  # adapters are the one place allowed to speak platform
        text = path.read_text(encoding="utf-8")
        hits = [marker for marker in _PLATFORM_API_MARKERS if marker in text]
        if hits:
            offenders[str(path.relative_to(_PKG_ROOT))] = hits
    assert not offenders, (
        "platform API access leaked outside pdpd/adapters/ — "
        f"nothing outside an adapter may touch a platform API: {offenders}"
    )


def test_the_boundary_is_actually_exercised() -> None:
    # Guard against a vacuous pass: **every** marker must genuinely exist somewhere under adapters,
    # otherwise the test above would pass even if the grep were broken or a platform's real API
    # markers never landed. Requiring all of them (not any) keeps both platforms' halves honest.
    adapter_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in _ADAPTERS_ROOT.rglob("*.py")
        if "__pycache__" not in path.parts
    )
    missing = [marker for marker in _PLATFORM_API_MARKERS if marker not in adapter_text]
    assert not missing, (
        f"expected these platform-API markers to exist under pdpd/adapters/: {missing}"
    )
