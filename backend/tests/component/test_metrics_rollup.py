"""Component: the ROI rollup cache — precomputed, honest, and job-driven (FR-7, issue #65).

The rollup is what keeps the store-level surface off the O(catalog) recompute path. These tests
hold: a rollup pass parks one row per tracked SKU/window with the same answer the live per-SKU
path computes; a tracked SKU with no data still gets a row (honest *not enough data*, not a hidden
one); the pass is idempotent; and the metrics ingest job runs the pass at its tail so the cache is
fresh after an ingest.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from seed import seed_connected_store
from sqlalchemy import select

from pdpd.db.models.catalog import Pdp
from pdpd.db.models.metrics import MetricsBaseline, MetricsObservation, MetricsRollup
from pdpd.db.session import build_sessionmaker
from pdpd.stores import metrics_rollup, tracked_sku
from pdpd.stores.metrics_delta import DELTA_OK

pytestmark = pytest.mark.component

_NOW = dt.datetime(2026, 7, 20, 12, 0, tzinfo=dt.UTC)


def _add_pdp(db, store_id, *, sku: str) -> Pdp:
    pdp = Pdp(store_id=store_id, platform_product_id=f"gid://shopify/Product/{sku}", sku=sku)
    db.add(pdp)
    db.flush()
    return pdp


def _track(db, store_id, pdp_id) -> None:
    tracked_sku.track_pdpd_published(
        db, store_id=store_id, pdp_id=pdp_id, at=_NOW - dt.timedelta(days=1)
    )


def _add_observation(db, store_id, pdp_id, *, sku, window, kpis, observed_at=_NOW) -> None:
    db.add(
        MetricsObservation(
            store_id=store_id,
            pdp_id=pdp_id,
            sku=sku,
            window=window,
            source_report_id=f"rpt-{window}-{uuid.uuid4()}",
            observed_at=observed_at,
            kpis=kpis,
            supplied_kpis=sorted(kpis),
        )
    )
    db.flush()


def _add_baseline(db, store_id, pdp_id, *, sku, snapshot) -> None:
    db.add(
        MetricsBaseline(
            store_id=store_id, pdp_id=pdp_id, sku=sku, snapshot=snapshot, supplied_kpis={}
        )
    )
    db.flush()


def test_refresh_rolls_up_the_tracked_population(migrated_instance):
    """One row per tracked SKU per window, carrying the same Δ the live path computes."""
    store = seed_connected_store(migrated_instance.engine, email="rollup-basic@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, store.store_id, sku="RU-1")
        _track(db, store.store_id, pdp.id)
        _add_baseline(db, store.store_id, pdp.id, sku="RU-1", snapshot={"30d": {"units": 100}})
        _add_observation(db, store.store_id, pdp.id, sku="RU-1", window="30d", kpis={"units": 150})
        db.commit()

        result = metrics_rollup.refresh_rollups(db, store_id=store.store_id, now=_NOW)
        db.commit()
        assert result.pdps == 1
        assert result.rows_written == 3  # 30/90/365

        row = metrics_rollup.rollup_for(db, store_id=store.store_id, pdp_id=pdp.id, window="30d")
        assert row is not None and row.sku == "RU-1"
        assert row.deltas["units"]["state"] == DELTA_OK
        assert row.deltas["units"]["delta_pct"] == 50.0
        assert row.current_source_report_id is not None
        # a window with no observation still lands a row — honestly empty, not hidden
        year = metrics_rollup.rollup_for(db, store_id=store.store_id, pdp_id=pdp.id, window="365d")
        assert year is not None and year.deltas == {} and year.current_observed_at is None


def test_tracked_sku_without_data_still_gets_rows(migrated_instance):
    """A tracked SKU with no baseline and no observation is *tracked, not enough data yet*."""
    store = seed_connected_store(migrated_instance.engine, email="rollup-empty@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, store.store_id, sku="EM-1")
        _track(db, store.store_id, pdp.id)
        db.commit()

        metrics_rollup.refresh_rollups(db, store_id=store.store_id, now=_NOW)
        db.commit()
        rows = metrics_rollup.store_rollups(db, store_id=store.store_id, window="30d")
        assert len(rows) == 1
        assert rows[0].deltas == {}
        assert rows[0].current_observed_at is None


def test_untracked_sku_is_not_rolled_up(migrated_instance):
    """The rollup follows the tracked population — a SKU that left it drops off the cache."""
    store = seed_connected_store(migrated_instance.engine, email="rollup-untracked@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        tracked_pdp = _add_pdp(db, store.store_id, sku="IN-1")
        _track(db, store.store_id, tracked_pdp.id)
        untracked = _add_pdp(db, store.store_id, sku="OUT-1")
        _add_observation(
            db, store.store_id, untracked.id, sku="OUT-1", window="30d", kpis={"units": 9}
        )
        db.commit()

        metrics_rollup.refresh_rollups(db, store_id=store.store_id, now=_NOW)
        db.commit()
        rolled = {
            r.pdp_id
            for r in metrics_rollup.store_rollups(db, store_id=store.store_id, window="30d")
        }
        assert tracked_pdp.id in rolled
        assert untracked.id not in rolled


def test_refresh_is_idempotent_and_upserts(migrated_instance):
    """A second pass overwrites rather than duplicating — one row per (pdp, window), ever."""
    store = seed_connected_store(migrated_instance.engine, email="rollup-idem@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, store.store_id, sku="ID-1")
        _track(db, store.store_id, pdp.id)
        _add_baseline(db, store.store_id, pdp.id, sku="ID-1", snapshot={"30d": {"units": 100}})
        _add_observation(db, store.store_id, pdp.id, sku="ID-1", window="30d", kpis={"units": 120})
        db.commit()

        metrics_rollup.refresh_rollups(db, store_id=store.store_id, now=_NOW)
        db.commit()
        # a new, later snapshot restates the window; the next pass must reflect it
        _add_observation(
            db,
            store.store_id,
            pdp.id,
            sku="ID-1",
            window="30d",
            kpis={"units": 200},
            observed_at=_NOW + dt.timedelta(hours=1),
        )
        db.commit()
        metrics_rollup.refresh_rollups(
            db, store_id=store.store_id, now=_NOW + dt.timedelta(hours=2)
        )
        db.commit()

        count = db.scalar(
            select(MetricsRollup).where(
                MetricsRollup.pdp_id == pdp.id, MetricsRollup.window == "30d"
            )
        )
        total = len(
            db.scalars(
                select(MetricsRollup).where(
                    MetricsRollup.pdp_id == pdp.id, MetricsRollup.window == "30d"
                )
            ).all()
        )
        assert total == 1  # upsert, never a duplicate
        assert count.deltas["units"]["delta_pct"] == 100.0  # 200 vs 100


def test_store_rollups_paging_is_stable(migrated_instance):
    """The store list pages by pdp_id — stable, non-overlapping slices."""
    store = seed_connected_store(migrated_instance.engine, email="rollup-page@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        for i in range(5):
            pdp = _add_pdp(db, store.store_id, sku=f"PG-{i}")
            _track(db, store.store_id, pdp.id)
        db.commit()
        metrics_rollup.refresh_rollups(db, store_id=store.store_id, now=_NOW)
        db.commit()

        page1 = metrics_rollup.store_rollups(
            db, store_id=store.store_id, window="30d", limit=2, offset=0
        )
        page2 = metrics_rollup.store_rollups(
            db, store_id=store.store_id, window="30d", limit=2, offset=2
        )
        page3 = metrics_rollup.store_rollups(
            db, store_id=store.store_id, window="30d", limit=2, offset=4
        )
        ids = [r.pdp_id for r in page1 + page2 + page3]
        assert len(ids) == 5 and len(set(ids)) == 5  # every SKU once, no overlap
        assert ids == sorted(ids)  # ordered by pdp_id


def test_metrics_job_runs_the_rollup_at_its_tail(migrated_instance):
    """After an ingest job succeeds, the rollup cache is populated (the freshness path)."""
    from pdpd.adapters.normalized import ReportResult, ReportRow, ReportWindow
    from pdpd.db.models.jobs import Job
    from pdpd.workers.metrics import run_metrics_ingest

    store = seed_connected_store(migrated_instance.engine, email="rollup-job@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, store.store_id, sku="JOB-1")
        _track(db, store.store_id, pdp.id)
        _add_baseline(db, store.store_id, pdp.id, sku="JOB-1", snapshot={"30d": {"units": 40}})
        job = Job(store_id=store.store_id, kind="metrics", state="running", payload={})
        db.add(job)
        db.commit()
        job_id = job.id

    class _Adapter:
        def read_reports(self, skus, window):
            if window == ReportWindow.DAYS_30 and "JOB-1" in skus:
                return ReportResult(
                    window=window,
                    rows=(
                        ReportRow(
                            sku="JOB-1", revenue=None, units=60, traffic=None, conversion_rate=None
                        ),
                    ),
                    supplied_kpis=frozenset({"units"}),
                    report_id="rpt-job-30",
                )
            return ReportResult(window=window, rows=(), supplied_kpis=frozenset(), report_id=None)

    with build_sessionmaker(migrated_instance.engine)() as db:
        job = db.get(Job, job_id)
        outcome = run_metrics_ingest(db, job, _Adapter())
        assert outcome.state == "succeeded"

    with build_sessionmaker(migrated_instance.engine)() as db:
        row = metrics_rollup.rollup_for(db, store_id=store.store_id, pdp_id=pdp.id, window="30d")
        assert row is not None
        assert row.deltas["units"]["state"] == DELTA_OK
        assert row.deltas["units"]["delta_pct"] == 50.0  # 60 vs 40
