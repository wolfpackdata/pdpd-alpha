"""The synthetic Shopify fixture store — shape, scale, pathologies, and drift (spec 09 §2)."""

from __future__ import annotations

import json

import pytest

from pdpd.adapters.shopify.api_version import SHOPIFY_API_VERSION
from pdpd.adapters.shopify.fixtures.generate import build_fixture, fixture_path

pytestmark = pytest.mark.unit


def test_committed_fixture_matches_generator() -> None:
    # Drift guard: the recorded JSON must equal the recipe's output, so a shape change can
    # never land in the loader without the committed fixture being regenerated.
    on_disk = json.loads(fixture_path().read_text(encoding="utf-8"))
    assert on_disk == build_fixture()


def test_fixture_pins_the_api_version() -> None:
    assert build_fixture()["api_version"] == SHOPIFY_API_VERSION == "2026-07"


def test_scale_is_about_forty_skus() -> None:
    fixture = build_fixture()
    products = fixture["products"]
    skus = [e["node"]["sku"] for p in products for e in p["variants"]["edges"]]
    assert len(products) == 34
    assert len(skus) == 40
    assert len(set(skus)) == 40  # unique


def test_two_template_variants_present() -> None:
    suffixes = {p["templateSuffix"] for p in build_fixture()["products"]}
    assert None in suffixes
    assert "pagefly" in suffixes
    assert len(suffixes) == 2  # exactly two template variants (spec 09 §2)


def test_taxonomy_is_rich() -> None:
    products = build_fixture()["products"]
    assert len({p["productType"] for p in products}) >= 5
    assert len({p["vendor"] for p in products}) >= 5


def test_pathologies_present() -> None:
    products = build_fixture()["products"]
    # No-tag products → the size-fallback bucket case.
    assert any(not p["tags"] for p in products)
    # An unpublished product → onlineStoreUrl null.
    assert any(p["onlineStoreUrl"] is None for p in products)
    # A product with no discoverable metafields.
    assert any(not p["metafields"]["edges"] for p in products)


def test_collection_membership_is_present_and_shaped() -> None:
    """Issue #80: the fixture surfaces per-product collection membership.

    Three realities a bucket-derivation test needs off one recorded store: a product in several
    collections, a collection that splits the catalog along a natural break, and products in no
    collection at all (the size-fallback pathology).
    """
    products = build_fixture()["products"]

    def titles(p: dict) -> list[str]:
        return [e["node"]["title"] for e in p["collections"]["edges"]]

    # A product in several collections (the multi-collection case).
    assert any(len(titles(p)) >= 2 for p in products), "no multi-collection product"
    # Products in no collection at all (the no-taxonomy pathology, mirroring no-tag products).
    assert any(not titles(p) for p in products), "no product left out of all collections"
    # A department collection that splits the catalog along a natural break — more than one product,
    # and not the whole catalog (so it is genuinely a break).
    from collections import Counter

    membership: Counter[str] = Counter()
    for p in products:
        for title in titles(p):
            membership[title] += 1
    braking = membership["Braking"]
    assert 1 < braking < len(products), "Braking is not a splitting collection"
    # A smart collection carries a rule set; a manual one does not — the honest basis for the
    # dynamic-membership capability being declarable.
    rule_sets = {
        e["node"]["title"]: e["node"]["ruleSet"]
        for p in products
        for e in p["collections"]["edges"]
    }
    assert rule_sets.get("Sale") is not None, "the smart collection should carry a rule set"
    assert rule_sets.get("Braking") is None, "a manual collection carries no rule set"


def test_raw_shapes_follow_graphql_admin() -> None:
    p = build_fixture()["products"][0]
    assert p["id"].startswith("gid://shopify/Product/")
    variant = p["variants"]["edges"][0]["node"]
    assert variant["id"].startswith("gid://shopify/ProductVariant/")
    assert "sku" in variant and "barcode" in variant  # barcode is the normalized UPC source
    assert isinstance(p["seo"], dict) and "description" in p["seo"]
    media = p["media"]["edges"][0]["node"]
    assert media["mediaContentType"] == "IMAGE"
    assert media["image"]["url"]


def test_ninety_day_report_is_the_connection_proof() -> None:
    reports = build_fixture()["reports"]
    assert "90d" in reports
    a_row = next(iter(reports["90d"].values()))
    assert a_row["revenue"]["currencyCode"] == "USD"
    assert "units" in a_row
