"""Pure, Postgres-free tests for the catalog-dimensions computation (spec 01 §2.4).

The taxonomy enumeration and bucket derivation are deterministic code (spec 05 §1 keeps bucket
derivation out of the model), so their shape is testable without a database or a model call.
"""

from __future__ import annotations

import pytest

from pdpd.catalog.css import variant_signature
from pdpd.catalog.dimensions import ProposedBucket, compute_dimensions
from pdpd.catalog.scan import ProductFacts, normalize_template_signal
from pdpd.catalog.templates import TemplateVariant

pytestmark = pytest.mark.unit


def _facts() -> tuple[ProductFacts, ...]:
    return (
        ProductFacts(
            platform_product_id="p1",
            template_ref="default",
            tags=("brakes", "ceramic"),
            product_type="Brake Pads",
            vendor="Bosch",
            url="https://shop.example.com/products/bosch-pads",
            pdp_count=2,  # a two-variant product weighs 2
        ),
        ProductFacts(
            platform_product_id="p2",
            template_ref="pagefly",
            tags=("brakes",),
            product_type="Brake Rotors",
            vendor="Brembo",
            url="https://shop.example.com/products/brembo-rotors",
            pdp_count=1,
        ),
        ProductFacts(
            platform_product_id="p3",
            template_ref="default",
            tags=(),
            product_type="Oil Filters",
            vendor="Fram",
            url=None,  # unpublished — contributes no URL bucket
            pdp_count=1,
        ),
    )


def test_taxonomy_enumerates_native_fields_only() -> None:
    data = compute_dimensions(
        _facts(), (TemplateVariant("default", 3), TemplateVariant("pagefly", 1))
    )
    tax = data.taxonomy
    assert tax["tags"] == ["brakes", "ceramic"]
    assert tax["product_types"] == ["Brake Pads", "Brake Rotors", "Oil Filters"]
    assert tax["vendors"] == ["Bosch", "Brembo", "Fram"]
    # These facts carry no collection membership, so the enumerated list is empty — a measured
    # absence, not a fabricated one (a platform that surfaces none, or products in no collection).
    assert tax["collections"] == []


def test_taxonomy_enumerates_collections_when_products_carry_them() -> None:
    """Issue #80: catalog_dimensions.taxonomy['collections'] is enumerated from the scan.

    **Counterfactual:** revert ``compute_dimensions`` to the hard-coded ``collections: []`` and this
    fails — the taxonomy no longer carries the membership the adapter surfaced.
    """
    facts = (
        ProductFacts(
            platform_product_id="p1",
            template_ref="default",
            tags=(),
            product_type="Brake Pads",
            vendor="Bosch",
            url=None,
            pdp_count=1,
            collections=("Braking", "Sale"),
        ),
        ProductFacts(
            platform_product_id="p2",
            template_ref="default",
            tags=(),
            product_type="Oil Filters",
            vendor="Fram",
            url=None,
            pdp_count=1,
            collections=("Braking",),  # shared department → de-duplicated in the enumeration
        ),
    )
    tax = compute_dimensions(facts, (TemplateVariant("default", 2),)).taxonomy
    assert tax["collections"] == ["Braking", "Sale"]  # sorted, de-duplicated


def test_buckets_are_weighted_by_pdp_count_and_ordered() -> None:
    data = compute_dimensions(_facts(), (TemplateVariant("default", 3),))
    buckets = data.proposed_buckets
    # brand → tag → URL, each group sorted; sizes weighted by pdp_count.
    assert ProposedBucket("brand", "Bosch", 2) in buckets
    assert ProposedBucket("tag", "brakes", 3) in buckets  # 2 (p1) + 1 (p2)
    assert ProposedBucket("tag", "ceramic", 2) in buckets
    # The unpublished product (url None) is excluded from URL buckets; the two published ones
    # share the "/products/" structure → one URL bucket sized 3.
    assert ProposedBucket("url", "/products/", 3) in buckets
    kinds = [b.kind for b in buckets]
    assert kinds == sorted(kinds, key=["brand", "tag", "url"].index)


def test_template_inventory_carries_through() -> None:
    variants = (TemplateVariant("default", 3), TemplateVariant("pagefly", 1))
    data = compute_dimensions(_facts(), variants)
    assert data.template_inventory == [
        {"template_ref": "default", "pdp_count": 3},
        {"template_ref": "pagefly", "pdp_count": 1},
    ]


def test_normalize_template_signal_defaults_null() -> None:
    assert normalize_template_signal(None) == "default"
    assert normalize_template_signal("") == "default"
    assert normalize_template_signal("  ") == "default"
    assert normalize_template_signal("pagefly") == "pagefly"


def test_variant_signature_is_whitespace_insensitive() -> None:
    a = variant_signature((".x { color: red; }",))
    b = variant_signature(("  .x   {   color:   red;   }  ",))
    assert a == b  # cosmetic whitespace differences collapse to one signature
    c = variant_signature((".x { color: blue; }",))
    assert a != c  # a real rule change shifts it
