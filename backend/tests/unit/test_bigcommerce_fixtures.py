"""The synthetic BigCommerce fixture store — shape, scale, pathologies, and drift (spec 09 §2).

Mirrors ``test_shopify_fixtures`` so both platforms' fixtures are held to the same bar; the shapes
differ because the raw APIs differ (REST v3 resources vs GraphQL nodes), which is the whole reason a
second adapter exists.
"""

from __future__ import annotations

import json

import pytest

from pdpd.adapters.bigcommerce.api_version import BIGCOMMERCE_API_VERSION
from pdpd.adapters.bigcommerce.fixtures.generate import (
    CROSS_APP_METAFIELD_ADDRESS,
    OWN_APP_ID,
    build_fixture,
    fixture_path,
)

pytestmark = pytest.mark.unit


def test_committed_fixture_matches_generator() -> None:
    # Drift guard: the recorded JSON must equal the recipe's output, so a shape change can never
    # land in the loader without the committed fixture being regenerated.
    on_disk = json.loads(fixture_path().read_text(encoding="utf-8"))
    assert on_disk == build_fixture()


def test_fixture_pins_the_api_version() -> None:
    assert build_fixture()["api_version"] == BIGCOMMERCE_API_VERSION == "v3"


def test_scale_is_about_forty_skus() -> None:
    fixture = build_fixture()
    products = fixture["products"]
    skus = [v["sku"] for p in products for v in p["variants"]]
    assert len(products) == 34
    assert len(skus) == 40
    assert len(set(skus)) == 40  # unique


def test_two_template_variants_present() -> None:
    layouts = {p["layout_file"] for p in build_fixture()["products"]}
    assert layouts == {"product.html", "custom-product.html"}  # exactly two (spec 09 §2)


def test_taxonomy_is_rich() -> None:
    products = build_fixture()["products"]
    assert len({p["brand_name"] for p in products}) >= 5
    assert len({tuple(p["category_names"]) for p in products}) >= 5


def test_pathologies_present() -> None:
    products = build_fixture()["products"]
    # No-keyword products → the size-fallback bucket case.
    assert any(not p["search_keywords"] for p in products)
    # An unpublished product → no custom_url (not on the storefront).
    assert any(p["custom_url"] is None for p in products)
    # A product with no discoverable custom fields / metafields.
    assert any(not p["custom_fields"] and not p["metafields"] for p in products)


def test_storefront_serves_from_a_subdomain() -> None:
    # ADR 0008: the storefront is a subdomain, not a subpath — so public-page reads are
    # representative. The control-plane API host (mybigcommerce.com) is a *different* host.
    store = build_fixture()["store"]
    assert store["storefront_host"].count(".") >= 2  # a subdomain, not an apex
    assert store["domain"].endswith(".mybigcommerce.com")
    assert store["storefront_host"] not in store["domain"]


def test_raw_shapes_follow_rest_v3() -> None:
    p = build_fixture()["products"][0]
    assert isinstance(p["id"], int)
    variant = p["variants"][0]
    assert isinstance(variant["id"], int)
    assert "sku" in variant and "upc" in variant  # upc is the normalized UPC source
    assert "page_title" in p and "meta_description" in p  # SEO fields
    image = p["images"][0]
    assert image["url_standard"] and "is_thumbnail" in image and "sort_order" in image


def test_cross_app_metafield_gap_is_present_but_hidden_from_discovery() -> None:
    # ADR 0003: another app's app_only metafield exists in the store but is invisible to our app's
    # discovery — the gap a user-designated field's manual/whitelist fallback covers.
    products = build_fixture()["products"]
    namespace, _, key = CROSS_APP_METAFIELD_ADDRESS.partition(".")
    cross_app = [
        mf
        for p in products
        for mf in p["metafields"]
        if mf["namespace"] == namespace and mf["key"] == key
    ]
    assert len(cross_app) == 1
    mf = cross_app[0]
    assert mf["permission_set"] == "app_only"
    assert mf["owner_client_id"] != OWN_APP_ID  # owned by another app → hidden from us


def test_ninety_day_report_is_the_connection_proof_source() -> None:
    reports = build_fixture()["reports"]
    assert "90d" in reports
    a_row = next(iter(reports["90d"].values()))
    assert a_row["revenue"]["currencyCode"] == "USD"
    assert "units" in a_row
    assert "conversionRate" not in a_row  # BigCommerce reports carry no conversion rate (thinner)
