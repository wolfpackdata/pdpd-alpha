"""Raw BigCommerce REST v3 → normalized model translation.

The adapter's real work (ADR 0001): turn BigCommerce's object shapes into the normalized model —
the only currency above the interface. Every function here takes a raw fixture resource (the exact
shape the REST v3 Catalog API returns) and returns normalized value objects
(:mod:`pdpd.adapters.normalized`). Nothing here reaches the network or the DB; it is pure.

Documented lossy edges (spec 03 §10, spec 04 §3):
  * BigCommerce variant ``upc`` maps to the normalized ``upc`` slot directly (unlike Shopify's
    ``barcode``→``upc``).
  * ``search_keywords`` (a comma-separated string, BigCommerce's nearest thing to Shopify tags)
    becomes the normalized ``tags`` tuple.
  * ``brand_name`` → ``vendor`` and the first ``category_names`` entry → ``product_type`` (both
    resolved from their own endpoints in a real adapter; carried on the mock node for the mapping).
  * ``layout_file`` becomes the ``template_signal``.
  * Both readable **metafields** (``namespace.key``) and **custom fields** (``custom_fields.X``)
    are surfaced as *discovered* (offered, not read into use) — pdpd reads/writes one only once the
    user designates it (ADR 0003). Another app's ``app_only`` metafields never reach discovery.
"""

from __future__ import annotations

from pdpd.adapters.normalized import (
    CatalogItem,
    DiscoveredMetafield,
    MediaKind,
    Money,
    NormalizedMedia,
    NormalizedProduct,
    ReportRow,
    ReportWindow,
)


def _storefront_url(product: dict) -> str | None:
    from pdpd.adapters.bigcommerce.fixtures.generate import STOREFRONT_BASE

    custom_url = product.get("custom_url")
    if not custom_url or not custom_url.get("url"):
        return None
    return f"{STOREFRONT_BASE}{custom_url['url']}"


def _first_variant(product: dict) -> dict | None:
    variants = product.get("variants", [])
    return variants[0] if variants else None


def variant_catalog_item(product: dict, variant: dict) -> CatalogItem:
    """One catalog row for a (product, variant) pair — the omnibox identifiers only."""
    return CatalogItem(
        platform_product_id=str(product["id"]),
        platform_variant_id=str(variant["id"]),
        sku=variant.get("sku"),
        upc=variant.get("upc"),
        parent_id=str(product["id"]),
        title=product.get("name"),
        url=_storefront_url(product),
    )


def product_catalog_items(product: dict) -> list[CatalogItem]:
    """All catalog rows for a product (one per variant; variantless products yield one row)."""
    variants = product.get("variants", [])
    if not variants:
        return [
            CatalogItem(
                platform_product_id=str(product["id"]),
                platform_variant_id=None,
                sku=product.get("sku"),
                upc=None,
                parent_id=str(product["id"]),
                title=product.get("name"),
                url=_storefront_url(product),
            )
        ]
    return [variant_catalog_item(product, v) for v in variants]


def _media(product: dict) -> tuple[NormalizedMedia, ...]:
    out: list[NormalizedMedia] = []
    for position, img in enumerate(
        sorted(product.get("images", []), key=lambda i: i.get("sort_order", 0)), start=1
    ):
        out.append(
            NormalizedMedia(
                platform_media_id=str(img["id"]),
                kind=MediaKind.IMAGE,
                url=img.get("url_standard", ""),
                alt=img.get("description"),
                position=position,
                is_primary=bool(img.get("is_thumbnail")),
            )
        )
    return tuple(out)


def discovered_fields(
    product: dict, readable_metafields: list[dict]
) -> tuple[DiscoveredMetafield, ...]:
    """The custom fields and readable metafields offered in the mapping picker (ADR 0003).

    Two discovery sources, both *offered, never read into use*: BigCommerce ``custom_fields``
    (addressed ``custom_fields.<name>``) and the metafields our app may read (addressed
    ``namespace.key``). Another app's ``app_only`` metafields are already filtered out by the
    transport before they reach here — the ADR 0003 cross-app gap.
    """
    out: list[DiscoveredMetafield] = []
    for cf in product.get("custom_fields", []):
        out.append(
            DiscoveredMetafield(
                address=f"custom_fields.{cf['name']}",
                name=cf.get("name"),
                type="custom_field",
                description=None,
            )
        )
    for mf in readable_metafields:
        out.append(
            DiscoveredMetafield(
                address=f"{mf['namespace']}.{mf['key']}",
                name=mf.get("key"),
                type=mf.get("type") or "metafield",
                description=mf.get("description"),
            )
        )
    return tuple(out)


def product_to_normalized(product: dict, readable_metafields: list[dict]) -> NormalizedProduct:
    """Translate a full BigCommerce product resource into the normalized product."""
    variant = _first_variant(product)
    identifiers = (
        variant_catalog_item(product, variant)
        if variant is not None
        else product_catalog_items(product)[0]
    )
    keywords = product.get("search_keywords") or ""
    tags = tuple(k.strip() for k in keywords.split(",") if k.strip())
    categories = product.get("category_names") or []
    return NormalizedProduct(
        platform_product_id=str(product["id"]),
        identifiers=identifiers,
        description_html=product.get("description"),
        seo_title=product.get("page_title"),
        seo_description=product.get("meta_description"),
        tags=tags,
        product_type=categories[0] if categories else None,  # lossy edge: first category → type
        vendor=product.get("brand_name"),
        template_signal=product.get("layout_file"),  # lossy edge: layout_file → signal
        media=_media(product),
        discovered_metafields=discovered_fields(product, readable_metafields),
        # BigCommerce has no Shopify-style collection object; its **categories** are the merchant's
        # own grouping and the platform-neutral collection membership pdpd reads (issue #80, its
        # "category semantics" per ADR 0003). Category assignment is static per product — there is
        # no server-side dynamic set — which ``capabilities()`` declares honestly.
        collections=tuple(dict.fromkeys(str(c) for c in categories if c)),
    )


def report_row(sku: str, raw: dict, window: ReportWindow) -> ReportRow:
    """Translate one raw report row into the normalized :class:`ReportRow`.

    BigCommerce reports carry no conversion-rate field (a genuinely thinner shape than Shopify), so
    ``conversion_rate`` is always ``None`` — the honesty the F2 ladder rides on.
    """
    revenue = raw.get("revenue")
    money = (
        Money(amount=revenue["amount"], currency_code=revenue["currencyCode"])
        if revenue is not None
        else None
    )
    return ReportRow(
        sku=sku,
        revenue=money,
        units=raw.get("units"),
        traffic=raw.get("visits"),
        conversion_rate=None,
    )


__all__ = [
    "variant_catalog_item",
    "product_catalog_items",
    "discovered_fields",
    "product_to_normalized",
    "report_row",
]
