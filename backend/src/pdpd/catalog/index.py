"""The identifier index — idempotent writes of catalog items into ``pdp`` rows (spec 03 §2).

Every catalog read yields normalized :class:`~pdpd.adapters.normalized.CatalogItem` rows; this
module folds them into the ``pdp`` table one row per (store, product, variant), **idempotently**.
The idempotency is a database guarantee: a single ``INSERT … ON CONFLICT DO UPDATE`` keyed on
the ``uq_pdp_identity`` expression index (``store_id, platform_product_id,
COALESCE(platform_variant_id, '')``) — so re-ingesting the same item updates the existing row
rather than duplicating it. That is precisely what lets an ingest job resume after a crash
without producing duplicate rows (spec 01 §2 failure modes, spec 02 §4).

The upsert is **batched per page** (one statement per page of items), so ingest work stays
O(page) round-trips, never O(catalog) — the scale posture of spec 02 §4.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.normalized import CatalogItem
from pdpd.db.models.catalog import Pdp

#: The conflict target — the columns/expression of ``uq_pdp_identity`` (migration 0004). Must
#: match the index definition exactly for ``ON CONFLICT`` to bind to it. The COALESCE is
#: rendered via ``sa.text`` with a *literal* ``''`` (not a bind parameter) so its parsed
#: expression tree matches ``uq_pdp_identity``'s stored expression — Postgres infers the
#: arbiter index structurally, and a bound-parameter node would not match the DDL literal.
_CONFLICT_TARGET = [
    sa.text("store_id"),
    sa.text("platform_product_id"),
    sa.text("coalesce(platform_variant_id, '')"),
]


def _row(store_id: uuid.UUID, item: CatalogItem) -> dict:
    return {
        "store_id": store_id,
        "platform_product_id": item.platform_product_id,
        "platform_variant_id": item.platform_variant_id,
        "sku": item.sku,
        "upc": item.upc,
        "parent_id": item.parent_id,
        "title": item.title,
        "url": item.url,
    }


def upsert_catalog_items(db: DbSession, store_id: uuid.UUID, items: Iterable[CatalogItem]) -> int:
    """Upsert a batch of catalog items into the store's identifier index; return the row count.

    Idempotent by construction: the ``uq_pdp_identity`` conflict target means a re-seen item
    updates its existing row's identifiers (a SKU/UPC/title/URL change is picked up) instead of
    inserting a duplicate. Does **not** commit — the caller commits the page together with the
    job's cursor advance, so a resumed run never loses or double-writes a page.
    """
    values = [_row(store_id, item) for item in items]
    if not values:
        return 0
    stmt = pg_insert(Pdp).values(values)
    stmt = stmt.on_conflict_do_update(
        index_elements=_CONFLICT_TARGET,
        set_={
            "sku": stmt.excluded.sku,
            "upc": stmt.excluded.upc,
            "parent_id": stmt.excluded.parent_id,
            "title": stmt.excluded.title,
            "url": stmt.excluded.url,
        },
    )
    db.execute(stmt)
    return len(values)


__all__ = ["upsert_catalog_items"]
