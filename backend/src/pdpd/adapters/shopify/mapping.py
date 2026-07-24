"""Raw Shopify GraphQL (``2026-07``) → normalized model translation.

This is the adapter's real work (ADR 0001): turn Shopify's object shapes into the normalized
model — the only currency above the interface. Every function here takes a raw fixture node
(the exact shape Shopify's GraphQL Admin API returns) and returns normalized value objects
(:mod:`pdpd.adapters.normalized`). Nothing here reaches the network or the DB; it is pure.

Documented lossy edges (spec 03 §10, spec 04 §2):
  * Shopify ``barcode`` is mapped to the normalized ``upc`` slot (it may hold any GTIN).
  * ``template_suffix`` becomes the ``template_signal``.
  * The product's ``metafields`` connection is surfaced as *discovered* (offered, not read
    into use) — pdpd reads/writes a metafield only once the user maps it (ADR 0003).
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


def _first_variant(node: dict) -> dict | None:
    edges = node.get("variants", {}).get("edges", [])
    return edges[0]["node"] if edges else None


def variant_catalog_item(product: dict, variant: dict) -> CatalogItem:
    """One catalog row for a (product, variant) pair — the omnibox identifiers only."""
    return CatalogItem(
        platform_product_id=product["id"],
        platform_variant_id=variant["id"],
        sku=variant.get("sku"),
        upc=variant.get("barcode"),  # lossy edge: Shopify barcode → normalized UPC slot
        parent_id=product["id"],
        title=product.get("title"),
        url=product.get("onlineStoreUrl"),
    )


def product_catalog_items(product: dict) -> list[CatalogItem]:
    """All catalog rows for a product (one per variant; parentless products yield one row)."""
    edges = product.get("variants", {}).get("edges", [])
    if not edges:
        return [
            CatalogItem(
                platform_product_id=product["id"],
                platform_variant_id=None,
                sku=None,
                upc=None,
                parent_id=product["id"],
                title=product.get("title"),
                url=product.get("onlineStoreUrl"),
            )
        ]
    return [variant_catalog_item(product, e["node"]) for e in edges]


def _media(product: dict) -> tuple[NormalizedMedia, ...]:
    featured = (product.get("featuredMedia") or {}).get("id")
    out: list[NormalizedMedia] = []
    for position, edge in enumerate(product.get("media", {}).get("edges", []), start=1):
        node = edge["node"]
        content_type = node.get("mediaContentType", "IMAGE")
        kind = MediaKind.IMAGE if content_type == "IMAGE" else MediaKind.YOUTUBE_LINK
        image = node.get("image") or {}
        out.append(
            NormalizedMedia(
                platform_media_id=node["id"],
                kind=kind,
                url=image.get("url", ""),
                alt=image.get("altText"),
                position=position,
                is_primary=node["id"] == featured,
            )
        )
    return tuple(out)


def _collections(product: dict) -> tuple[str, ...]:
    """The collection titles a product is a member of (issue #80), normalized off the raw
    ``collections`` connection. Sorted and de-duplicated so membership is deterministic and a
    downstream single-primary reduction (bucket derivation) is stable. Smart and manual
    collections are both current membership from pdpd's view — the ``ruleSet`` distinction is a
    freshness fact the adapter declares through ``capabilities``, not a per-product value."""
    titles = {
        edge["node"]["title"]
        for edge in product.get("collections", {}).get("edges", [])
        if edge.get("node", {}).get("title")
    }
    return tuple(sorted(titles))


def _discovered_metafields(product: dict) -> tuple[DiscoveredMetafield, ...]:
    out: list[DiscoveredMetafield] = []
    for edge in product.get("metafields", {}).get("edges", []):
        node = edge["node"]
        out.append(
            DiscoveredMetafield(
                address=f"{node['namespace']}.{node['key']}",
                name=node.get("key"),
                type=node.get("type"),
                description=None,
            )
        )
    return tuple(out)


def definitions_to_discovered(definitions: list[dict]) -> tuple[DiscoveredMetafield, ...]:
    """The metafield *definitions* as discovery entries for the mapping picker (ADR 0003)."""
    out: list[DiscoveredMetafield] = []
    for d in definitions:
        type_obj = d.get("type")
        type_name = type_obj.get("name") if isinstance(type_obj, dict) else type_obj
        out.append(
            DiscoveredMetafield(
                address=f"{d['namespace']}.{d['key']}",
                name=d.get("name"),
                type=type_name,
                description=d.get("description"),
            )
        )
    return tuple(out)


def product_to_normalized(product: dict) -> NormalizedProduct:
    """Translate a full Shopify product node into the normalized product."""
    variant = _first_variant(product)
    identifiers = (
        variant_catalog_item(product, variant)
        if variant is not None
        else product_catalog_items(product)[0]
    )
    seo = product.get("seo") or {}
    return NormalizedProduct(
        platform_product_id=product["id"],
        identifiers=identifiers,
        description_html=product.get("descriptionHtml"),
        seo_title=seo.get("title"),
        seo_description=seo.get("description"),
        tags=tuple(product.get("tags", [])),
        product_type=product.get("productType"),
        vendor=product.get("vendor"),
        template_signal=product.get("templateSuffix"),  # lossy edge: template_suffix → signal
        media=_media(product),
        discovered_metafields=_discovered_metafields(product),
        collections=_collections(product),
    )


def report_row(sku: str, raw: dict, window: ReportWindow) -> ReportRow:
    """Translate one raw report row into the normalized :class:`ReportRow`."""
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
        traffic=raw.get("sessions"),
        conversion_rate=raw.get("conversionRate"),
    )


__all__ = [
    "variant_catalog_item",
    "product_catalog_items",
    "definitions_to_discovered",
    "product_to_normalized",
    "report_row",
]
