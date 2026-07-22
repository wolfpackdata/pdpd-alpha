"""Tracked-SKU population and metrics-baseline capture, over a real per-instance Postgres (#64).

Covers what M5 unit 2 claims: the R8 population is recorded as temporal membership (entry and exit
are a matter of record, never a silent rewrite); a ``pdpd_published`` SKU never leaves the
population when its sale window rolls; the sale signal is read honestly from the ingested mirror
(a window no longer than the tier lookback, a positive sale); the metrics baseline is captured once
and is immutable at the database layer; the free-tier honesty rule holds (only a verified paste
yields a baseline and a tracked SKU); and a tier change re-evaluates the population without
disturbing any captured baseline.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from seed import seed_connected_store
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from pdpd.adapters.normalized import Money, ReportResult, ReportRow, ReportWindow
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.identity import Store
from pdpd.db.models.metrics import MetricsObservation
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.stores import metrics_baseline as baseline_service
from pdpd.stores import tracked_sku as tracked
from pdpd.workers.metrics import refresh_population

pytestmark = pytest.mark.component

_NOW = dt.datetime(2026, 7, 20, 12, 0, tzinfo=dt.UTC)


# --- seeding helpers -------------------------------------------------------------------------
def _seed(engine, *, tier: str | None = None):
    seeded = seed_connected_store(engine)
    if tier is not None:
        with build_sessionmaker(engine)() as db:
            db.get(Store, seeded.store_id).tier = tier
            db.commit()
    return seeded.store_id, seeded.user_id


def _add_pdp(engine, store_id, *, sku: str | None = None, gid: str | None = None) -> uuid.UUID:
    with build_sessionmaker(engine)() as db:
        pdp = Pdp(
            store_id=store_id,
            platform_product_id=gid or f"gid://shopify/Product/{uuid.uuid4()}",
            sku=sku,
        )
        db.add(pdp)
        db.commit()
        return pdp.id


def _add_observation(engine, store_id, pdp_id, *, sku, window, kpis, observed_at=_NOW) -> None:
    with build_sessionmaker(engine)() as db:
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
        db.commit()


def _add_published_version(engine, store_id, pdp_id) -> None:
    with build_sessionmaker(engine)() as db:
        db.add(
            PdpVersion(
                store_id=store_id,
                pdp_id=pdp_id,
                content_hash="0" * 64,
                fields={"description": "x"},
                kind="published",
                provenance="pdpd_push",
            )
        )
        db.commit()


# --- a stub report adapter for baseline snapshots --------------------------------------------
class _StubReportAdapter:
    """A minimal adapter that answers ``read_reports`` from a per-window script — no cluster/HTTP.

    ``per_window`` maps a window string to ``(rows_by_sku, supplied_kpis, report_id)``; a window
    absent from the map serves no report (``report_id=None``) — the honest "absent" the snapshot
    must record as a missing window rather than a zero.
    """

    def __init__(self, per_window: dict[str, tuple[dict[str, ReportRow], set[str], str]]) -> None:
        self._per_window = per_window

    def read_reports(self, skus: tuple[str, ...], window: ReportWindow) -> ReportResult:
        entry = self._per_window.get(window.value)
        if entry is None:
            return ReportResult(window=window, rows=(), supplied_kpis=frozenset(), report_id=None)
        rows_by_sku, supplied, report_id = entry
        rows = tuple(rows_by_sku[s] for s in skus if s in rows_by_sku)
        return ReportResult(
            window=window, rows=rows, supplied_kpis=frozenset(supplied), report_id=report_id
        )


# --- reconcile: entry, exit, reason change, idempotency --------------------------------------
def test_reconcile_records_entry_and_is_idempotent(migrated_instance):
    engine = migrated_instance.engine
    store_id, _ = _seed(engine)
    p1, p2 = _add_pdp(engine, store_id, sku="A"), _add_pdp(engine, store_id, sku="B")

    with build_sessionmaker(engine)() as db:
        change = tracked.reconcile_population(
            db,
            store_id=store_id,
            resolved={p1: tracked.SOLD_WINDOW, p2: tracked.PDPD_PUBLISHED},
            at=_NOW,
        )
        db.commit()
        assert set(change.entered) == {p1, p2}
        assert tracked.tracked_reason(db, store_id=store_id, pdp_id=p1) == tracked.SOLD_WINDOW
        assert tracked.tracked_reason(db, store_id=store_id, pdp_id=p2) == tracked.PDPD_PUBLISHED

    # A re-run over an unchanged desired population writes nothing.
    with build_sessionmaker(engine)() as db:
        change = tracked.reconcile_population(
            db,
            store_id=store_id,
            resolved={p1: tracked.SOLD_WINDOW, p2: tracked.PDPD_PUBLISHED},
            at=_NOW + dt.timedelta(days=1),
        )
        db.commit()
        assert change.touched is False
        assert len(tracked.population_history(db, store_id=store_id, pdp_id=p1)) == 1


def test_reconcile_records_exit_without_deleting_history(migrated_instance):
    engine = migrated_instance.engine
    store_id, _ = _seed(engine)
    p1 = _add_pdp(engine, store_id, sku="A")

    with build_sessionmaker(engine)() as db:
        tracked.reconcile_population(
            db, store_id=store_id, resolved={p1: tracked.SOLD_WINDOW}, at=_NOW
        )
        db.commit()

    # The window rolls, the SKU is no longer in the desired population — it exits.
    with build_sessionmaker(engine)() as db:
        change = tracked.reconcile_population(
            db, store_id=store_id, resolved={}, at=_NOW + dt.timedelta(days=40)
        )
        db.commit()
        assert change.exited == (p1,)
        assert tracked.is_tracked(db, store_id=store_id, pdp_id=p1) is False
        history = tracked.population_history(db, store_id=store_id, pdp_id=p1)
        assert len(history) == 1  # the interval is closed, not deleted
        assert history[0].until is not None


def test_reason_change_closes_the_old_interval_and_opens_a_new_one(migrated_instance):
    engine = migrated_instance.engine
    store_id, _ = _seed(engine)
    p1 = _add_pdp(engine, store_id, sku="A")

    with build_sessionmaker(engine)() as db:
        tracked.reconcile_population(
            db, store_id=store_id, resolved={p1: tracked.SOLD_WINDOW}, at=_NOW
        )
        db.commit()

    with build_sessionmaker(engine)() as db:
        change = tracked.track_pdpd_published(
            db, store_id=store_id, pdp_id=p1, at=_NOW + dt.timedelta(days=1)
        )
        db.commit()
        assert change.reason == tracked.PDPD_PUBLISHED
        history = tracked.population_history(db, store_id=store_id, pdp_id=p1)
        assert [h.reason for h in history] == [tracked.SOLD_WINDOW, tracked.PDPD_PUBLISHED]
        assert history[0].until is not None  # the sold_window interval was closed, not rewritten
        assert history[1].until is None
        assert tracked.tracked_reason(db, store_id=store_id, pdp_id=p1) == tracked.PDPD_PUBLISHED

    # track_pdpd_published is idempotent — a second publish adds no interval.
    with build_sessionmaker(engine)() as db:
        tracked.track_pdpd_published(
            db, store_id=store_id, pdp_id=p1, at=_NOW + dt.timedelta(days=2)
        )
        db.commit()
        assert len(tracked.population_history(db, store_id=store_id, pdp_id=p1)) == 2


# --- the sale signal from the mirror ---------------------------------------------------------
def test_sold_signal_only_counts_windows_within_the_lookback(migrated_instance):
    engine = migrated_instance.engine
    store_id, _ = _seed(engine)
    p30 = _add_pdp(engine, store_id, sku="S30")  # a sale in the 30d window
    p90 = _add_pdp(engine, store_id, sku="S90")  # a sale only in the 90d window
    pzero = _add_pdp(engine, store_id, sku="Z")  # in the window but zero units

    _add_observation(engine, store_id, p30, sku="S30", window="30d", kpis={"units": 4})
    _add_observation(engine, store_id, p90, sku="S90", window="90d", kpis={"units": 7})
    _add_observation(engine, store_id, pzero, sku="Z", window="30d", kpis={"units": 0})

    with build_sessionmaker(engine)() as db:
        free = tracked.sold_signal_from_observations(
            db, store_id=store_id, now=_NOW, sale_window=tracked.FREE_SALE_WINDOW
        )
        paid = tracked.sold_signal_from_observations(
            db, store_id=store_id, now=_NOW, sale_window=tracked.PAID_SALE_WINDOW
        )

    # Free (30d): only the 30d sale counts; the 90d-only SKU cannot prove a sale in the last 30.
    assert set(free) == {p30}
    # Paid (2y): both the 30d and the 90d sale qualify; the zero-unit SKU never does.
    assert set(paid) == {p30, p90}


# --- metrics baseline: captured once, immutable ----------------------------------------------
def test_metrics_baseline_is_captured_once_and_is_immutable(migrated_instance):
    engine = migrated_instance.engine
    store_id, _ = _seed(engine)
    p1 = _add_pdp(engine, store_id, sku="A")

    with build_sessionmaker(engine)() as db:
        first = baseline_service.capture_metrics_baseline(
            db,
            store_id=store_id,
            pdp_id=p1,
            sku="A",
            snapshot={"30d": {"units": 5}},
            supplied_kpis={"30d": ["units"]},
            captured_at=_NOW,
        )
        db.commit()
        assert first.created is True
        baseline_id = first.baseline.id

    # A second capture never recomputes — it returns the existing row.
    with build_sessionmaker(engine)() as db:
        second = baseline_service.capture_metrics_baseline(
            db,
            store_id=store_id,
            pdp_id=p1,
            sku="A",
            snapshot={"30d": {"units": 999}},  # a different snapshot must NOT overwrite
            supplied_kpis={"30d": ["units"]},
        )
        db.commit()
        assert second.created is False
        assert second.baseline.id == baseline_id
        assert second.baseline.snapshot == {"30d": {"units": 5}}

    # The database itself refuses an UPDATE or a DELETE — the irreplaceable t₀ cannot be dropped.
    with pytest.raises(DBAPIError) as exc:
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE metrics_baseline SET snapshot = '{}'::jsonb WHERE id = :i"),
                {"i": baseline_id},
            )
    assert "append-only" in str(exc.value).lower()

    with pytest.raises(DBAPIError) as exc:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM metrics_baseline WHERE id = :i"), {"i": baseline_id})
    assert "append-only" in str(exc.value).lower()


def test_ensure_metrics_baseline_reads_the_snapshot_honestly(migrated_instance):
    engine = migrated_instance.engine
    store_id, _ = _seed(engine)
    p1 = _add_pdp(engine, store_id, sku="SKU-1")

    def _row(**kw) -> ReportRow:
        base = {
            "sku": "SKU-1",
            "revenue": None,
            "units": None,
            "traffic": None,
            "conversion_rate": None,
        }
        return ReportRow(**{**base, **kw})

    adapter = _StubReportAdapter(
        {
            # 30d: revenue + units declared and returned; traffic is not declared → absent.
            "30d": (
                {"SKU-1": _row(revenue=Money("100.00", "USD"), units=5)},
                {"revenue", "units"},
                "rpt-30d-v0",
            ),
            # 90d: the platform serves no report — a missing window, absent not zero.
            # 365d: a richer report that also declares and returns traffic.
            "365d": (
                {"SKU-1": _row(revenue=Money("900.00", "USD"), units=40, traffic=200)},
                {"revenue", "units", "traffic"},
                "rpt-365d-v0",
            ),
        }
    )

    with build_sessionmaker(engine)() as db:
        pdp = db.get(Pdp, p1)
        cap = baseline_service.ensure_metrics_baseline(
            db, store_id=store_id, pdp=pdp, adapter=adapter, captured_at=_NOW
        )
        db.commit()
        snap = cap.baseline.snapshot
        supplied = cap.baseline.supplied_kpis

    # Only declared-and-returned KPIs; the undeclared traffic is absent from 30d, present in 365d.
    assert snap["30d"] == {"revenue": {"amount": "100.00", "currency_code": "USD"}, "units": 5}
    assert snap["365d"]["traffic"] == 200
    assert "90d" not in snap  # the missing window is absent, never zero-filled
    assert supplied["30d"] == ["revenue", "units"]
    assert supplied["365d"] == ["revenue", "traffic", "units"]


# --- the population refresh: sales roll off, published stays ----------------------------------
def test_refresh_keeps_pdpd_published_when_the_sale_window_rolls(migrated_instance):
    engine = migrated_instance.engine
    store_id, _ = _seed(engine)  # tier None → free (30d)
    published = _add_pdp(engine, store_id, sku="PUB")
    sold = _add_pdp(engine, store_id, sku="SOLD")
    _add_published_version(engine, store_id, published)
    _add_observation(engine, store_id, published, sku="PUB", window="30d", kpis={"units": 1})
    _add_observation(engine, store_id, sold, sku="SOLD", window="30d", kpis={"units": 3})

    with build_sessionmaker(engine)() as db:
        refresh_population(db, store_id=store_id, now=_NOW)
        db.commit()
        assert tracked.tracked_reason(db, store_id=store_id, pdp_id=published) == (
            tracked.PDPD_PUBLISHED
        )
        assert tracked.tracked_reason(db, store_id=store_id, pdp_id=sold) == tracked.SOLD_WINDOW

    # The window rolls: both SKUs stop showing sales in the current 30d report (delete the rows).
    with build_sessionmaker(engine)() as db:
        db.query(MetricsObservation).delete()
        db.commit()

    with build_sessionmaker(engine)() as db:
        change = refresh_population(db, store_id=store_id, now=_NOW + dt.timedelta(days=40))
        db.commit()
        # The sold-only SKU leaves the population; the pdpd_published one never does (R8).
        assert change.exited == (sold,)
        assert tracked.is_tracked(db, store_id=store_id, pdp_id=sold) is False
        assert tracked.tracked_reason(db, store_id=store_id, pdp_id=published) == (
            tracked.PDPD_PUBLISHED
        )


def test_tier_change_re_evaluates_without_destroying_baselines(migrated_instance):
    engine = migrated_instance.engine
    store_id, _ = _seed(engine, tier="free")
    published = _add_pdp(engine, store_id, sku="PUB")
    old_sale = _add_pdp(engine, store_id, sku="OLD")
    _add_published_version(engine, store_id, published)
    # A sale evidenced only in the 365d window — outside the free 30d lookback, inside paid 2y.
    _add_observation(engine, store_id, old_sale, sku="OLD", window="365d", kpis={"units": 2})

    # Capture an irreplaceable baseline for the published SKU.
    with build_sessionmaker(engine)() as db:
        cap = baseline_service.capture_metrics_baseline(
            db,
            store_id=store_id,
            pdp_id=published,
            sku="PUB",
            snapshot={"30d": {"units": 9}},
            supplied_kpis={"30d": ["units"]},
            captured_at=_NOW,
        )
        db.commit()
        baseline_id = cap.baseline.id

    # On free, the 365d-only sale is not tracked; the published SKU is.
    with build_sessionmaker(engine)() as db:
        refresh_population(db, store_id=store_id, now=_NOW)
        db.commit()
        assert tracked.is_tracked(db, store_id=store_id, pdp_id=old_sale) is False
        assert tracked.is_tracked(db, store_id=store_id, pdp_id=published) is True

    # Upgrade to paid and refresh: the 2-year sale now qualifies; the baseline is untouched.
    with build_sessionmaker(engine)() as db:
        # A real paid tier from the closed catalog (issue #87): "growth" was never a pdpd tier,
        # and since migration 0019 the database refuses a value outside it.
        db.get(Store, store_id).tier = "tier_2"
        db.commit()
    with build_sessionmaker(engine)() as db:
        refresh_population(db, store_id=store_id, now=_NOW)
        db.commit()
        assert tracked.tracked_reason(db, store_id=store_id, pdp_id=old_sale) == tracked.SOLD_WINDOW
        assert tracked.is_tracked(db, store_id=store_id, pdp_id=published) is True
        surviving = baseline_service.metrics_baseline_for(db, store_id=store_id, pdp_id=published)
        assert surviving is not None
        assert surviving.id == baseline_id
        assert surviving.snapshot == {"30d": {"units": 9}}  # never recomputed by the re-eval
