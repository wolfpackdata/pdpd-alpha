"""Catalog domain: the identifier index the omnibox (M2) reads, plus style + dimensions.

The identifier index is the set of ``pdp`` rows — one per (store, product, variant) — carrying
the omnibox identifiers (SKU, UPC, parent id, title, URL). This package owns the *writes* into
that index (idempotent upserts from a catalog read); the ingest **job** that drives the paging
lives in :mod:`pdpd.workers.ingest`.

The M1-unit-4 style/dimensions steps of ingest also live here — CSS ingestion with the
upload fallback (:mod:`pdpd.catalog.css`), template-variant detection
(:mod:`pdpd.catalog.templates`), metafield discovery (:mod:`pdpd.catalog.metafields`), and the
catalog-dimensions agent (:mod:`pdpd.catalog.dimensions`) — orchestrated over one catalog scan
by :mod:`pdpd.catalog.style_dimensions`.
"""

from __future__ import annotations
