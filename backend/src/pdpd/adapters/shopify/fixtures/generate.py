"""Generator for the synthetic Shopify fixture store (spec 09 §2, issue #22).

The committed ``store_2026-07.json`` next to this file is the *recorded fixture* the mock
adapter loads; this module is the deterministic recipe that produced it. Keeping both — recipe
and recorded output — means the fixture is reviewable as data while ``test_shopify_fixtures``
asserts the two never drift.

Design goals from spec 09 §2 ("synthetic catalogs with controlled shape"):
  * ~40 SKUs (variants) across a smaller set of products, so multi-variant products exist.
  * **2 template variants** (``templateSuffix``): default (``null``) and ``"pagefly"`` — the
    clustering / CSS-consistency signal.
  * **Taxonomy-rich:** many product types, vendors/brands, and tag sets — bucket-derivation
    fodder.
  * **Deliberate pathologies:** products with no tags (the size-fallback bucket), an
    unpublished product (``onlineStoreUrl`` null), and a product with no metafields.

Every shape follows the pinned Shopify GraphQL Admin API version (``2026-07``): ``gid://``
ids, ``Money`` decimal strings, connection ``edges``/``node`` wrappers, ``seo``/``media``/
``variants``/``metafields`` sub-objects. The generator is pure and deterministic — no
randomness, no clock, no network — so regenerating yields byte-identical JSON.
"""

from __future__ import annotations

import json
from pathlib import Path

from pdpd.adapters.shopify.api_version import SHOPIFY_API_VERSION

FIXTURE_FILENAME = "store_2026-07.json"
SHOP_DOMAIN = "fixture-parts.myshopify.com"
STOREFRONT_HOST = "fixture-parts.example.com"
STOREFRONT_BASE = f"https://{STOREFRONT_HOST}"
#: The store-account email connect flows authenticate as (the identity-check target).
STORE_ACCOUNT_EMAIL = "owner@fixture-parts.example.com"

# (product_type, vendor, [tags]) — the taxonomy spine. Order is stable.
_CATEGORIES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("Brake Pads", "Bosch", ("brakes", "ceramic")),
    ("Brake Rotors", "Brembo", ("brakes", "rotor")),
    ("Oil Filters", "Fram", ("filters", "oil", "maintenance")),
    ("Air Filters", "K&N", ("filters", "air", "performance")),
    ("Spark Plugs", "NGK", ("ignition", "spark-plug")),
    ("Batteries", "Optima", ("electrical", "battery")),
    ("Wiper Blades", "Rain-X", ("exterior", "wipers")),
    ("Shock Absorbers", "Bilstein", ("suspension", "ride")),
    ("Alternators", "Denso", ("electrical", "charging")),
    ("Radiators", "Spectra", ("cooling", "radiator")),
)

# Product indices (0-based over the generated product list) singled out as pathologies.
_NO_TAG_PRODUCTS = frozenset({7, 19})  # size-fallback bucket: no taxonomy to cluster on
_UNPUBLISHED_PRODUCTS = frozenset({12})  # onlineStoreUrl null — not on the storefront
_NO_METAFIELD_PRODUCTS = frozenset({3, 12, 19})  # nothing discoverable to offer
_TWO_VARIANT_PRODUCTS = frozenset({1, 5, 9, 14, 22, 27})  # multi-variant → SKUs > products

# --- collection membership (issue #80) -------------------------------------------------------
# Shopify products belong to collections; on Shopify a collection is *the* natural break a
# merchant thinks in (spec 01 §2.4, §12.5). The fixture models three realities of a real store:
#
#   * **Department collections** — a manual collection per department, keyed off the category
#     spine, so a well-formed selection splits cleanly along a natural break (``_DEPARTMENTS``).
#   * **Cross-cutting curated collections** — ``Sale`` and ``New Arrivals`` cut across departments,
#     so some products are members of *several* collections (a multi-collection product, e.g.
#     product 8, lands in three). ``Sale`` is a **smart collection** (rule-based, server-side
#     dynamic membership — the capability only Shopify declares, ADR 0003); the rest are manual.
#   * **Products in no collection** — the same no-taxonomy pathology as ``_NO_TAG_PRODUCTS``:
#     products 7 and 19 are in nothing, so a selection that includes them has no full-coverage
#     collection dimension and derivation must fall through to another break. That the fixture has
#     both covered and uncovered products is what lets bucket derivation be exercised in *both*
#     directions off one recorded store.
_DEPARTMENTS: dict[int, str] = {
    0: "Braking",
    1: "Braking",
    2: "Filters & Fluids",
    3: "Filters & Fluids",
    4: "Ignition",
    5: "Electrical",
    6: "Exterior",
    7: "Suspension",
    8: "Electrical",
    9: "Cooling",
}
#: Products in no collection at all — the size-fallback pathology, mirroring ``_NO_TAG_PRODUCTS``.
_NO_COLLECTION_PRODUCTS = frozenset({7, 19})
#: The smart (rule-based, server-side dynamic) collection and its manual cross-cutting sibling.
#: Deliberately disjoint from products 0-3 so a whole-catalog selection of *those four* still
#: splits purely by department (their primary collection is unaffected by a cross-cutting one).
_SALE_PRODUCTS = frozenset({4, 8, 10, 14, 20, 26, 30})  # smart collection "Sale"
_NEW_ARRIVAL_PRODUCTS = frozenset({5, 8, 16, 22})  # manual "New Arrivals" — product 8 ∈ 3 sets
#: Collections that are smart (server-side dynamic membership) rather than manual — the honest
#: basis for ``capabilities().dynamic_collection_membership`` being ``True`` on Shopify.
_SMART_COLLECTIONS = frozenset({"Sale"})

#: Every collection title, in a stable order — the source of a **deterministic** collection id
#: (its index here). ``hash()`` must never be used: the generator has to regenerate byte-identical
#: JSON, and Python string hashing is randomized per process.
_ALL_COLLECTION_TITLES: tuple[str, ...] = (
    "Braking",
    "Cooling",
    "Electrical",
    "Exterior",
    "Filters & Fluids",
    "Ignition",
    "New Arrivals",
    "Sale",
    "Suspension",
)


def _handle(title: str) -> str:
    return title.lower().replace(" ", "-").replace("&", "and").replace("/", "-")


def _collection_gid(title: str) -> str:
    return f"gid://shopify/Collection/{6000 + _ALL_COLLECTION_TITLES.index(title)}"


def _product_collection_titles(product_idx: int) -> list[str]:
    """The collection titles product ``product_idx`` is a member of (sorted, deterministic)."""
    if product_idx in _NO_COLLECTION_PRODUCTS:
        return []
    titles: set[str] = set()
    department = _DEPARTMENTS.get(product_idx % len(_CATEGORIES))
    if department is not None:
        titles.add(department)
    if product_idx in _SALE_PRODUCTS:
        titles.add("Sale")
    if product_idx in _NEW_ARRIVAL_PRODUCTS:
        titles.add("New Arrivals")
    return sorted(titles)


def _collection_edges(product_idx: int) -> list[dict]:
    """The raw Shopify ``collections`` connection edges for a product (GraphQL Admin shape)."""
    return [
        {
            "node": {
                "id": _collection_gid(title),
                "title": title,
                "handle": _handle(title),
                # A smart collection carries a ``ruleSet``; a manual one has ``null`` — the raw
                # signal a real adapter would read to know membership is server-side dynamic.
                "ruleSet": {"appliedDisjunctively": False} if title in _SMART_COLLECTIONS else None,
            }
        }
        for title in _product_collection_titles(product_idx)
    ]


def _money(amount: float) -> dict[str, str]:
    return {"amount": f"{amount:.2f}", "currencyCode": "USD"}


def _variant_node(product_idx: int, variant_idx: int, base_price: float) -> dict:
    n = product_idx * 10 + variant_idx
    sku = f"FP-{product_idx:03d}-{variant_idx}"
    barcode = f"0{700000000000 + n}"  # UPC-A-ish 13-digit numeric string
    price = round(base_price + variant_idx * 5.0, 2)
    return {
        "id": f"gid://shopify/ProductVariant/{2000 + n}",
        "sku": sku,
        "barcode": barcode,
        "price": _money(price)["amount"],
        "compareAtPrice": _money(price + 10.0)["amount"] if variant_idx == 0 else None,
        "title": "Default Title" if variant_idx == 0 else f"Variant {variant_idx + 1}",
        "position": variant_idx + 1,
        "inventoryQuantity": 50 - n % 40,
        "selectedOptions": [
            {
                "name": "Title",
                "value": "Default Title" if variant_idx == 0 else f"V{variant_idx + 1}",
            }
        ],
    }


def _media_edges(product_idx: int, count: int) -> list[dict]:
    edges = []
    for i in range(count):
        mid = product_idx * 10 + i
        edges.append(
            {
                "node": {
                    "id": f"gid://shopify/MediaImage/{3000 + mid}",
                    "mediaContentType": "IMAGE",
                    "image": {
                        "url": f"{STOREFRONT_BASE}/cdn/shop/products/p{product_idx:03d}_{i}.jpg",
                        "altText": f"Product {product_idx} image {i + 1}",
                    },
                }
            }
        )
    return edges


def _metafield_edges(product_idx: int) -> list[dict]:
    if product_idx in _NO_METAFIELD_PRODUCTS:
        return []
    base = product_idx * 10
    fields = [
        ("specs", "material", "Ceramic composite", "single_line_text_field"),
        ("specs", "warranty_months", "24", "number_integer"),
        ("custom", "long_description", "<p>Extended copy.</p>", "multi_line_text_field"),
    ]
    edges = []
    for i, (ns, key, value, mtype) in enumerate(fields):
        edges.append(
            {
                "node": {
                    "id": f"gid://shopify/Metafield/{4000 + base + i}",
                    "namespace": ns,
                    "key": key,
                    "value": value,
                    "type": mtype,
                    "ownerType": "PRODUCT",
                }
            }
        )
    return edges


def _product_node(product_idx: int) -> dict:
    product_type, vendor, tags = _CATEGORIES[product_idx % len(_CATEGORIES)]
    unit = product_idx // len(_CATEGORIES) + 1
    title = f"{vendor} {product_type} {unit:02d}"
    handle = title.lower().replace(" ", "-").replace("&", "and").replace("/", "-")
    template_suffix = "pagefly" if product_idx % 2 == 0 else None
    published = product_idx not in _UNPUBLISHED_PRODUCTS
    online_url = f"{STOREFRONT_BASE}/products/{handle}" if published else None
    effective_tags: tuple[str, ...] = () if product_idx in _NO_TAG_PRODUCTS else tags

    description_html = (
        f"<p>The {title} fits a wide range of vehicles.</p>"
        f"<ul><li>OEM-grade {product_type.lower()}</li>"
        f"<li>Backed by {vendor}</li></ul>"
    )
    n_variants = 2 if product_idx in _TWO_VARIANT_PRODUCTS else 1
    base_price = 19.99 + (product_idx % len(_CATEGORIES)) * 8.0

    n_media = 3 if product_idx % 3 == 0 else (2 if product_idx % 3 == 1 else 1)

    return {
        "id": f"gid://shopify/Product/{1000 + product_idx}",
        "title": title,
        "handle": handle,
        "description": f"The {title} fits many vehicles. OEM-grade {product_type.lower()}.",
        "descriptionHtml": description_html,
        "productType": product_type,
        "vendor": vendor,
        "tags": list(effective_tags),
        "status": "ACTIVE" if published else "DRAFT",
        "templateSuffix": template_suffix,
        "onlineStoreUrl": online_url,
        "seo": {
            "title": f"{title} | Fixture Auto Parts",
            "description": f"Buy the {title} — genuine {vendor} quality.",
        },
        "featuredMedia": {"id": f"gid://shopify/MediaImage/{3000 + product_idx * 10}"}
        if n_media
        else None,
        "media": {"edges": _media_edges(product_idx, n_media)},
        "variants": {
            "edges": [
                {"node": _variant_node(product_idx, v, base_price)} for v in range(n_variants)
            ]
        },
        "metafields": {"edges": _metafield_edges(product_idx)},
        "collections": {"edges": _collection_edges(product_idx)},
    }


def _metafield_definitions() -> list[dict]:
    # The discovery surface (ADR 0003) — offered in the mapping picker, not read into use.
    return [
        {
            "ownerType": "PRODUCT",
            "namespace": "specs",
            "key": "material",
            "name": "Material",
            "type": {"name": "single_line_text_field"},
            "description": "Primary construction material.",
        },
        {
            "ownerType": "PRODUCT",
            "namespace": "specs",
            "key": "warranty_months",
            "name": "Warranty (months)",
            "type": {"name": "number_integer"},
            "description": "Manufacturer warranty length.",
        },
        {
            "ownerType": "PRODUCT",
            "namespace": "custom",
            "key": "long_description",
            "name": "Long description",
            "type": {"name": "multi_line_text_field"},
            "description": "Extended manufacturer copy candidate for the description field.",
        },
    ]


def _reports(products: list[dict]) -> dict:
    """Per-window, per-SKU report rows. The 90-day revenue-by-SKU set is the connection proof.

    A few SKUs are deliberately absent from the sold windows (no trailing sales) so the
    "tracked = sold in window" population logic (spec 03 §6) has negatives to exercise.
    """
    windows = {"30d": 1.0, "90d": 3.2, "365d": 12.5}
    skus: list[tuple[str, float]] = []
    for p in products:
        for edge in p["variants"]["edges"]:
            v = edge["node"]
            skus.append((v["sku"], float(v["price"])))

    report: dict[str, dict] = {}
    for window, mult in windows.items():
        rows: dict[str, dict] = {}
        for i, (sku, price) in enumerate(skus):
            if window in ("30d", "90d") and i % 9 == 0:
                continue  # no recent sales for this SKU — a negative for the tracked-window logic
            units = int((i % 7 + 1) * mult)
            revenue = round(units * price, 2)
            sessions = units * 11 + 20
            conversion = round(units / sessions, 4) if sessions else 0.0
            rows[sku] = {
                "revenue": {"amount": f"{revenue:.2f}", "currencyCode": "USD"},
                "units": units,
                "sessions": sessions,
                "conversionRate": conversion,
            }
        report[window] = rows
    return report


def _theme_stylesheets() -> list[str]:
    return [
        "/* fixture theme base.css */\n"
        ".product { font-family: system-ui, sans-serif; }\n"
        ".product__title { font-size: 1.5rem; font-weight: 600; }\n"
        ".product__description { line-height: 1.6; color: #222; }\n",
        "/* fixture theme components.css */\n"
        ".pdp-gallery img { max-width: 100%; }\n"
        ".pdp-bullets li { margin: 0.25rem 0; }\n",
    ]


def build_fixture(n_products: int = 34) -> dict:
    """Build the full fixture store dict (deterministic)."""
    products = [_product_node(i) for i in range(n_products)]
    return {
        "api_version": SHOPIFY_API_VERSION,
        "shop": {
            "myshopifyDomain": SHOP_DOMAIN,
            "name": "Fixture Auto Parts",
            "email": STORE_ACCOUNT_EMAIL,
            "primaryDomain": {"url": STOREFRONT_BASE, "host": STOREFRONT_HOST},
        },
        "metafieldDefinitions": _metafield_definitions(),
        "products": products,
        "themeStylesheets": _theme_stylesheets(),
        "reports": _reports(products),
    }


def fixture_path() -> Path:
    return Path(__file__).with_name(FIXTURE_FILENAME)


def write_fixture() -> Path:
    """Regenerate the committed fixture JSON. Run when a shape or the pinned version changes."""
    path = fixture_path()
    data = build_fixture()
    path.write_text(json.dumps(data, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return path


if __name__ == "__main__":
    written = write_fixture()
    fixture = build_fixture()
    n_skus = sum(len(p["variants"]["edges"]) for p in fixture["products"])
    print(f"wrote {written} — {len(fixture['products'])} products, {n_skus} SKUs")
