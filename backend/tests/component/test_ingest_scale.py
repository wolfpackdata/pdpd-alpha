"""The O(catalog) guard: identifier-index lookups stay index-shaped at the ~5k tier (spec 09 §2).

Scale is an architecture property, not a feature (spec 02 §4): nothing on an interactive path
may be O(catalog). The omnibox resolves a PDP by scanning the stored identifiers, so those
lookups must ride the store-scoped indexes — an Index Scan, never a Seq Scan over the whole
catalog. This test ingests a ~5,000-SKU synthetic catalog through the real ingest path and
proves the SKU and URL lookups the omnibox uses are index-shaped.
"""

from __future__ import annotations

import pytest
from seed import seed_connected_store
from sqlalchemy import func, select, text

from pdpd.adapters.shopify.adapter import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import build_fixture
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.db.models.catalog import Pdp
from pdpd.db.session import build_sessionmaker
from pdpd.workers import queue
from pdpd.workers.ingest import run_ingest

pytestmark = pytest.mark.component

_N_PRODUCTS = 5000  # the ~5,000 tier of spec 09 §2 (a handful of multi-variant → ~5,006 SKUs)


def _explain(db, sql: str, params: dict) -> str:
    rows = db.execute(text("EXPLAIN " + sql), params).fetchall()
    return "\n".join(r[0] for r in rows)


def _assert_index_shaped(plan: str) -> None:
    assert "Seq Scan" not in plan, f"lookup fell back to a full scan (O(catalog)):\n{plan}"
    assert any(
        marker in plan for marker in ("Index Scan", "Index Only Scan", "Bitmap Index Scan")
    ), f"lookup did not use an index:\n{plan}"


def test_identifier_index_lookups_are_index_shaped_on_a_5k_catalog(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)

    # A big synthetic catalog, paged coarsely so ingest is a handful of batched upserts.
    big_transport = MockShopifyTransport(build_fixture(n_products=_N_PRODUCTS), page_size=500)
    adapter = MockShopifyAdapter(transport=big_transport)

    maker = build_sessionmaker(engine)
    with maker() as db:
        job = queue.enqueue(db, store_id=seeded.store_id, kind="ingest", payload={"mode": "full"})
        job.state = "running"
        db.commit()
        outcome = run_ingest(db, job, adapter)
    assert outcome.state == "succeeded"

    with maker() as db:
        total = int(
            db.scalar(select(func.count()).select_from(Pdp).where(Pdp.store_id == seeded.store_id))
        )
        assert total >= _N_PRODUCTS  # the whole catalog is indexed
        # Grab a real ingested row to look up by its own identifiers.
        sample = db.scalars(
            select(Pdp).where(Pdp.store_id == seeded.store_id, Pdp.sku.is_not(None)).limit(1)
        ).first()
        sample_url = db.scalars(
            select(Pdp).where(Pdp.store_id == seeded.store_id, Pdp.url.is_not(None)).limit(1)
        ).first()

        # Give the planner real statistics so its choice reflects the true data shape.
        db.execute(text("ANALYZE pdp"))

        sku_plan = _explain(
            db,
            "SELECT * FROM pdp WHERE store_id = :sid AND sku = :sku",
            {"sid": seeded.store_id, "sku": sample.sku},
        )
        _assert_index_shaped(sku_plan)

        url_plan = _explain(
            db,
            "SELECT * FROM pdp WHERE store_id = :sid AND url = :url",
            {"sid": seeded.store_id, "url": sample_url.url},
        )
        _assert_index_shaped(url_plan)

        # The product-id resolve path (a pasted URL resolves to a product) is index-shaped too.
        pid_plan = _explain(
            db,
            "SELECT * FROM pdp WHERE store_id = :sid AND platform_product_id = :pid",
            {"sid": seeded.store_id, "pid": sample.platform_product_id},
        )
        _assert_index_shaped(pid_plan)


def test_ingest_job_is_gone_from_the_queue_when_done(migrated_instance):
    # A sanity companion: a completed ingest leaves no claimable work behind.
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    maker = build_sessionmaker(engine)
    with maker() as db:
        job = queue.enqueue(db, store_id=seeded.store_id, kind="ingest", payload={"mode": "full"})
        job.state = "running"
        db.commit()
        run_ingest(db, job, MockShopifyAdapter(transport=MockShopifyTransport(page_size=50)))
    with maker() as db:
        claimable = queue.claim_job(db, kinds=["ingest"])
        assert claimable is None
        db.rollback()
