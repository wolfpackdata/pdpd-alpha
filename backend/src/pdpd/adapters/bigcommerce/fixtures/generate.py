"""Generator for the synthetic BigCommerce fixture store (spec 09 §2, spec 04 §3, ADR 0008).

The committed ``store_v3.json`` next to this file is the *recorded fixture* the mock adapter
loads; this module is the deterministic recipe that produced it — the same recipe/recorded-output
pairing the Shopify fixture uses (:mod:`pdpd.adapters.shopify.fixtures.generate`), so the fixture
is reviewable as data while ``test_bigcommerce_fixtures`` asserts the two never drift.

Design goals (mirroring the Shopify fixture so the conformance suite and the resolver exercise
*the same catalog shape* across both platforms — the point of ADR 0001):
  * ~40 SKUs (variants) across a smaller set of products, so multi-variant products exist.
  * **2 template variants** (``layout_file``): default (``product.html``) and a custom
    (``custom-product.html``) — the clustering / CSS-consistency signal.
  * **Taxonomy-rich:** many categories, brands, and search-keyword sets — bucket-derivation fodder.
  * **Deliberate pathologies:** products with no keywords (the size-fallback bucket), an
    unpublished product (no ``custom_url`` → not on the storefront), and a product with no
    custom fields / no metafields.
  * **The ADR 0003 cross-app metafield gap:** one product carries a metafield behind another app's
    ``app_only`` ``permission_set`` — invisible to discovery, so a user who *designates* it must
    take the narrow manual/whitelist fallback.

Every shape follows the pinned REST **v3** Catalog API (:data:`BIGCOMMERCE_API_VERSION`): integer
integer ``id``s, ``description`` HTML, ``page_title`` / ``meta_description`` SEO fields,
``search_keywords``, ``custom_url``, ``custom_fields``, ``images`` (``url_standard`` /
``is_thumbnail`` / ``sort_order``),
``variants`` (``sku`` / ``upc``), and per-product ``metafields`` carrying ``permission_set``. The
generator is pure and deterministic — no randomness, no clock, no network.

**The storefront serves from a subdomain (ADR 0008).** ``custom_url`` paths resolve against
:data:`STOREFRONT_BASE`, a subdomain host, so public-page reads are representative of a real
BigCommerce storefront rather than a subpath/headless outlier. The BigCommerce control-plane API
host (``*.mybigcommerce.com``) is a *different* host, carried on the ``store`` block.
"""

from __future__ import annotations

import json
from pathlib import Path

from pdpd.adapters.bigcommerce.api_version import BIGCOMMERCE_API_VERSION

FIXTURE_FILENAME = "store_v3.json"
#: The store hash addressing this store on the BigCommerce control-plane API (mybigcommerce.com)
STORE_HASH = "fixture01"
STORE_API_DOMAIN = f"store-{STORE_HASH}.mybigcommerce.com"
#: The storefront subdomain (ADR 0008) — where public pages are actually served, representative of a
#: real BigCommerce build rather than a subpath/headless outlier.
STOREFRONT_HOST = "shop.aicoaching.wolfpackfixture.example"
STOREFRONT_BASE = f"https://{STOREFRONT_HOST}"
#: The store-account email connect flows authenticate as (the identity-check target). BigCommerce's
#: store information exposes this as ``admin_email``.
STORE_ACCOUNT_EMAIL = "owner@aicoaching.wolfpackfixture.example"

# (category, brand, [keywords]) — the taxonomy spine. Deliberately identical to the Shopify
# fixture's spine so the resolver and reports exercise the same catalog across both platforms.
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
_NO_KEYWORD_PRODUCTS = frozenset({7, 19})  # size-fallback bucket: no keywords to cluster on
_UNPUBLISHED_PRODUCTS = frozenset({12})  # no custom_url — not on the storefront
_NO_CUSTOM_FIELD_PRODUCTS = frozenset({3, 12, 19})  # nothing discoverable to offer
_TWO_VARIANT_PRODUCTS = frozenset({1, 5, 9, 14, 22, 27})  # multi-variant → SKUs > products
#: The product carrying another app's private metafield (``app_only``) — the ADR 0003 cross-app gap.
#: Discovery never surfaces it; a user who designates its address takes the manual fallback.
_CROSS_APP_METAFIELD_PRODUCT = 1
#: The address of that cross-app metafield — the designation a manual fallback fires for.
CROSS_APP_METAFIELD_ADDRESS = "partner_specs.torque_nm"
#: The app id the fixture's own connection acts as — metafields owned by any *other* app id and
#: marked ``app_only`` are invisible to discovery (BigCommerce's cross-app visibility rule).
OWN_APP_ID = 100
_OTHER_APP_ID = 999


def _money(amount: float) -> str:
    return f"{amount:.2f}"


def _variant_node(product_idx: int, variant_idx: int, base_price: float) -> dict:
    n = product_idx * 10 + variant_idx
    sku = f"BC-{product_idx:03d}-{variant_idx}"
    upc = f"0{800000000000 + n}"  # UPC-A-ish 13-digit numeric string
    price = round(base_price + variant_idx * 5.0, 2)
    return {
        "id": 2000 + n,
        "product_id": 1000 + product_idx,
        "sku": sku,
        "upc": upc,
        "price": _money(price),
        "inventory_level": 50 - n % 40,
        "option_values": [
            {
                "option_display_name": "Title",
                "label": "Default" if variant_idx == 0 else f"V{variant_idx + 1}",
            }
        ],
    }


def _image_nodes(product_idx: int, count: int) -> list[dict]:
    images = []
    for i in range(count):
        mid = product_idx * 10 + i
        images.append(
            {
                "id": 3000 + mid,
                "product_id": 1000 + product_idx,
                "is_thumbnail": i == 0,
                "sort_order": i,
                "description": f"Product {product_idx} image {i + 1}",
                "url_standard": f"{STOREFRONT_BASE}/product_images/p{product_idx:03d}_{i}.jpg",
            }
        )
    return images


def _custom_field_nodes(product_idx: int) -> list[dict]:
    if product_idx in _NO_CUSTOM_FIELD_PRODUCTS:
        return []
    base = product_idx * 10
    fields = [
        ("Material", "Ceramic composite"),
        ("Warranty (months)", "24"),
    ]
    return [
        {"id": 5000 + base + i, "name": name, "value": value}
        for i, (name, value) in enumerate(fields)
    ]


def _metafield_nodes(product_idx: int) -> list[dict]:
    """Per-product metafields carrying ``permission_set`` (REST v3 shape).

    Most are owned by *our* app and readable (discovery surfaces them). One product carries a
    metafield owned by **another** app with an ``app_only`` permission set — the ADR 0003 cross-app
    gap: BigCommerce hides it from our app's discovery, so a user who designates its address takes
    the narrow manual/whitelist fallback.
    """
    if product_idx in _NO_CUSTOM_FIELD_PRODUCTS:
        return []
    base = product_idx * 10
    nodes = [
        {
            "id": 4000 + base,
            "namespace": "custom",
            "key": "long_description",
            "value": "<p>Extended manufacturer copy candidate for the description field.</p>",
            "permission_set": "read",
            "resource_type": "product",
            "resource_id": 1000 + product_idx,
            "owner_client_id": OWN_APP_ID,
            "description": "Extended manufacturer copy.",
        },
    ]
    if product_idx == _CROSS_APP_METAFIELD_PRODUCT:
        namespace, _, key = CROSS_APP_METAFIELD_ADDRESS.partition(".")
        nodes.append(
            {
                "id": 4900 + base,
                "namespace": namespace,
                "key": key,
                "value": "95",
                "permission_set": "app_only",  # another app's private metafield — invisible to us
                "resource_type": "product",
                "resource_id": 1000 + product_idx,
                "owner_client_id": _OTHER_APP_ID,
                "description": "Torque spec maintained by a partner integration.",
            }
        )
    return nodes


def _product_node(product_idx: int) -> dict:
    category, brand, keywords = _CATEGORIES[product_idx % len(_CATEGORIES)]
    unit = product_idx // len(_CATEGORIES) + 1
    name = f"{brand} {category} {unit:02d}"
    slug = name.lower().replace(" ", "-").replace("&", "and").replace("/", "-")
    layout_file = "custom-product.html" if product_idx % 2 == 0 else "product.html"
    published = product_idx not in _UNPUBLISHED_PRODUCTS
    effective_keywords: tuple[str, ...] = () if product_idx in _NO_KEYWORD_PRODUCTS else keywords

    description = (
        f"<p>The {name} fits a wide range of vehicles.</p>"
        f"<ul><li>OEM-grade {category.lower()}</li>"
        f"<li>Backed by {brand}</li></ul>"
    )
    n_variants = 2 if product_idx in _TWO_VARIANT_PRODUCTS else 1
    base_price = 19.99 + (product_idx % len(_CATEGORIES)) * 8.0
    n_images = 3 if product_idx % 3 == 0 else (2 if product_idx % 3 == 1 else 1)

    node: dict = {
        "id": 1000 + product_idx,
        "name": name,
        "type": "physical",
        "sku": f"BC-{product_idx:03d}-0",
        "description": description,
        "brand_id": 10 + (product_idx % len(_CATEGORIES)),
        "brand_name": brand,  # mock convenience: the brand resolved from /catalog/brands
        "categories": [100 + (product_idx % len(_CATEGORIES))],
        "category_names": [category],  # mock convenience: resolved from /catalog/categories
        "page_title": f"{name} | Fixture Auto Parts",
        "meta_description": f"Buy the {name} — genuine {brand} quality.",
        "meta_keywords": list(effective_keywords),
        "search_keywords": ",".join(effective_keywords),
        "layout_file": layout_file,
        "is_visible": published,
        "custom_url": {"url": f"/{slug}/", "is_customized": False} if published else None,
        "custom_fields": _custom_field_nodes(product_idx),
        "metafields": _metafield_nodes(product_idx),
        "images": _image_nodes(product_idx, n_images),
        "variants": [_variant_node(product_idx, v, base_price) for v in range(n_variants)],
    }
    return node


def _reports(products: list[dict]) -> dict:
    """Per-window, per-SKU report rows — the raw base the thin-reporting knobs project from.

    BigCommerce reporting is thinner than Shopify (spec 04 §3): the default declared KPI set is
    ``revenue``+``units`` with **no native best-seller proof query**, so the connection proof
    degrades to the units rung by default. The raw rows carry the numbers all three ladder states
    are projected from. As in the Shopify fixture, a few SKUs are absent from the recent windows so
    the tracked-window population logic has negatives to exercise.
    """
    windows = {"30d": 1.0, "90d": 3.2, "365d": 12.5}
    skus: list[tuple[str, float]] = []
    for p in products:
        for v in p["variants"]:
            skus.append((v["sku"], float(v["price"])))

    report: dict[str, dict] = {}
    for window, mult in windows.items():
        rows: dict[str, dict] = {}
        for i, (sku, price) in enumerate(skus):
            if window in ("30d", "90d") and i % 9 == 0:
                continue  # no recent sales for this SKU — a tracked-window negative
            units = int((i % 7 + 1) * mult)
            revenue = round(units * price, 2)
            visits = units * 11 + 20
            rows[sku] = {
                "revenue": {"amount": f"{revenue:.2f}", "currencyCode": "USD"},
                "units": units,
                "visits": visits,
            }
        report[window] = rows
    return report


def _theme_stylesheets() -> list[str]:
    return [
        "/* fixture stencil theme base.css */\n"
        ".productView { font-family: system-ui, sans-serif; }\n"
        ".productView-title { font-size: 1.5rem; font-weight: 600; }\n"
        ".productView-description { line-height: 1.6; color: #222; }\n",
        "/* fixture stencil theme components.css */\n"
        ".productView-image img { max-width: 100%; }\n"
        ".productView-description li { margin: 0.25rem 0; }\n",
    ]


def build_fixture(n_products: int = 34) -> dict:
    """Build the full BigCommerce fixture store dict (deterministic)."""
    products = [_product_node(i) for i in range(n_products)]
    return {
        "api_version": BIGCOMMERCE_API_VERSION,
        "store": {
            "store_hash": STORE_HASH,
            "domain": STORE_API_DOMAIN,
            "admin_email": STORE_ACCOUNT_EMAIL,
            "storefront_host": STOREFRONT_HOST,
            "control_panel_base_url": f"https://{STORE_API_DOMAIN}/manage",
            "app_client_id": OWN_APP_ID,
        },
        "products": products,
        "theme_stylesheets": _theme_stylesheets(),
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
    n_skus = sum(len(p["variants"]) for p in fixture["products"])
    print(f"wrote {written} — {len(fixture['products'])} products, {n_skus} SKUs")
