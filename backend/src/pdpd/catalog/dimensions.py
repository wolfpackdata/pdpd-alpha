"""The catalog-dimensions agent (spec 01 §2.4, spec 05 §1) — the store's map for bulk.

Enumerates the catalog's **taxonomy** (tags, collections, product types, vendors/brands) and
its **template inventory**, and **proposes bulk-action buckets** from URL, tags, and brand —
the snapshot that later feeds §12.5's buckets and the CSS-consistency bucketing (spec 03 §2).

Two seams matter here:

* **The model gateway (stub).** The agent routes its proposal through the model gateway so the
  seam is exercised end to end; until go-live that gateway is the deterministic stub, whose
  output is recorded (the ``model`` name) but whose *quality* is a go-live item (D-003). The
  taxonomy enumeration and bucket derivation themselves are deterministic code — bucket
  derivation is one of the things spec 05 §1 keeps out of the model — so the snapshot is stable
  and testable regardless of the gateway behind it.
* **Metafields are discovered, never read into use** (ADR 0003, spec 01 §2.5): the agent
  enumerates taxonomy off native product fields only. It never pulls a metafield value into the
  taxonomy or a bucket; :mod:`pdpd.catalog.metafields` offers discovered metafields to the
  mapping picker separately.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from urllib.parse import urlsplit

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session as DbSession

from pdpd.catalog.scan import ProductFacts
from pdpd.catalog.templates import TemplateVariant, inventory_payload
from pdpd.db.models.catalog import CatalogDimensions
from pdpd.seams.model_gateway import ModelGateway

_SYSTEM = (
    "You are pdpd's catalog-dimensions agent. Given a store's taxonomy and template inventory, "
    "propose bulk-action buckets from URL, tags, and brand. You propose; the user orders."
)


@dataclass(frozen=True)
class ProposedBucket:
    """A proposed bulk-action bucket: a natural break the user may later order (never define)."""

    kind: str  # "brand" | "tag" | "url"
    value: str
    size: int  # pdp rows the bucket would span


@dataclass(frozen=True)
class DimensionsData:
    """The computed dimensions snapshot, independent of persistence and of any model call."""

    taxonomy: dict
    template_inventory: list[dict]
    proposed_buckets: list[ProposedBucket]


def _url_pattern(url: str) -> str:
    """The URL structure signal a bucket keys on: the first path segment (e.g. ``/products/``).

    A coarse, deterministic break — the natural URL structure spec 01 §12.5 derives buckets
    from — not a per-product path.
    """
    path = urlsplit(url).path
    first = next((seg for seg in path.split("/") if seg), "")
    return f"/{first}/" if first else "/"


def compute_dimensions(
    facts: Iterable[ProductFacts], template_variants: Iterable[TemplateVariant]
) -> DimensionsData:
    """Enumerate taxonomy + template inventory and derive proposed buckets — pure, deterministic.

    Buckets are weighted by ``pdp_count`` (a product with two variants counts twice, matching
    the pdp-row grain of a bulk run) and ordered brand → tag → URL, each group sorted by value,
    so the snapshot is stable for a given catalog. ``collections`` enumerates the collection /
    category membership the adapter surfaced (issue #80); it is empty only for a platform whose
    adapter declares no collection membership, or a catalog whose products are in none — never a
    fabricated absence.
    """
    facts = list(facts)

    tags = sorted({t for f in facts for t in f.tags})
    collections = sorted({c for f in facts for c in f.collections})
    product_types = sorted({f.product_type for f in facts if f.product_type})
    vendors = sorted({f.vendor for f in facts if f.vendor})
    taxonomy = {
        "tags": tags,
        "collections": collections,  # the membership the adapter surfaced (issue #80)
        "product_types": product_types,
        "vendors": vendors,
    }

    brand_counts: Counter[str] = Counter()
    tag_counts: Counter[str] = Counter()
    url_counts: Counter[str] = Counter()
    for f in facts:
        if f.vendor:
            brand_counts[f.vendor] += f.pdp_count
        for t in f.tags:
            tag_counts[t] += f.pdp_count
        if f.url:  # unpublished products (no storefront URL) contribute no URL bucket
            url_counts[_url_pattern(f.url)] += f.pdp_count

    buckets: list[ProposedBucket] = []
    buckets += [ProposedBucket("brand", v, n) for v, n in sorted(brand_counts.items())]
    buckets += [ProposedBucket("tag", v, n) for v, n in sorted(tag_counts.items())]
    buckets += [ProposedBucket("url", v, n) for v, n in sorted(url_counts.items())]

    return DimensionsData(
        taxonomy=taxonomy,
        template_inventory=inventory_payload(template_variants),
        proposed_buckets=buckets,
    )


def _buckets_payload(buckets: Sequence[ProposedBucket]) -> list[dict]:
    return [asdict(b) for b in buckets]


def build_catalog_dimensions(
    db: DbSession,
    store_id,
    facts: Iterable[ProductFacts],
    template_variants: Iterable[TemplateVariant],
    model: ModelGateway,
) -> DimensionsData:
    """Compute the snapshot, route the proposal through the model gateway, and upsert the row.

    The model call exercises the gateway seam (its ``model`` name is recorded on the row); the
    snapshot content is the deterministic :func:`compute_dimensions` output, so the stub's
    placeholder text never leaks into the stored dimensions. Upserts on the unique ``store_id``
    so a re-learn refreshes the one snapshot. Does not commit — the caller owns the transaction.
    """
    data = compute_dimensions(facts, template_variants)
    buckets_payload = _buckets_payload(data.proposed_buckets)

    # Route the proposal through the gateway so the seam runs end to end (stub until go-live).
    digest = json.dumps(
        {
            "taxonomy": data.taxonomy,
            "template_inventory": data.template_inventory,
            "candidate_buckets": buckets_payload,
        },
        sort_keys=True,
    )
    completion = model.complete(digest, system=_SYSTEM)

    stmt = pg_insert(CatalogDimensions).values(
        store_id=store_id,
        taxonomy=data.taxonomy,
        template_inventory=data.template_inventory,
        proposed_buckets=buckets_payload,
        model=completion.model,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["store_id"],
        set_={
            "taxonomy": stmt.excluded.taxonomy,
            "template_inventory": stmt.excluded.template_inventory,
            "proposed_buckets": stmt.excluded.proposed_buckets,
            "model": stmt.excluded.model,
            "learned_at": func.now(),
        },
    )
    db.execute(stmt)
    db.flush()
    return data


__all__ = [
    "ProposedBucket",
    "DimensionsData",
    "compute_dimensions",
    "build_catalog_dimensions",
]
