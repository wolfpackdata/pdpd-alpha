"""The trailing-window ROI rollup — precompute as a job, read as an index scan (FR-7, issue #65).

FR-7's store-level surface asks "across everything pdpd changed, what earned?" — over a tracked
population that can be the whole living catalog. Computing each SKU's mirror → baseline → Δ% →
attribution answer on an interactive request would be O(catalog) on a page load, which spec 02 §4
forbids. So a **rollup pass** (:func:`refresh_rollups`) computes that answer once per SKU/window and
parks it in ``metrics_rollup``; the interactive surface (:func:`store_rollups`) then reads it as a
single indexed range scan on ``(store_id, window)``, paged — never a recompute.

The rollup pass itself is O(population), which is exactly why it is a **job**, not an interactive
path: it runs at the tail of the metrics ingest (once the mirror is current), reads only pdpd's own
append-only tables (no platform call, no rate-budget charge), and **upserts** — the table is a
derived cache, so a stale row is overwritten and nothing is ever a source of truth. A SKU in the
population with no observation and no baseline still gets a row: its ``deltas`` are honestly empty
and the surface shows "tracked, not enough data yet" rather than hiding it.

The population it rolls up is the **current tracked population** (the open ``tracked_sku``
intervals) — the set FR-7 says pdpd measures. A SKU that has left the population keeps its history
in the append-only tables but drops off the rollup, which is the honest current view.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.catalog import Pdp
from pdpd.db.models.metrics import MetricsRollup, TrackedSku
from pdpd.stores import metrics_delta

__all__ = [
    "DEFAULT_ROLLUP_WINDOWS",
    "RollupRefresh",
    "refresh_rollups",
    "store_rollups",
    "store_rollup_total",
    "rollup_for",
]

#: The windows a rollup pass computes — FR-7's trailing 30/90/365 (spec 03 §6).
DEFAULT_ROLLUP_WINDOWS: tuple[str, ...] = ("30d", "90d", "365d")


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


@dataclass(frozen=True)
class RollupRefresh:
    """What a rollup pass did — for the job progress record and tests."""

    pdps: int
    rows_written: int


def _tracked_pdps(db: DbSession, store_id: uuid.UUID) -> list[tuple[uuid.UUID, str | None]]:
    """The store's current tracked population as ``(pdp_id, sku)``, ordered by ``pdp_id``.

    Rides the partial ``uq_tracked_sku_one_open`` index (``until IS NULL``) joined to the SKU the
    surface labels the row with — the population, never the catalog.
    """
    rows = db.execute(
        select(TrackedSku.pdp_id, Pdp.sku)
        .join(Pdp, Pdp.id == TrackedSku.pdp_id)
        .where(TrackedSku.store_id == store_id, TrackedSku.until.is_(None))
        .order_by(TrackedSku.pdp_id)
    ).all()
    return [(pdp_id, sku) for pdp_id, sku in rows]


def refresh_rollups(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    windows: tuple[str, ...] = DEFAULT_ROLLUP_WINDOWS,
    now: dt.datetime | None = None,
) -> RollupRefresh:
    """Recompute the rollup cache for the store's tracked population. Does not commit.

    For every tracked SKU and window it computes the live Δ-vs-baseline answer
    (:func:`pdpd.stores.metrics_delta.window_delta`) and **upserts** the parked row. Idempotent: a
    re-run over unchanged sources overwrites each row with an identical payload. O(population) — a
    job path by construction, never an interactive one.
    """
    at = now or _now()
    tracked = _tracked_pdps(db, store_id)
    written = 0
    for pdp_id, sku in tracked:
        for window in windows:
            wd = metrics_delta.window_delta(db, store_id=store_id, pdp_id=pdp_id, window=window)
            deltas = {k.kpi: metrics_delta.kpi_delta_payload(k) for k in wd.kpis}
            attribution = metrics_delta.attribution_payload(wd.attribution)
            stmt = (
                pg_insert(MetricsRollup)
                .values(
                    store_id=store_id,
                    pdp_id=pdp_id,
                    sku=sku,
                    window=window,
                    deltas=deltas,
                    attribution=attribution,
                    current_source_report_id=wd.source_report_id,
                    current_observed_at=wd.observed_at,
                    computed_at=at,
                )
                .on_conflict_do_update(
                    constraint="uq_metrics_rollup_pdp_window",
                    set_={
                        "sku": sku,
                        "deltas": deltas,
                        "attribution": attribution,
                        "current_source_report_id": wd.source_report_id,
                        "current_observed_at": wd.observed_at,
                        "computed_at": at,
                    },
                )
            )
            db.execute(stmt)
            written += 1
    return RollupRefresh(pdps=len(tracked), rows_written=written)


def store_rollups(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    window: str,
    limit: int = 50,
    offset: int = 0,
) -> list[MetricsRollup]:
    """The store's precomputed ROI rows for a window, paged by ``pdp_id`` — the interactive read.

    A single indexed range scan on ``ix_metrics_rollup_store_window`` — this is the O(catalog)-free
    path the milestone requires, and the component suite proves the plan shape with EXPLAIN.
    """
    return list(
        db.scalars(
            select(MetricsRollup)
            .where(MetricsRollup.store_id == store_id, MetricsRollup.window == window)
            .order_by(MetricsRollup.pdp_id)
            .limit(limit)
            .offset(offset)
        )
    )


def store_rollup_total(db: DbSession, *, store_id: uuid.UUID, window: str) -> int:
    """How many rolled-up SKUs the store actually has for a window — a **measured** population.

    :func:`store_rollups` returns one bounded page, so the length of its result says nothing about
    the size of the population it came from. A surface that reports "showing N of M" needs a real
    M; inferring one from a page's length is pdpd stating a number it did not measure, which is the
    same defect class as a fabricated 0% (issue #71). This is that measurement: a ``count(*)`` over
    the same ``(store_id, window)`` predicate the page read.

    Its cost is stated plainly rather than wished away. Counting cannot be cheaper than reading the
    rows counted, so unlike :func:`store_rollups` this read is O(*this store's* population) rather
    than page-bounded. What bounds it is scoping, not a plan: the count is per-store *and*
    per-window over an already-narrow derived cache, so it never grows with other tenants' catalogs
    and never recomputes over the mirror/baseline/version chain. The plan shape is deliberately
    **not** pinned — see ``test_the_population_count_is_measured_and_scoped`` in the component scale
    suite for why (a single-store fixture makes the plan a fact about the fixture; Postgres
    seq-scans it there).
    """
    return int(
        db.scalar(
            select(func.count())
            .select_from(MetricsRollup)
            .where(MetricsRollup.store_id == store_id, MetricsRollup.window == window)
        )
        or 0
    )


def rollup_for(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID, window: str
) -> MetricsRollup | None:
    """One PDP's parked rollup for a window, or ``None`` if it has not been computed yet."""
    return db.scalar(
        select(MetricsRollup).where(
            MetricsRollup.store_id == store_id,
            MetricsRollup.pdp_id == pdp_id,
            MetricsRollup.window == window,
        )
    )
