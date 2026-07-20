"""Metafield discovery — offered to the mapping picker, never read into use (ADR 0003).

pdpd auto-**discovers** a store's metafields so they can be *offered* in the field-mapping
picker, but it **reads and uses only what the user maps** — by default it reads no metafields
(spec 01 §2.5, ADR 0003). This module is the discovery half: it aggregates the metafields the
adapter surfaces across the catalog into a deduplicated offer list. It writes nothing, creates
no ``field_mapping`` row, and never feeds a value into taxonomy, a bucket, or a description —
using a discovered metafield is a separate, explicit act of the user mapping it.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.interface import PlatformAdapter
from pdpd.adapters.normalized import DiscoveredMetafield
from pdpd.db.models.catalog import FieldMapping, Pdp


def discover_metafields(
    adapter: PlatformAdapter, platform_product_ids: Iterable[str]
) -> tuple[DiscoveredMetafield, ...]:
    """Aggregate the metafields the adapter offers across the given products (deduped by address).

    Read-only and side-effect-free: it reads products through the adapter and unions their
    ``discovered_metafields``. The result is an *offer* for the mapping picker — nothing here
    reads a metafield value into use (ADR 0003).
    """
    seen: dict[str, DiscoveredMetafield] = {}
    for pid in platform_product_ids:
        product = adapter.read_product(pid)
        for mf in product.discovered_metafields:
            seen.setdefault(mf.address, mf)
    return tuple(seen[address] for address in sorted(seen))


def store_metafield_ids(db: DbSession, store_id) -> list[str]:
    """The store's distinct product ids from the index — the discovery scan's input."""
    return list(
        db.scalars(
            select(Pdp.platform_product_id)
            .where(Pdp.store_id == store_id)
            .group_by(Pdp.platform_product_id)
            .order_by(Pdp.platform_product_id)
        ).all()
    )


def mapped_metafield_count(db: DbSession, store_id) -> int:
    """How many field mappings exist for the store — discovery must never create one (ADR 0003)."""
    return int(
        db.scalar(
            select(func.count()).select_from(FieldMapping).where(FieldMapping.store_id == store_id)
        )
        or 0
    )


__all__ = ["discover_metafields", "store_metafield_ids", "mapped_metafield_count"]
