"""Template-variant detection — record which template each PDP renders with (spec 01 §2.3).

A store's catalog is rarely one template: Shopify's ``template_suffix`` (and the equivalent
signal on other platforms) splits products across template variants that render — and so must
be previewed and CSS-consistency-checked — differently (spec 01 §12.6). This step folds a
:func:`~pdpd.catalog.scan.scan_catalog` pass into two durable facts:

* it stamps each ``pdp`` row's ``template_ref`` with its normalized template, so the editor
  knows which template (and thus which CSS) a PDP loads; and
* it returns the **template inventory** — each detected variant and how many pdp rows render
  with it — which the catalog-dimensions snapshot carries (spec 03 §2).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import update
from sqlalchemy.orm import Session as DbSession

from pdpd.catalog.scan import ProductFacts
from pdpd.db.models.catalog import Pdp


@dataclass(frozen=True)
class TemplateVariant:
    """One detected template variant and its weight in the catalog."""

    template_ref: str
    pdp_count: int


def record_templates(
    db: DbSession, store_id, facts: Iterable[ProductFacts]
) -> tuple[TemplateVariant, ...]:
    """Stamp ``pdp.template_ref`` per product and return the template inventory.

    Idempotent: it sets each product's template_ref to the currently-detected value, so a
    re-run after a theme/template change simply re-stamps. The returned inventory is ordered by
    template_ref for a stable snapshot. Does **not** commit — the caller owns the transaction.
    """
    counts: Counter[str] = Counter()
    for fact in facts:
        db.execute(
            update(Pdp)
            .where(Pdp.store_id == store_id, Pdp.platform_product_id == fact.platform_product_id)
            .values(template_ref=fact.template_ref)
        )
        counts[fact.template_ref] += fact.pdp_count
    db.flush()
    return tuple(TemplateVariant(ref, count) for ref, count in sorted(counts.items()))


def inventory_payload(variants: Iterable[TemplateVariant]) -> list[dict]:
    """The template inventory as JSON for the ``catalog_dimensions`` snapshot."""
    return [{"template_ref": v.template_ref, "pdp_count": v.pdp_count} for v in variants]


__all__ = ["TemplateVariant", "record_templates", "inventory_payload"]
