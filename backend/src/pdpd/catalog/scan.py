"""One-pass catalog scan — the shared per-product read for style/dimensions ingest.

Template-variant detection (spec 01 §2.3) and the catalog-dimensions agent (§2.4) both need
each product's taxonomy and template signal. Reading every product twice would double the
adapter traffic, so both consume a single :func:`scan_catalog` pass: it walks the store's
distinct products in the identifier index, reads each **once** through the adapter, and returns
the normalized facts (:class:`ProductFacts`) the two steps fold over.

The scan is deliberately product-grained (not pdp/variant-grained): every variant of a product
renders with the same template and carries the same taxonomy, so a product is read once and its
``pdp_count`` records how many pdp rows it fans out to.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.interface import PlatformAdapter
from pdpd.db.models.catalog import Pdp

#: The template_ref recorded for a product whose platform reports no template variant (Shopify's
#: null ``template_suffix``): the store's default template. A stable, non-null label so template
#: inventory and CSS-consistency comparisons never key on NULL.
DEFAULT_TEMPLATE_REF = "default"


def normalize_template_signal(signal: str | None) -> str:
    """Normalize a platform template signal to a stable, non-null template_ref.

    ``None`` (no ``template_suffix``) → :data:`DEFAULT_TEMPLATE_REF`; anything else is used
    verbatim (e.g. Shopify ``"pagefly"``). This is the value stored on ``pdp.template_ref`` and
    keyed in the template inventory.
    """
    signal = (signal or "").strip()
    return signal or DEFAULT_TEMPLATE_REF


@dataclass(frozen=True)
class ProductFacts:
    """The normalized facts one product contributes to style/dimensions ingest.

    ``pdp_count`` is how many ``pdp`` rows (variants) this product fans out to — the weight it
    carries in the template inventory and bucket sizes.
    """

    platform_product_id: str
    template_ref: str
    tags: tuple[str, ...]
    product_type: str | None
    vendor: str | None
    url: str | None
    pdp_count: int
    #: The collections/categories this product belongs to (issue #80), read from the adapter when
    #: the platform surfaces membership. Empty when it does not, or when the product is in none —
    #: the taxonomy enumeration reports what was measured, never a fabricated absence.
    collections: tuple[str, ...] = ()


def scan_catalog(db: DbSession, store_id, adapter: PlatformAdapter) -> tuple[ProductFacts, ...]:
    """Read each distinct product in the store's index once; return its normalized facts.

    Products are enumerated from the ``pdp`` identifier index (already built by the catalog
    ingest, spec 01 §2.1), so the scan works on whatever has been ingested so far. Each product
    is read through the adapter exactly once — the per-store rate budget applies at that seam.
    """
    rows = db.execute(
        select(Pdp.platform_product_id, func.count())
        .where(Pdp.store_id == store_id)
        .group_by(Pdp.platform_product_id)
        .order_by(Pdp.platform_product_id)
    ).all()

    # Collection membership is read only from a platform that declares it surfaces it (issue #80);
    # a platform that does not is left with empty membership rather than a guessed one — the same
    # honesty the taxonomy enumeration owes every dimension.
    surfaces_collections = adapter.capabilities().surfaces_collection_membership

    facts: list[ProductFacts] = []
    for platform_product_id, pdp_count in rows:
        product = adapter.read_product(platform_product_id)
        facts.append(
            ProductFacts(
                platform_product_id=platform_product_id,
                template_ref=normalize_template_signal(product.template_signal),
                tags=tuple(product.tags),
                product_type=product.product_type,
                vendor=product.vendor,
                url=product.identifiers.url,
                pdp_count=int(pdp_count),
                collections=tuple(product.collections) if surfaces_collections else (),
            )
        )
    return tuple(facts)


__all__ = ["DEFAULT_TEMPLATE_REF", "ProductFacts", "normalize_template_signal", "scan_catalog"]
