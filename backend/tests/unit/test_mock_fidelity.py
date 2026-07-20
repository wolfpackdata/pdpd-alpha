"""The D-014 mock-fidelity render (issue #41; spec 04 §5; spec 09 §2).

The mock Shopify adapter is the test double for every publish-path behavior, so its
``read_public_page`` has to *render the current fixture state* the way a real storefront would:
a write must show up on the page, template variants must render differently, and the builder /
headless / mangle knobs must produce pages the containment primitive can act on.

These tests pin the *rendering* contract (what HTML comes back); ``test_containment`` pins what
containment *makes of it*. Unit-marked — no Postgres, no network.
"""

from __future__ import annotations

import pytest

from pdpd.adapters.normalized import MappedFieldWrite, PdpField
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.transport import MockShopifyTransport

pytestmark = pytest.mark.unit

_PAGEFLY_GID = "gid://shopify/Product/1000"  # idx 0 → templateSuffix "pagefly"
_DEFAULT_GID = "gid://shopify/Product/1001"  # idx 1 → default variant


def _adapter(**knobs: object) -> MockShopifyAdapter:
    return MockShopifyAdapter(transport=MockShopifyTransport(**knobs))  # type: ignore[arg-type]


def _url(adapter: MockShopifyAdapter, gid: str) -> str:
    url = adapter.read_product(gid).identifiers.url
    assert url is not None
    return url


def _page(adapter: MockShopifyAdapter, gid: str) -> str:
    return adapter.read_public_page(_url(adapter, gid)).html


def test_write_fields_is_visible_on_the_public_page() -> None:
    adapter = _adapter()
    marker = "Freshly-written Zephyr-7 description body"
    adapter.write_fields(
        _DEFAULT_GID,
        (
            MappedFieldWrite(
                field=PdpField.DESCRIPTION,
                platform_address="descriptionHtml",
                value=f"<p>{marker}</p>",
            ),
        ),
    )
    assert marker in _page(adapter, _DEFAULT_GID)


def test_template_variants_render_differently() -> None:
    adapter = _adapter()
    default_html = _page(adapter, _DEFAULT_GID)
    pagefly_html = _page(adapter, _PAGEFLY_GID)
    # The default variant carries no builder signature; the pagefly variant does — yet both
    # still render the product description prose (containment's gate stays satisfiable).
    assert 'name="generator"' not in default_html and "pf-" not in default_html
    assert "PageFly" in pagefly_html and "pf-" in pagefly_html
    # Both variants still render their product's description prose (live fixture state).
    for gid, html in ((_DEFAULT_GID, default_html), (_PAGEFLY_GID, pagefly_html)):
        prose = (adapter.read_product(gid).description_html or "").replace("<p>", "").split("<")[0]
        assert prose and prose in html


def test_builder_page_hides_the_mapped_description_and_shows_signatures() -> None:
    adapter = _adapter(builder_gids={_PAGEFLY_GID})
    product = adapter.read_product(_PAGEFLY_GID)
    html = _page(adapter, _PAGEFLY_GID)
    # Builder owns the body: the mapped descriptionHtml prose is absent from the rendered page.
    description_prose = (product.description_html or "").replace("<p>", "").split("<")[0]
    assert description_prose and description_prose not in html
    # ...while every builder signature the refusal keys on is present.
    assert 'content="PageFly"' in html
    assert "cdn.pagefly.io" in html
    assert 'class="pf-' in html or "pf-section" in html


def test_headless_page_is_a_client_rendered_shell() -> None:
    adapter = _adapter(headless_gids={_DEFAULT_GID})
    product = adapter.read_product(_DEFAULT_GID)
    html = _page(adapter, _DEFAULT_GID)
    assert 'id="__next"' in html
    assert 'type="module"' in html and ".bundle.js" in html
    # No server-rendered product prose.
    description_prose = (product.description_html or "").replace("<p>", "").split("<")[0]
    assert description_prose and description_prose not in html


def test_mangle_strips_lists_and_truncates_written_content() -> None:
    adapter = _adapter(mangle=True)
    adapter.write_fields(
        _DEFAULT_GID,
        (
            MappedFieldWrite(
                field=PdpField.DESCRIPTION,
                platform_address="descriptionHtml",
                value="<p>Intro sentence stays.</p><ul><li>DROPPED-LIST-MARKER</li></ul>",
            ),
        ),
    )
    html = _page(adapter, _DEFAULT_GID)
    assert "DROPPED-LIST-MARKER" not in html  # the list element was stripped
    assert "<li>" not in html


def test_write_isolated_to_the_instance_not_the_committed_fixture() -> None:
    # Two adapters over independent transports — a write on one never leaks to the other.
    a = _adapter()
    b = _adapter()
    a.write_fields(
        _DEFAULT_GID,
        (
            MappedFieldWrite(
                field=PdpField.DESCRIPTION,
                platform_address="descriptionHtml",
                value="<p>Instance-A-only edit ZZ9.</p>",
            ),
        ),
    )
    assert "ZZ9" in _page(a, _DEFAULT_GID)
    assert "ZZ9" not in _page(b, _DEFAULT_GID)
