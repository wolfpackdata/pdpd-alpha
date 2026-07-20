"""Template detection + the catalog-dimensions agent over a real instance (spec 01 §2.3-2.5).

Covers the issue's remaining behaviors: template-variant detection recording each PDP's
template on the two-template fixture store; the catalog-dimensions agent's output shape through
the model-gateway stub; metafield discovery that never reads a metafield into use (ADR 0003);
and the wired worker path that learns CSS + templates + dimensions after a full ingest.
"""

from __future__ import annotations

import pytest
from seed import seed_connected_store
from sqlalchemy import func, select

from pdpd.adapters.shopify.adapter import MockShopifyAdapter
from pdpd.catalog import metafields as mf_mod
from pdpd.catalog.dimensions import build_catalog_dimensions
from pdpd.catalog.scan import scan_catalog
from pdpd.catalog.templates import record_templates
from pdpd.db.models.catalog import CatalogDimensions, CssTemplate, Pdp
from pdpd.db.session import build_sessionmaker
from pdpd.seams.model_gateway import StubModelGateway
from pdpd.workers import queue
from pdpd.workers.runtime import Worker

pytestmark = pytest.mark.component

# Metafield values recorded in the fixture (generate.py) — none may leak into taxonomy/buckets.
_FIXTURE_METAFIELD_VALUES = frozenset({"Ceramic composite", "24", "<p>Extended copy.</p>"})


def _ingest_catalog(engine, store_id) -> None:
    """Build the identifier index (catalog-only worker, no style/dimensions phase)."""
    maker = build_sessionmaker(engine)
    with maker() as db:
        queue.enqueue(db, store_id=store_id, kind="ingest", payload={"mode": "full"})
        db.commit()
    worker = Worker(engine)  # no seams → catalog paging only
    while worker.run_once():
        pass


def _pdp_count(engine, store_id) -> int:
    maker = build_sessionmaker(engine)
    with maker() as db:
        return int(
            db.scalar(select(func.count()).select_from(Pdp).where(Pdp.store_id == store_id)) or 0
        )


# --- template-variant detection --------------------------------------------------------------
def test_template_variant_detection_on_two_template_store(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    _ingest_catalog(engine, seeded.store_id)
    total = _pdp_count(engine, seeded.store_id)

    maker = build_sessionmaker(engine)
    with maker() as db:
        facts = scan_catalog(db, seeded.store_id, MockShopifyAdapter())
        variants = record_templates(db, seeded.store_id, facts)
        db.commit()

    # The fixture has exactly two template variants (default + pagefly).
    refs = {v.template_ref for v in variants}
    assert refs == {"default", "pagefly"}
    assert sum(v.pdp_count for v in variants) == total

    # Every pdp row now records which template it renders with (none left NULL).
    with maker() as db:
        rows = db.scalars(select(Pdp).where(Pdp.store_id == seeded.store_id)).all()
        assert all(r.template_ref in {"default", "pagefly"} for r in rows)


# --- catalog-dimensions output shape ---------------------------------------------------------
def test_dimensions_output_shape_through_the_stub(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    _ingest_catalog(engine, seeded.store_id)
    model = migrated_instance.seams.model

    maker = build_sessionmaker(engine)
    with maker() as db:
        facts = scan_catalog(db, seeded.store_id, MockShopifyAdapter())
        variants = record_templates(db, seeded.store_id, facts)
        build_catalog_dimensions(db, seeded.store_id, facts, variants, model)
        db.commit()

    with maker() as db:
        rows = db.scalars(
            select(CatalogDimensions).where(CatalogDimensions.store_id == seeded.store_id)
        ).all()
        assert len(rows) == 1  # one snapshot per store
        dims = rows[0]

    tax = dims.taxonomy
    assert tax["tags"] and tax["product_types"] and tax["vendors"]
    assert tax["collections"] == []
    # Template inventory carries both variants.
    inv = {e["template_ref"] for e in dims.template_inventory}
    assert inv == {"default", "pagefly"}
    # Proposed buckets exist and only from URL / tags / brand.
    assert dims.proposed_buckets
    assert {b["kind"] for b in dims.proposed_buckets} <= {"brand", "tag", "url"}
    assert all(b["size"] > 0 for b in dims.proposed_buckets)
    # The snapshot went through the model gateway (the deterministic stub until go-live).
    assert dims.model == StubModelGateway.model_name


def test_dimensions_relearn_is_idempotent(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    _ingest_catalog(engine, seeded.store_id)
    model = migrated_instance.seams.model
    maker = build_sessionmaker(engine)

    for _ in range(2):
        with maker() as db:
            facts = scan_catalog(db, seeded.store_id, MockShopifyAdapter())
            variants = record_templates(db, seeded.store_id, facts)
            build_catalog_dimensions(db, seeded.store_id, facts, variants, model)
            db.commit()

    with maker() as db:
        count = db.scalar(
            select(func.count())
            .select_from(CatalogDimensions)
            .where(CatalogDimensions.store_id == seeded.store_id)
        )
    assert count == 1  # re-learn upserts the one snapshot


# --- metafields discovered, never read into use (ADR 0003) -----------------------------------
def test_metafields_discovered_but_never_read_into_use(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    _ingest_catalog(engine, seeded.store_id)
    model = migrated_instance.seams.model
    adapter = MockShopifyAdapter()

    maker = build_sessionmaker(engine)
    with maker() as db:
        product_ids = mf_mod.store_metafield_ids(db, seeded.store_id)
        discovered = mf_mod.discover_metafields(adapter, product_ids)

        facts = scan_catalog(db, seeded.store_id, adapter)
        variants = record_templates(db, seeded.store_id, facts)
        build_catalog_dimensions(db, seeded.store_id, facts, variants, model)
        db.commit()

    # Discovery offers metafields (addresses like "namespace.key")...
    assert discovered
    assert all("." in mf.address for mf in discovered)

    with maker() as db:
        # ...but discovery creates no field mapping — pdpd reads none by default (ADR 0003).
        assert mf_mod.mapped_metafield_count(db, seeded.store_id) == 0
        dims = db.scalars(
            select(CatalogDimensions).where(CatalogDimensions.store_id == seeded.store_id)
        ).one()

    # ...and no metafield value leaked into taxonomy or a bucket.
    taxonomy_values = {
        *dims.taxonomy["tags"],
        *dims.taxonomy["product_types"],
        *dims.taxonomy["vendors"],
    }
    bucket_values = {b["value"] for b in dims.proposed_buckets}
    assert taxonomy_values.isdisjoint(_FIXTURE_METAFIELD_VALUES)
    assert bucket_values.isdisjoint(_FIXTURE_METAFIELD_VALUES)


# --- wired worker: a full ingest learns CSS + templates + dimensions -------------------------
def test_worker_learns_css_templates_and_dimensions(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    maker = build_sessionmaker(engine)
    with maker() as db:
        queue.enqueue(db, store_id=seeded.store_id, kind="ingest", payload={"mode": "full"})
        db.commit()

    # A worker given seams runs the style/dimensions phase after the catalog ingest completes.
    worker = Worker(engine, seams=migrated_instance.seams)
    while worker.run_once():
        pass

    with maker() as db:
        css_count = db.scalar(
            select(func.count())
            .select_from(CssTemplate)
            .where(CssTemplate.store_id == seeded.store_id)
        )
        dims_count = db.scalar(
            select(func.count())
            .select_from(CatalogDimensions)
            .where(CatalogDimensions.store_id == seeded.store_id)
        )
        template_refs = set(
            db.scalars(select(Pdp.template_ref).where(Pdp.store_id == seeded.store_id)).all()
        )

    assert css_count == 1  # theme CSS ingested (source=api)
    assert dims_count == 1  # dimensions snapshot learned
    assert template_refs == {"default", "pagefly"}  # every pdp stamped with its template
