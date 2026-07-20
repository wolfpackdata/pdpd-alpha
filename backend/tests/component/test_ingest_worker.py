"""The catalog ingest worker end to end over a real per-instance Postgres (spec 01/02).

Exercises the queue semantics the issue names: a full ingest builds the identifier index; two
workers contend on ``FOR UPDATE SKIP LOCKED`` without double-claiming; a mid-catalog crash
resumes without duplicate rows; an exhausted rate budget pauses (never overspends) and resumes;
and a reconciliation re-page is idempotent. The reconciliation sweep's enqueue/coalesce is here too.
"""

from __future__ import annotations

import pytest
from seed import seed_connected_store
from sqlalchemy import func, select

from pdpd.adapters.normalized import CatalogItem
from pdpd.adapters.rate_budget import FixedRateBudget, UnlimitedRateBudget
from pdpd.adapters.shopify.adapter import MockShopifyAdapter
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.jobs import Job
from pdpd.db.session import build_sessionmaker
from pdpd.workers import queue
from pdpd.workers.ingest import run_ingest
from pdpd.workers.runtime import Worker
from pdpd.workers.sweep import enqueue_reconciliation_sweep

pytestmark = pytest.mark.component


# --- helpers ---------------------------------------------------------------------------------
def _gather_items(adapter: MockShopifyAdapter) -> list[CatalogItem]:
    items: list[CatalogItem] = []
    cursor: str | None = None
    while True:
        page = adapter.list_catalog(cursor)
        items.extend(page.items)
        if page.next_cursor is None:
            break
        cursor = page.next_cursor
    return items


def _distinct_identities(items: list[CatalogItem]) -> set[tuple[str, str]]:
    return {(i.platform_product_id, i.platform_variant_id or "") for i in items}


def _pdp_count(engine, store_id) -> int:
    maker = build_sessionmaker(engine)
    with maker() as db:
        return int(
            db.scalar(select(func.count()).select_from(Pdp).where(Pdp.store_id == store_id)) or 0
        )


def _enqueue_ingest(engine, store_id, *, mode: str = "full") -> None:
    maker = build_sessionmaker(engine)
    with maker() as db:
        queue.enqueue(db, store_id=store_id, kind="ingest", payload={"mode": mode})
        db.commit()


# --- full ingest builds the identifier index -------------------------------------------------
def test_full_ingest_builds_the_identifier_index(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    _enqueue_ingest(engine, seeded.store_id)

    expected = _distinct_identities(_gather_items(MockShopifyAdapter()))

    worker = Worker(engine)
    processed = 0
    while worker.run_once():
        processed += 1
    assert processed == 1  # exactly one ingest job, done in a single claim

    # Every catalog identity landed as exactly one pdp row (the omnibox index).
    maker = build_sessionmaker(engine)
    with maker() as db:
        rows = db.scalars(select(Pdp).where(Pdp.store_id == seeded.store_id)).all()
        assert len(rows) == len(expected)
        assert {(r.platform_product_id, r.platform_variant_id or "") for r in rows} == expected
        # Identifiers are populated — a row with a SKU carries it, URLs are indexed.
        assert any(r.sku for r in rows)
        assert any(r.url for r in rows)

        job = db.scalar(select(Job).where(Job.store_id == seeded.store_id, Job.kind == "ingest"))
        assert job.state == "succeeded"
        assert job.item_cursor is None
        assert job.progress["phase"] == "done"
        assert job.progress["items_upserted"] == len(expected)


# --- SKIP LOCKED: two workers never double-claim ---------------------------------------------
def test_skip_locked_prevents_double_claim(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    # Two pending jobs so two concurrent claimers can each make progress on a *different* one.
    _enqueue_ingest(engine, seeded.store_id)
    _enqueue_ingest(engine, seeded.store_id)

    maker = build_sessionmaker(engine)
    s1, s2 = maker(), maker()
    try:
        j1 = queue.claim_job(s1, kinds=["ingest"])  # locks its row (not yet committed)
        j2 = queue.claim_job(s2, kinds=["ingest"])  # SKIP LOCKED → the *other* row
        assert j1 is not None and j2 is not None
        assert j1.id != j2.id  # never the same job

        # With both pending rows locked, a third claimer finds nothing to take.
        s3 = maker()
        try:
            assert queue.claim_job(s3, kinds=["ingest"]) is None
        finally:
            s3.rollback()
            s3.close()
    finally:
        s1.rollback()
        s2.rollback()
        s1.close()
        s2.close()


# --- resume after a kill, no duplicate rows --------------------------------------------------
class _KillAfterPages:
    """An adapter wrapper that raises after ``kill_after`` ``list_catalog`` calls — a crash."""

    def __init__(self, inner: MockShopifyAdapter, kill_after: int) -> None:
        self._inner = inner
        self._kill_after = kill_after
        self._calls = 0

    def list_catalog(self, cursor):
        if self._calls >= self._kill_after:
            raise RuntimeError("simulated worker kill mid-catalog")
        self._calls += 1
        return self._inner.list_catalog(cursor)


def test_resume_after_kill_produces_no_duplicate_rows(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    _enqueue_ingest(engine, seeded.store_id)
    expected = _distinct_identities(_gather_items(MockShopifyAdapter()))

    maker = build_sessionmaker(engine)

    # First pass: a worker that dies after 2 committed pages.
    with maker() as db:
        job = db.scalar(select(Job).where(Job.store_id == seeded.store_id))
        job.state = "running"
        db.commit()
        killer = _KillAfterPages(
            MockShopifyAdapter(transport=MockShopifyTransport(page_size=10)), 2
        )
        with pytest.raises(RuntimeError):
            run_ingest(db, job, killer)

    # The crash left partial-but-committed progress and a resume cursor.
    with maker() as db:
        job = db.scalar(select(Job).where(Job.store_id == seeded.store_id))
        assert job.state == "running"
        assert job.item_cursor is not None
        partial = _pdp_count(engine, seeded.store_id)
        assert 0 < partial < len(expected)

    # Second pass: resume from the cursor with a healthy adapter → completes, no duplicates.
    with maker() as db:
        job = db.scalar(select(Job).where(Job.store_id == seeded.store_id))
        outcome = run_ingest(
            db, job, MockShopifyAdapter(transport=MockShopifyTransport(page_size=10))
        )
        assert outcome.state == "succeeded"

    with maker() as db:
        rows = db.scalars(select(Pdp).where(Pdp.store_id == seeded.store_id)).all()
        assert len(rows) == len(expected)  # no duplicate rows despite reprocessing
        assert {(r.platform_product_id, r.platform_variant_id or "") for r in rows} == expected


# --- rate budget honored: pause, never overspend, then resume --------------------------------
def test_rate_budget_pauses_without_overspending_then_resumes(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    _enqueue_ingest(engine, seeded.store_id)
    expected = _distinct_identities(_gather_items(MockShopifyAdapter()))

    maker = build_sessionmaker(engine)

    # A budget of 2 list_catalog calls: two pages ingest, the third trips the budget.
    budget = FixedRateBudget(2)
    with maker() as db:
        job = db.scalar(select(Job).where(Job.store_id == seeded.store_id))
        job.state = "running"
        db.commit()
        adapter = MockShopifyAdapter(budget, transport=MockShopifyTransport(page_size=10))
        outcome = run_ingest(db, job, adapter)

    assert outcome.state == "paused"
    assert budget.remaining == 0  # spent exactly the budget, never over it

    with maker() as db:
        job = db.scalar(select(Job).where(Job.store_id == seeded.store_id))
        assert job.state == "paused"
        assert job.item_cursor is not None
        assert job.progress["phase"] == "rate_budget_paused"
        partial = _pdp_count(engine, seeded.store_id)
        assert 0 < partial < len(expected)

    # Resume with a refilled budget → completes, still no duplicates.
    with maker() as db:
        job = db.scalar(select(Job).where(Job.store_id == seeded.store_id))
        job.state = "running"
        db.flush()
        adapter = MockShopifyAdapter(
            UnlimitedRateBudget(), transport=MockShopifyTransport(page_size=10)
        )
        outcome = run_ingest(db, job, adapter)
        assert outcome.state == "succeeded"

    assert _pdp_count(engine, seeded.store_id) == len(expected)


# --- reconciliation: a re-page is idempotent -------------------------------------------------
def test_reconcile_repage_is_idempotent(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    _enqueue_ingest(engine, seeded.store_id)
    expected = _distinct_identities(_gather_items(MockShopifyAdapter()))

    worker = Worker(engine)
    while worker.run_once():
        pass
    assert _pdp_count(engine, seeded.store_id) == len(expected)

    # A reconciliation sweep enqueues a reconcile ingest; running it must not duplicate rows.
    maker = build_sessionmaker(engine)
    with maker() as db:
        jobs = enqueue_reconciliation_sweep(db)
        assert len(jobs) == 1
        assert jobs[0].payload["mode"] == "reconcile"
        db.commit()

    while worker.run_once():
        pass
    assert _pdp_count(engine, seeded.store_id) == len(expected)  # idempotent re-page


# --- reconciliation sweep enqueues per store and coalesces -----------------------------------
def test_reconciliation_sweep_enqueues_per_connected_store_and_coalesces(migrated_instance):
    engine = migrated_instance.engine
    a = seed_connected_store(engine, email="a@seed.example")
    b = seed_connected_store(engine, email="b@seed.example")

    maker = build_sessionmaker(engine)
    with maker() as db:
        first = enqueue_reconciliation_sweep(db)
        db.commit()
        assert {j.store_id for j in first} == {a.store_id, b.store_id}

    # A second sweep while the first jobs are still pending coalesces onto them (no duplicates).
    with maker() as db:
        second = enqueue_reconciliation_sweep(db)
        db.commit()
        assert {j.id for j in second} == {j.id for j in first}
        total = int(db.scalar(select(func.count()).select_from(Job).where(Job.kind == "ingest")))
        assert total == 2  # one per store, not four
