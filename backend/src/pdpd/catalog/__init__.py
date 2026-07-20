"""Catalog domain: the identifier index the omnibox (M2) reads.

The identifier index is the set of ``pdp`` rows — one per (store, product, variant) — carrying
the omnibox identifiers (SKU, UPC, parent id, title, URL). This package owns the *writes* into
that index (idempotent upserts from a catalog read); the ingest **job** that drives the paging
lives in :mod:`pdpd.workers.ingest`.
"""

from __future__ import annotations
