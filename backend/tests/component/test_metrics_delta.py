"""Component: trailing-window Δ vs baseline and temporal version attribution (FR-7, issue #65).

Over a real per-instance Postgres, this holds the milestone's core claim from both directions:

* **Attribution is temporal and honest.** An observation's trailing interval is joined against the
  ``live_from`` / ``live_until`` chain. A window that sat entirely under one version attributes to
  it alone; a window whose interval spanned a publish — or a revert — is marked **mixed**, and the
  single platform aggregate is never silently credited to one version.
* **Gaps read as gaps.** A KPI with no current observation, or no baseline, is *not enough data
  yet* — never a fabricated 0%. A genuinely-zero baseline is ``baseline_zero``, not a division.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from seed import seed_connected_store
from sqlalchemy import text

from pdpd.db.models.catalog import Pdp
from pdpd.db.models.metrics import MetricsBaseline, MetricsObservation
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.stores import metrics_delta
from pdpd.stores.metrics_delta import (
    DELTA_BASELINE_ZERO,
    DELTA_NOT_ENOUGH_DATA,
    DELTA_OK,
)

pytestmark = pytest.mark.component

_NOW = dt.datetime(2026, 7, 20, 12, 0, tzinfo=dt.UTC)


def _days(n: int) -> dt.timedelta:
    return dt.timedelta(days=n)


def _add_pdp(db, store_id, *, sku: str) -> Pdp:
    pdp = Pdp(
        store_id=store_id,
        platform_product_id=f"gid://shopify/Product/{sku}",
        sku=sku,
    )
    db.add(pdp)
    db.flush()
    return pdp


def _add_version(
    db, *, store_id, pdp_id, body, kind, live_from, live_until, provenance="pdpd_push"
) -> PdpVersion:
    v = PdpVersion(
        store_id=store_id,
        pdp_id=pdp_id,
        content_hash=content_hash({"description": body}),
        fields={"description": body},
        kind=kind,
        provenance=provenance,
        live_from=live_from,
        live_until=live_until,
    )
    db.add(v)
    db.flush()
    return v


def _add_observation(db, *, store_id, pdp_id, sku, window, kpis, observed_at=_NOW) -> None:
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


def _add_baseline(db, *, store_id, pdp_id, sku, snapshot, supplied=None) -> None:
    db.add(
        MetricsBaseline(
            store_id=store_id,
            pdp_id=pdp_id,
            sku=sku,
            snapshot=snapshot,
            supplied_kpis=supplied or {},
        )
    )
    db.flush()


# --- version attribution ----------------------------------------------------------------------
def test_single_version_window_attributes_to_one_version(migrated_instance):
    """A window that sat entirely under one published version attributes to it alone."""
    store = seed_connected_store(migrated_instance.engine, email="attr-single@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, store.store_id, sku="ONE-1")
        # baseline closed 40 days ago; the published version has been live since — it covers the
        # whole trailing-30 window ending at NOW.
        _add_version(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            body="orig",
            kind="baseline",
            live_from=_NOW - _days(100),
            live_until=_NOW - _days(40),
        )
        pub = _add_version(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            body="edited",
            kind="published",
            live_from=_NOW - _days(40),
            live_until=None,
        )
        _add_observation(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            sku="ONE-1",
            window="30d",
            kpis={"units": 10},
        )
        db.commit()

        attr = metrics_delta.window_delta(
            db, store_id=store.store_id, pdp_id=pdp.id, window="30d"
        ).attribution
        assert attr.mixed is False
        assert attr.version_ids == (pub.id,)
        assert attr.sole_version_id == pub.id
        assert attr.live_version_id == pub.id


def test_window_spanning_a_publish_is_mixed(migrated_instance):
    """An interval that spans a publish credits neither version — it is honestly mixed."""
    store = seed_connected_store(migrated_instance.engine, email="attr-publish@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, store.store_id, sku="PUB-1")
        base = _add_version(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            body="orig",
            kind="baseline",
            live_from=_NOW - _days(60),
            live_until=_NOW - _days(10),
        )
        pub = _add_version(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            body="edited",
            kind="published",
            live_from=_NOW - _days(10),
            live_until=None,
        )
        _add_observation(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            sku="PUB-1",
            window="30d",
            kpis={"units": 10},
        )
        db.commit()

        attr = metrics_delta.window_delta(
            db, store_id=store.store_id, pdp_id=pdp.id, window="30d"
        ).attribution
        assert attr.mixed is True
        assert set(attr.version_ids) == {base.id, pub.id}
        assert attr.sole_version_id is None  # never credit one version for a mixed window
        assert attr.live_version_id == pub.id  # informative only
        # the "split" evidence: the baseline held ~20/30 of the window, the publish ~10/30
        frac = {s.version_id: s.fraction for s in attr.segments}
        assert frac[base.id] == pytest.approx(20 / 30, abs=0.01)
        assert frac[pub.id] == pytest.approx(10 / 30, abs=0.01)
        assert sum(frac.values()) == pytest.approx(1.0, abs=0.001)


def test_window_spanning_a_revert_is_mixed(migrated_instance):
    """A revert is a re-push (a new live version); a window spanning it is mixed across both."""
    store = seed_connected_store(migrated_instance.engine, email="attr-revert@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, store.store_id, sku="REV-1")
        _add_version(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            body="orig",
            kind="baseline",
            live_from=_NOW - _days(80),
            live_until=_NOW - _days(40),
        )
        pub = _add_version(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            body="edited",
            kind="published",
            live_from=_NOW - _days(40),
            live_until=_NOW - _days(5),
        )
        revert = _add_version(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            body="orig",
            kind="published",
            provenance="revert_of",
            live_from=_NOW - _days(5),
            live_until=None,
        )
        _add_observation(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            sku="REV-1",
            window="30d",
            kpis={"units": 10},
        )
        db.commit()

        attr = metrics_delta.window_delta(
            db, store_id=store.store_id, pdp_id=pdp.id, window="30d"
        ).attribution
        assert attr.mixed is True
        assert set(attr.version_ids) == {pub.id, revert.id}
        assert attr.live_version_id == revert.id


def test_wider_window_can_be_mixed_while_narrower_is_single(migrated_instance):
    """The publish is inside the 365 window but outside the 30 — attribution differs by window."""
    store = seed_connected_store(migrated_instance.engine, email="attr-bywindow@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, store.store_id, sku="WIN-1")
        base = _add_version(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            body="orig",
            kind="baseline",
            live_from=_NOW - _days(400),
            live_until=_NOW - _days(50),
        )
        pub = _add_version(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            body="edited",
            kind="published",
            live_from=_NOW - _days(50),
            live_until=None,
        )
        for w in ("30d", "365d"):
            _add_observation(
                db,
                store_id=store.store_id,
                pdp_id=pdp.id,
                sku="WIN-1",
                window=w,
                kpis={"units": 10},
            )
        db.commit()

        thirty = metrics_delta.window_delta(
            db, store_id=store.store_id, pdp_id=pdp.id, window="30d"
        ).attribution
        year = metrics_delta.window_delta(
            db, store_id=store.store_id, pdp_id=pdp.id, window="365d"
        ).attribution
        assert thirty.mixed is False and thirty.sole_version_id == pub.id
        assert year.mixed is True and set(year.version_ids) == {base.id, pub.id}


def test_no_observation_yields_unknown_attribution(migrated_instance):
    """No observation for the window → no interval to attribute; honest unknown, not a guess."""
    store = seed_connected_store(migrated_instance.engine, email="attr-none@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, store.store_id, sku="NIL-1")
        _add_version(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            body="edited",
            kind="published",
            live_from=_NOW - _days(40),
            live_until=None,
        )
        db.commit()

        wd = metrics_delta.window_delta(db, store_id=store.store_id, pdp_id=pdp.id, window="30d")
        assert wd.has_observation is False
        assert wd.attribution.version_ids == ()
        assert wd.attribution.mixed is False
        assert wd.attribution.live_version_id is None


# --- Δ vs baseline over real rows -------------------------------------------------------------
def test_delta_vs_baseline_end_to_end(migrated_instance):
    """Current mirror vs the pre-edit baseline: a real +50% on units, +20% on revenue."""
    store = seed_connected_store(migrated_instance.engine, email="delta-ok@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, store.store_id, sku="DLT-1")
        _add_baseline(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            sku="DLT-1",
            snapshot={
                "30d": {
                    "units": 100,
                    "revenue": {"amount": "1000.00", "currency_code": "USD"},
                }
            },
        )
        _add_observation(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            sku="DLT-1",
            window="30d",
            kpis={"units": 150, "revenue": {"amount": "1200.00", "currency_code": "USD"}},
        )
        db.commit()

        wd = metrics_delta.window_delta(db, store_id=store.store_id, pdp_id=pdp.id, window="30d")
        units = wd.kpi("units")
        revenue = wd.kpi("revenue")
        assert units.state == DELTA_OK and units.delta_pct == Decimal("50.0000")
        assert revenue.state == DELTA_OK and revenue.delta_pct == Decimal("20.0000")


def test_missing_baseline_kpi_is_not_enough_data_not_zero(migrated_instance):
    """Current has units, baseline does not → not enough data for the Δ, never a 0%."""
    store = seed_connected_store(migrated_instance.engine, email="delta-gap@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, store.store_id, sku="GAP-1")
        # baseline captured with only revenue at t0 — units was not supplied then.
        _add_baseline(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            sku="GAP-1",
            snapshot={"30d": {"revenue": {"amount": "500.00", "currency_code": "USD"}}},
        )
        _add_observation(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            sku="GAP-1",
            window="30d",
            kpis={"units": 40, "revenue": {"amount": "600.00", "currency_code": "USD"}},
        )
        db.commit()

        wd = metrics_delta.window_delta(db, store_id=store.store_id, pdp_id=pdp.id, window="30d")
        units = wd.kpi("units")
        assert units.state == DELTA_NOT_ENOUGH_DATA
        assert units.delta_pct is None
        assert units.current == 40 and units.baseline is None
        # revenue, present on both sides, still computes
        assert wd.kpi("revenue").state == DELTA_OK


def test_kpi_absent_from_both_sides_is_omitted(migrated_instance):
    """A KPI neither the current window nor the baseline carries is absent — not a row at all."""
    store = seed_connected_store(migrated_instance.engine, email="delta-absent@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, store.store_id, sku="ABS-1")
        _add_baseline(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            sku="ABS-1",
            snapshot={"30d": {"units": 10}},
        )
        _add_observation(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            sku="ABS-1",
            window="30d",
            kpis={"units": 12},
        )
        db.commit()

        wd = metrics_delta.window_delta(db, store_id=store.store_id, pdp_id=pdp.id, window="30d")
        names = {k.kpi for k in wd.kpis}
        assert names == {"units"}  # traffic / conversion_rate / revenue never appear


def test_zero_baseline_reads_as_baseline_zero(migrated_instance):
    """A genuinely-zero baseline yields no ratio (there is a change, but no %). Never a divide."""
    store = seed_connected_store(migrated_instance.engine, email="delta-zero@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, store.store_id, sku="ZER-1")
        _add_baseline(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            sku="ZER-1",
            snapshot={"30d": {"units": 0}},
        )
        _add_observation(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            sku="ZER-1",
            window="30d",
            kpis={"units": 25},
        )
        db.commit()

        units = metrics_delta.window_delta(
            db, store_id=store.store_id, pdp_id=pdp.id, window="30d"
        ).kpi("units")
        assert units.state == DELTA_BASELINE_ZERO
        assert units.delta_pct is None
        assert units.current == 25 and units.baseline == 0


def test_no_baseline_row_is_not_enough_data(migrated_instance):
    """A page with a current observation but no captured baseline can state no change yet."""
    store = seed_connected_store(migrated_instance.engine, email="delta-nobaseline@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, store.store_id, sku="NOB-1")
        _add_observation(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            sku="NOB-1",
            window="30d",
            kpis={"units": 5},
        )
        db.commit()

        wd = metrics_delta.window_delta(db, store_id=store.store_id, pdp_id=pdp.id, window="30d")
        units = wd.kpi("units")
        assert units.state == DELTA_NOT_ENOUGH_DATA and units.delta_pct is None


def test_restatement_uses_the_latest_snapshot(migrated_instance):
    """The mirror is the latest observation — a restated window drives the Δ, not the stale one."""
    store = seed_connected_store(migrated_instance.engine, email="delta-restate@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, store.store_id, sku="RST-1")
        _add_baseline(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            sku="RST-1",
            snapshot={"30d": {"units": 100}},
        )
        _add_observation(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            sku="RST-1",
            window="30d",
            kpis={"units": 120},
            observed_at=_NOW - _days(1),
        )
        _add_observation(
            db,
            store_id=store.store_id,
            pdp_id=pdp.id,
            sku="RST-1",
            window="30d",
            kpis={"units": 150},
            observed_at=_NOW,
        )
        db.commit()

        units = metrics_delta.window_delta(
            db, store_id=store.store_id, pdp_id=pdp.id, window="30d"
        ).kpi("units")
        assert units.current == 150  # the latest snapshot, not the earlier 120
        assert units.delta_pct == Decimal("50.0000")


def test_tenancy_boundary_holds(migrated_instance):
    """One store's Δ never reads another store's observation, even for the same PDP id shape."""
    a = seed_connected_store(migrated_instance.engine, email="tenant-a@seed.example")
    b = seed_connected_store(migrated_instance.engine, email="tenant-b@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp_a = _add_pdp(db, a.store_id, sku="TEN-1")
        _add_baseline(
            db, store_id=a.store_id, pdp_id=pdp_a.id, sku="TEN-1", snapshot={"30d": {"units": 100}}
        )
        _add_observation(
            db, store_id=a.store_id, pdp_id=pdp_a.id, sku="TEN-1", window="30d", kpis={"units": 200}
        )
        db.commit()

        # Querying store B for store A's pdp id must see nothing — the store scope is a real filter.
        wd = metrics_delta.window_delta(db, store_id=b.store_id, pdp_id=pdp_a.id, window="30d")
        assert wd.has_observation is False
        assert wd.kpis == ()


def test_the_observation_query_is_store_scoped_in_sql(migrated_instance):
    """A belt-and-braces check that no observation leaks across the store filter in raw SQL."""
    a = seed_connected_store(migrated_instance.engine, email="raw-a@seed.example")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, a.store_id, sku="RAW-1")
        _add_observation(
            db, store_id=a.store_id, pdp_id=pdp.id, sku="RAW-1", window="30d", kpis={"units": 3}
        )
        db.commit()
        other = uuid.uuid4()
        leaked = db.execute(
            text("SELECT count(*) FROM metrics_observation WHERE store_id = :s AND pdp_id = :p"),
            {"s": str(other), "p": str(pdp.id)},
        ).scalar_one()
        assert leaked == 0
