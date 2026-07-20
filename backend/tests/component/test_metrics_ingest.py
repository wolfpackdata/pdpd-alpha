"""Platform-report ingestion end to end over a real per-instance Postgres (issue #63).

Exercises the properties the issue names for M5 unit 1: observations carry source-report
provenance and only declared+returned KPIs (fidelity over completeness); re-ingesting a window
never double-counts; a restated report appends a new snapshot without mutating history; a thin
platform never yields a KPI it did not declare; a missing window records nothing; and the job is
rate-budget-compliant and resumable (a pause or a crash never double-counts on resume).

The catalog ingest runs first to populate the ``pdp`` rows a report read attributes to — the same
adapter/worker machinery M1 shipped, reused here as the setup.
"""

from __future__ import annotations

import pytest
from seed import seed_connected_store
from sqlalchemy import func, select

from pdpd.adapters.normalized import ReportWindow
from pdpd.adapters.rate_budget import FixedRateBudget, UnlimitedRateBudget
from pdpd.adapters.shopify.adapter import MockShopifyAdapter
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.db.models.jobs import Job
from pdpd.db.models.metrics import MetricsObservation
from pdpd.db.session import build_sessionmaker
from pdpd.stores import metrics as metrics_store
from pdpd.workers import queue
from pdpd.workers.ingest import run_ingest
from pdpd.workers.metrics import run_metrics_ingest

pytestmark = pytest.mark.component

_WINDOWS = ("30d", "90d", "365d")


# --- setup helpers ---------------------------------------------------------------------------
def _ingest_catalog(engine, store_id) -> None:
    """Populate the store's ``pdp`` rows via a full catalog ingest (the report-read keys)."""
    maker = build_sessionmaker(engine)
    with maker() as db:
        job = queue.enqueue(db, store_id=store_id, kind="ingest", payload={"mode": "full"})
        db.commit()
        job = db.get(Job, job.id)
        run_ingest(db, job, MockShopifyAdapter())


def _sku_targets(engine, store_id):
    maker = build_sessionmaker(engine)
    with maker() as db:
        return metrics_store.resolve_sku_targets(db, store_id)


def _enqueue_metrics(engine, store_id, payload=None):
    maker = build_sessionmaker(engine)
    with maker() as db:
        job = queue.ensure_metrics_job(db, store_id=store_id, payload=payload)
        db.commit()
        return job.id


def _run_metrics_job(engine, job_id, adapter):
    maker = build_sessionmaker(engine)
    with maker() as db:
        job = db.get(Job, job_id)
        return run_metrics_ingest(db, job, adapter)


def _observation_count(engine, store_id) -> int:
    maker = build_sessionmaker(engine)
    with maker() as db:
        return int(
            db.scalar(
                select(func.count())
                .select_from(MetricsObservation)
                .where(MetricsObservation.store_id == store_id)
            )
            or 0
        )


def _expected_pairs(adapter, targets, windows=_WINDOWS) -> set[tuple[str, str]]:
    """The (sku, window) pairs that *should* produce an observation, derived from the adapter.

    Mirrors the honesty projection independently of the worker: a pair counts only when the
    window's report returned the SKU *and* at least one declared KPI carried a value.
    """
    skus = tuple(t.sku for t in targets)
    pairs: set[tuple[str, str]] = set()
    for w in windows:
        window = ReportWindow(w)
        result = adapter.read_reports(skus, window)
        if result.report_id is None:
            continue
        for row in result.rows:
            if metrics_store.observation_kpis(row, result.supplied_kpis):
                pairs.add((row.sku, w))
    return pairs


@pytest.fixture
def connected_store(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    _ingest_catalog(engine, seeded.store_id)
    return engine, seeded.store_id


# --- provenance + fidelity -------------------------------------------------------------------
def test_ingest_records_observations_with_source_report_provenance(connected_store) -> None:
    engine, store_id = connected_store
    targets = _sku_targets(engine, store_id)
    expected = _expected_pairs(MockShopifyAdapter(), targets)

    job_id = _enqueue_metrics(engine, store_id)
    outcome = _run_metrics_job(engine, job_id, MockShopifyAdapter())
    assert outcome.state == "succeeded"

    maker = build_sessionmaker(engine)
    with maker() as db:
        rows = db.scalars(
            select(MetricsObservation).where(MetricsObservation.store_id == store_id)
        ).all()
        # Exactly one row per (sku, window) that had data — nothing for absent sku/window pairs.
        assert {(r.sku, r.window) for r in rows} == expected
        assert len(rows) == len(expected)
        for r in rows:
            assert r.source_report_id  # every row records the platform report it mirrors
            assert r.source_report_id == f"rpt-{r.window}-v0"
            assert r.kpis  # never an empty snapshot
            assert set(r.supplied_kpis) == {"revenue", "units", "traffic", "conversion_rate"}


def test_absent_sku_windows_are_absent_not_zero(connected_store) -> None:
    engine, store_id = connected_store
    # FP-000-0 (index 0) has no recent sales → absent from 30d/90d, present in 365d.
    targets = {t.sku: t.pdp_id for t in _sku_targets(engine, store_id)}
    pdp_id = targets["FP-000-0"]

    job_id = _enqueue_metrics(engine, store_id)
    _run_metrics_job(engine, job_id, MockShopifyAdapter())

    maker = build_sessionmaker(engine)
    with maker() as db:
        for window in ("30d", "90d"):
            assert (
                metrics_store.current_observation(
                    db, store_id=store_id, pdp_id=pdp_id, window=window
                )
                is None  # no row invented for a window the platform didn't report this SKU in
            )
        assert (
            metrics_store.current_observation(db, store_id=store_id, pdp_id=pdp_id, window="365d")
            is not None
        )


# --- idempotency -----------------------------------------------------------------------------
def test_reingest_never_double_counts(connected_store) -> None:
    engine, store_id = connected_store
    targets = _sku_targets(engine, store_id)
    expected = len(_expected_pairs(MockShopifyAdapter(), targets))

    first = _run_metrics_job(engine, _enqueue_metrics(engine, store_id), MockShopifyAdapter())
    assert first.observations_written == expected
    assert _observation_count(engine, store_id) == expected

    # A second, independent scheduled run over the same (unchanged) reports adds nothing.
    second = _run_metrics_job(engine, _enqueue_metrics(engine, store_id), MockShopifyAdapter())
    assert second.observations_written == 0
    assert _observation_count(engine, store_id) == expected


# --- restatement -----------------------------------------------------------------------------
def test_restatement_appends_a_snapshot_without_mutating_history(connected_store) -> None:
    engine, store_id = connected_store
    pdp_by_sku = {t.sku: t.pdp_id for t in _sku_targets(engine, store_id)}
    pdp_id = pdp_by_sku["FP-001-0"]  # present in every window

    # First read: the original 90d report.
    transport = MockShopifyTransport(restate_windows={"90d"})
    adapter = MockShopifyAdapter(transport=transport)
    _run_metrics_job(engine, _enqueue_metrics(engine, store_id), adapter)

    maker = build_sessionmaker(engine)
    with maker() as db:
        original = metrics_store.current_observation(
            db, store_id=store_id, pdp_id=pdp_id, window="90d"
        )
        assert original is not None
        original_units = original.kpis["units"]
        original_report = original.source_report_id
        count_before = _observation_count(engine, store_id)

    # The platform restates the 90d window, then pdpd re-reads on its next scheduled run.
    transport.restate("90d")
    second = _run_metrics_job(engine, _enqueue_metrics(engine, store_id), adapter)
    assert second.observations_written > 0  # the restated 90d snapshots landed

    with maker() as db:
        history = metrics_store.observation_history(
            db, store_id=store_id, pdp_id=pdp_id, window="90d"
        )
        # History grew — the original snapshot is still there, untouched, beside the restatement.
        assert len(history) == 2
        assert history[0].source_report_id == original_report
        assert history[0].kpis["units"] == original_units  # the old row was never mutated

        # The mirror now reflects the restated report — a new source id and moved numbers.
        current = metrics_store.current_observation(
            db, store_id=store_id, pdp_id=pdp_id, window="90d"
        )
        assert current is not None
        assert current.source_report_id == "rpt-90d-v1" != original_report
        assert current.kpis["units"] >= original_units

    # Only the 90d rows were re-appended; 30d/365d were unchanged reports → no duplicates there.
    with maker() as db:
        per_window = dict(
            db.execute(
                select(MetricsObservation.window, func.count())
                .where(
                    MetricsObservation.store_id == store_id,
                    MetricsObservation.pdp_id == pdp_id,
                )
                .group_by(MetricsObservation.window)
            ).all()
        )
    assert per_window["30d"] == 1 and per_window["365d"] == 1 and per_window["90d"] == 2
    assert _observation_count(engine, store_id) > count_before


# --- KPI subset honesty ----------------------------------------------------------------------
def test_thin_platform_never_records_an_undeclared_kpi(connected_store) -> None:
    engine, store_id = connected_store
    # A platform that reports revenue + units only.
    thin = MockShopifyAdapter(transport=MockShopifyTransport(report_kpis={"revenue", "units"}))

    _run_metrics_job(engine, _enqueue_metrics(engine, store_id), thin)

    maker = build_sessionmaker(engine)
    with maker() as db:
        rows = db.scalars(
            select(MetricsObservation).where(MetricsObservation.store_id == store_id)
        ).all()
        assert rows  # something landed
        for r in rows:
            assert set(r.supplied_kpis) == {"revenue", "units"}
            # The stored bag carries only declared KPIs — never a fabricated traffic/conversion.
            assert set(r.kpis) <= {"revenue", "units"}
            assert "traffic" not in r.kpis
            assert "conversion_rate" not in r.kpis


# --- missing window --------------------------------------------------------------------------
def test_missing_window_records_nothing_for_that_window(connected_store) -> None:
    engine, store_id = connected_store
    adapter = MockShopifyAdapter(transport=MockShopifyTransport(missing_report_windows={"365d"}))

    _run_metrics_job(engine, _enqueue_metrics(engine, store_id), adapter)

    maker = build_sessionmaker(engine)
    with maker() as db:
        windows = set(
            db.scalars(
                select(MetricsObservation.window).where(MetricsObservation.store_id == store_id)
            ).all()
        )
    assert "365d" not in windows  # the absent window mirrored nothing
    assert {"30d", "90d"} <= windows  # the served windows still ingested


# --- rate-budget compliance + resume ---------------------------------------------------------
def test_rate_budget_pauses_without_overspending_then_resumes(connected_store) -> None:
    engine, store_id = connected_store
    targets = _sku_targets(engine, store_id)
    expected = len(_expected_pairs(MockShopifyAdapter(), targets))

    # Small batches so the run makes several reads; a budget of 5 trips mid-run.
    job_id = _enqueue_metrics(engine, store_id, payload={"batch_size": 10})
    budget = FixedRateBudget(5)
    paused = _run_metrics_job(
        engine, job_id, MockShopifyAdapter(budget, transport=MockShopifyTransport())
    )
    assert paused.state == "paused"
    assert budget.remaining == 0  # spent exactly the budget, never over it

    maker = build_sessionmaker(engine)
    with maker() as db:
        job = db.get(Job, job_id)
        assert job.state == "paused"
        assert job.item_cursor is not None
        assert 0 < _observation_count(engine, store_id) < expected

    # Resume the same job with a refilled budget → completes, no duplicates.
    with maker() as db:
        job = db.get(Job, job_id)
        job.state = "running"
        db.flush()
        outcome = run_metrics_ingest(
            db, job, MockShopifyAdapter(UnlimitedRateBudget(), transport=MockShopifyTransport())
        )
    assert outcome.state == "succeeded"
    assert _observation_count(engine, store_id) == expected  # resume double-counted nothing


# --- resume after a crash --------------------------------------------------------------------
class _KillAfterReads:
    """An adapter wrapper that raises after ``kill_after`` ``read_reports`` calls — a crash."""

    def __init__(self, inner: MockShopifyAdapter, kill_after: int) -> None:
        self._inner = inner
        self._kill_after = kill_after
        self._calls = 0

    def read_reports(self, skus, window):
        if self._calls >= self._kill_after:
            raise RuntimeError("simulated worker kill mid-report-ingest")
        self._calls += 1
        return self._inner.read_reports(skus, window)


def test_resume_after_crash_produces_no_duplicate_observations(connected_store) -> None:
    engine, store_id = connected_store
    targets = _sku_targets(engine, store_id)
    expected = len(_expected_pairs(MockShopifyAdapter(), targets))

    job_id = _enqueue_metrics(engine, store_id, payload={"batch_size": 10})
    maker = build_sessionmaker(engine)

    # First pass: a worker that dies after 3 committed batches.
    with maker() as db:
        job = db.get(Job, job_id)
        job.state = "running"
        db.commit()
        killer = _KillAfterReads(MockShopifyAdapter(transport=MockShopifyTransport()), 3)
        with pytest.raises(RuntimeError):
            run_metrics_ingest(db, job, killer)  # type: ignore[arg-type]

    with maker() as db:
        job = db.get(Job, job_id)
        assert job.item_cursor is not None
        assert 0 < _observation_count(engine, store_id) < expected

    # Second pass: resume from the cursor with a healthy adapter → completes, no duplicates.
    with maker() as db:
        job = db.get(Job, job_id)
        outcome = run_metrics_ingest(db, job, MockShopifyAdapter(transport=MockShopifyTransport()))
        assert outcome.state == "succeeded"
    assert _observation_count(engine, store_id) == expected
