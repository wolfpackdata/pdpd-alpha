"""The pre-edit KPI baseline — the ROI ``t₀`` captured at first edit (spec 03 §6, FR-7, issue #64).

``metrics_baseline`` is the metrics-side companion to M4's version-side baseline. The version
baseline preserves the pristine *content* (``pdp_version kind=baseline``); this one preserves the
pristine *numbers* — the platform's KPIs from before the edit went live — so FR-7's
``% change vs the pre-edit baseline`` has a real ``t₀`` to measure against. Both are captured at
the same first-edit moment, before anything publishes, because the pre-edit state is gone the
instant the edit reaches the storefront.

Two guarantees, both structural (the DB enforces them, not just this code):

* **Captured once, ever.** A unique constraint on ``pdp_id`` means a PDP can only have one
  baseline; a second capture is an indexed lookup that returns the existing row (``created=False``)
  — no platform re-read, no recomputation. :func:`ensure_metrics_baseline` is therefore safe to
  call on every publish path.
* **Immutable.** A trigger blocks UPDATE and DELETE on the table, so the irreplaceable snapshot can
  never be silently recomputed or dropped.

**Honesty over completeness.** The snapshot records only the KPIs the platform declared *and*
returned, per window — an absent window or KPI is simply absent (never zero-filled), and an empty
snapshot is a legitimate "not enough data at t₀" baseline. A per-window report read that fails
(rate budget, adapter error) leaves that window absent rather than failing the edit: the baseline
records what pdpd could actually read at ``t₀``, exactly as the version baseline records what it
could see.

**The free-tier honesty rule (issue #64).** On free, pdpd never publishes — the merchant does — so
the only edit pdpd can attribute is a **verified paste** (M3, ``provenance=verified_paste``). This
module is therefore invoked on free *only* from the verified-paste commit, never from the
unverified clipboard copy: an unverified copy creates no baseline (and no tracked SKU). That gate
lives at the call sites (:mod:`pdpd.stores.free_publish`); this module never captures on its own.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.errors import AdapterError
from pdpd.adapters.interface import PlatformAdapter
from pdpd.adapters.normalized import REPORT_KPIS, ReportWindow
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.metrics import MetricsBaseline
from pdpd.stores import metrics as metrics_store

__all__ = [
    "DEFAULT_BASELINE_WINDOWS",
    "MetricsBaselineCapture",
    "metrics_baseline_for",
    "has_metrics_baseline",
    "read_baseline_snapshot",
    "capture_metrics_baseline",
    "ensure_metrics_baseline",
]

#: The windows a baseline snapshots — the trailing 30/90/365 of spec 03 §6 (FR-7's windows).
DEFAULT_BASELINE_WINDOWS: tuple[str, ...] = ("30d", "90d", "365d")


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


@dataclass(frozen=True)
class MetricsBaselineCapture:
    """The outcome of an ensure — the row, and whether *this* call created it."""

    baseline: MetricsBaseline
    created: bool


def metrics_baseline_for(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID
) -> MetricsBaseline | None:
    """This PDP's pre-edit KPI baseline, if it has been captured. At most one exists, ever."""
    return db.scalar(
        select(MetricsBaseline).where(
            MetricsBaseline.store_id == store_id, MetricsBaseline.pdp_id == pdp_id
        )
    )


def has_metrics_baseline(db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID) -> bool:
    return metrics_baseline_for(db, store_id=store_id, pdp_id=pdp_id) is not None


def read_baseline_snapshot(
    adapter: PlatformAdapter,
    sku: str | None,
    windows: tuple[str, ...] = DEFAULT_BASELINE_WINDOWS,
) -> tuple[dict, dict]:
    """Read the platform's current KPIs for ``sku`` across ``windows`` — the honest ``t₀`` snapshot.

    Returns ``(snapshot, supplied_kpis)`` where ``snapshot`` is ``{window: {kpi: value}}`` for each
    window that returned at least one declared KPI, and ``supplied_kpis`` is ``{window: [kpi ...]}``
    for every window the platform served a report for (the honesty record — what it *could* supply,
    distinct from what a given SKU happened to have). A SKU with no reportable key (``sku`` is
    ``None``), an absent window, or a SKU not present in a served window contributes nothing for
    that window — absent, never zero. A per-window read failure is swallowed to "absent for this
    window": the baseline captures what could be read, and never blocks the edit that triggered it.
    """
    snapshot: dict = {}
    supplied: dict = {}
    if not sku:
        return snapshot, supplied

    for window in windows:
        try:
            result = adapter.read_reports((sku,), ReportWindow(window))
        except AdapterError:
            continue  # rate budget / adapter error → this window is simply absent at t₀
        if result.report_id is None:
            continue  # the platform served no report for this window — absent, never zero
        declared = frozenset(result.supplied_kpis) & REPORT_KPIS
        supplied[window] = sorted(declared)
        row = next((r for r in result.rows if r.sku == sku), None)
        if row is None:
            continue  # the window's report did not carry this SKU — no KPI data to record
        kpis = metrics_store.observation_kpis(row, declared)
        if kpis:
            snapshot[window] = kpis
    return snapshot, supplied


def capture_metrics_baseline(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    sku: str | None,
    snapshot: dict,
    supplied_kpis: dict,
    captured_at: dt.datetime | None = None,
) -> MetricsBaselineCapture:
    """Persist the pre-edit KPI snapshot as the PDP's baseline — **once per PDP, ever**.

    Idempotency is structural: the ``uq_metrics_baseline_one_per_pdp`` unique constraint forbids a
    second baseline, so two racing first-edits cannot both capture — the loser catches the violation
    in a savepoint, re-reads the winner, and returns it with ``created=False``. Does not commit.
    """
    existing = metrics_baseline_for(db, store_id=store_id, pdp_id=pdp_id)
    if existing is not None:
        return MetricsBaselineCapture(baseline=existing, created=False)

    baseline = MetricsBaseline(
        store_id=store_id,
        pdp_id=pdp_id,
        sku=sku,
        captured_at=captured_at or _now(),
        snapshot=dict(snapshot),
        supplied_kpis=dict(supplied_kpis),
    )
    try:
        with db.begin_nested():  # a losing race must not poison the outer transaction
            db.add(baseline)
            db.flush()
    except IntegrityError:
        winner = metrics_baseline_for(db, store_id=store_id, pdp_id=pdp_id)
        if winner is None:  # a different constraint failed — not ours to swallow
            raise
        return MetricsBaselineCapture(baseline=winner, created=False)
    return MetricsBaselineCapture(baseline=baseline, created=True)


def ensure_metrics_baseline(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp: Pdp,
    adapter: PlatformAdapter,
    captured_at: dt.datetime | None = None,
    windows: tuple[str, ...] = DEFAULT_BASELINE_WINDOWS,
) -> MetricsBaselineCapture:
    """Ensure this PDP's pre-edit KPI baseline is captured, reading the platform only if needed.

    The fast path — a baseline already exists — is one indexed lookup and **no platform call**,
    which is what makes this cheap enough to sit on every publish path. On first capture it reads
    the platform's current reports for the SKU across ``windows`` (the true ``t₀``) and stores the
    honest snapshot. Does not commit.
    """
    existing = metrics_baseline_for(db, store_id=store_id, pdp_id=pdp.id)
    if existing is not None:
        return MetricsBaselineCapture(baseline=existing, created=False)

    snapshot, supplied = read_baseline_snapshot(adapter, pdp.sku, windows)
    return capture_metrics_baseline(
        db,
        store_id=store_id,
        pdp_id=pdp.id,
        sku=pdp.sku,
        snapshot=snapshot,
        supplied_kpis=supplied,
        captured_at=captured_at,
    )
