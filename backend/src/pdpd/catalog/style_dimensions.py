"""The style + dimensions ingest phase (spec 01 §2.3-2.5).

After the catalog identifier index is built (:mod:`pdpd.workers.ingest`), ingest still owes
three things before bulk and the editor can work: the CSS the editor renders with, which
template each PDP uses, and the store's dimensions map. This module runs all three off a single
catalog scan so a product is read once:

1. **CSS** — :func:`~pdpd.catalog.css.ingest_theme_css` reads the theme and stores the bundle
   (the upload fallback is a separate, user-driven call when this reports ``upload_required``).
2. **Templates** — :func:`~pdpd.catalog.templates.record_templates` stamps ``pdp.template_ref``
   and yields the template inventory.
3. **Dimensions** — :func:`~pdpd.catalog.dimensions.build_catalog_dimensions` enumerates
   taxonomy + buckets through the model-gateway stub and upserts the snapshot.

It does not commit — the worker (or a caller) owns the transaction boundary, exactly as the
catalog ingest does.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.interface import PlatformAdapter
from pdpd.catalog import css as css_mod
from pdpd.catalog.dimensions import DimensionsData, build_catalog_dimensions
from pdpd.catalog.scan import scan_catalog
from pdpd.catalog.templates import TemplateVariant, record_templates
from pdpd.seams.blobstore import BlobStore
from pdpd.seams.model_gateway import ModelGateway


@dataclass(frozen=True)
class StyleDimensionsOutcome:
    """What the phase produced: the CSS result, the template variants, the dimensions snapshot."""

    css: css_mod.CssIngestionResult
    templates: tuple[TemplateVariant, ...]
    dimensions: DimensionsData


def run_style_and_dimensions(
    db: DbSession,
    store_id,
    adapter: PlatformAdapter,
    blobs: BlobStore,
    model: ModelGateway,
) -> StyleDimensionsOutcome:
    """Run CSS ingestion, template detection, and the dimensions agent over one catalog scan."""
    css_result = css_mod.ingest_theme_css(db, store_id, adapter, blobs)

    facts = scan_catalog(db, store_id, adapter)
    variants = record_templates(db, store_id, facts)
    dimensions = build_catalog_dimensions(db, store_id, facts, variants, model)

    return StyleDimensionsOutcome(css=css_result, templates=variants, dimensions=dimensions)


__all__ = ["StyleDimensionsOutcome", "run_style_and_dimensions"]
