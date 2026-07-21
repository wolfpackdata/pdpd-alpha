"""Metrics/ROI endpoints — trailing windows, Δ% vs baseline, version attribution (FR-7, issue #65).

The surface that answers *did this content change earn anything?* It is an **admin surface by
default** (spec 08 §6, R7 Q25): every route here is gated by :func:`require_metrics_visibility`, so
a ``regular`` member without an admin's grant gets a 403 from the API — the server-side half of the
split, never UI-absence alone. The grant itself lives on the team surface
(``POST /stores/{id}/team/{user}/metrics-visibility``).

Two reads, both honest about missing data (a gap is *not enough data yet*, never a 0%):

* ``GET /stores/{store_id}/pdps/{pdp_id}/metrics`` — one SKU's Δ-vs-baseline and version
  attribution across the trailing windows, computed **live** off the append-only mirror/baseline/
  version chain (index-shaped for a single SKU).
* ``GET /stores/{store_id}/metrics`` — the store-level list over the tracked population, read from
  the precomputed :class:`~pdpd.db.models.metrics.MetricsRollup` cache so the interactive path is a
  single index scan, never an O(catalog) recompute (spec 02 §4).
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    get_db,
    require_metrics_visibility,
)
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.identity import StoreUser
from pdpd.db.models.metrics import TrackedSku
from pdpd.stores import metrics_baseline, metrics_delta, metrics_rollup
from pdpd.stores.tracked_sku import WINDOW_DAYS

router = APIRouter(prefix="/stores", tags=["metrics"])

_VALID_WINDOWS = tuple(WINDOW_DAYS)  # ("30d", "90d", "365d")


# --- schemas ----------------------------------------------------------------------------------
class KpiDeltaOut(BaseModel):
    kpi: str
    current: Any | None
    baseline: Any | None
    delta_pct: float | None
    state: str


class SegmentOut(BaseModel):
    version_id: str
    kind: str
    live_from: str
    live_until: str | None
    overlap_start: str
    overlap_end: str
    fraction: float


class AttributionOut(BaseModel):
    mixed: bool
    version_ids: list[str]
    live_version_id: str | None
    sole_version_id: str | None
    interval_start: str | None
    interval_end: str | None
    segments: list[SegmentOut]


class WindowDeltaOut(BaseModel):
    window: str
    observed_at: str | None
    source_report_id: str | None
    has_observation: bool
    #: KPIs the platform declared it could supply for this window, now and at t₀. A KPI missing
    #: from both lists is one the platform does not report — a reason, never a zero.
    supplied_kpis: list[str] = []
    baseline_supplied_kpis: list[str] = []
    kpis: list[KpiDeltaOut]
    attribution: AttributionOut


class BaselineOut(BaseModel):
    """The irreplaceable ``t₀`` snapshot's identity — the anchor every Δ% on the page is against."""

    captured: bool
    captured_at: str | None
    sku: str | None
    windows: list[str]


class PdpMetricsOut(BaseModel):
    store_id: str
    pdp_id: str
    sku: str | None
    title: str | None
    url: str | None
    tracked: bool
    tracked_reason: str | None
    tracked_since: str | None
    baseline: BaselineOut
    windows: list[WindowDeltaOut]


class StoreRollupRowOut(BaseModel):
    pdp_id: str
    sku: str | None
    title: str | None
    url: str | None
    tracked_reason: str | None
    window: str
    deltas: dict[str, KpiDeltaOut]
    attribution: AttributionOut
    current_source_report_id: str | None
    current_observed_at: str | None
    computed_at: str


class StoreMetricsOut(BaseModel):
    store_id: str
    window: str
    limit: int
    offset: int
    #: The **measured** size of the rolled-up population for this window — a real ``count(*)``,
    #: not the length of this page. A surface that says "showing N of M" gets its M from here;
    #: inferring one from ``len(rows)`` would be pdpd asserting a catalog size it never counted
    #: (issue #71).
    total: int
    #: True when rows beyond this page exist. Derived from ``total``, never guessed from the page.
    has_more: bool
    rows: list[StoreRollupRowOut]


def _require_pdp(db: DbSession, store_id: uuid.UUID, pdp_id: uuid.UUID) -> Pdp:
    pdp = db.get(Pdp, pdp_id)
    if pdp is None or pdp.store_id != store_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="PDP not found")
    return pdp


def _identity_by_pdp(
    db: DbSession, store_id: uuid.UUID, pdp_ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[str | None, str | None]]:
    """``{pdp_id: (title, url)}`` for a bounded page of rows — the tracker's identity columns.

    A primary-key ``IN`` lookup over at most one page (``limit`` ≤ 200), deliberately kept **out**
    of :func:`pdpd.stores.metrics_rollup.store_rollups` so the rollup read stays the single indexed
    range scan the milestone's plan-shape test pins.
    """
    if not pdp_ids:
        return {}
    rows = db.execute(
        select(Pdp.id, Pdp.title, Pdp.url).where(Pdp.store_id == store_id, Pdp.id.in_(pdp_ids))
    ).all()
    return {pdp_id: (title, url) for pdp_id, title, url in rows}


def _tracked_reason_by_pdp(
    db: DbSession, store_id: uuid.UUID, pdp_ids: list[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """``{pdp_id: reason}`` for the *open* tracked intervals among ``pdp_ids`` (R8's why)."""
    if not pdp_ids:
        return {}
    rows = db.execute(
        select(TrackedSku.pdp_id, TrackedSku.reason).where(
            TrackedSku.store_id == store_id,
            TrackedSku.pdp_id.in_(pdp_ids),
            TrackedSku.until.is_(None),
        )
    ).all()
    return {pdp_id: reason for pdp_id, reason in rows}


def _validate_windows(windows: list[str]) -> tuple[str, ...]:
    for w in windows:
        if w not in _VALID_WINDOWS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"window must be one of {list(_VALID_WINDOWS)}",
            )
    # De-dupe while preserving the caller's order; fall back to all windows if none given.
    seen: dict[str, None] = {}
    for w in windows:
        seen.setdefault(w, None)
    return tuple(seen) or _VALID_WINDOWS


# --- per-SKU detail (live, index-shaped) ------------------------------------------------------
@router.get("/{store_id}/pdps/{pdp_id}/metrics", response_model=PdpMetricsOut)
def pdp_metrics(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    windows: list[str] = Query(default=list(_VALID_WINDOWS)),
    _ctx: AuthContext = Depends(current_session),
    _vis: StoreUser = Depends(require_metrics_visibility),
    db: DbSession = Depends(get_db),
) -> PdpMetricsOut:
    """One SKU's trailing-window Δ% vs baseline and version attribution (FR-7).

    Computed live off the append-only tables — for a single SKU that is three indexed lookups, not
    a scan. A window with no observation or no baseline reads as *not enough data yet* per KPI,
    never a fabricated 0%; a window whose trailing interval spanned a publish is marked ``mixed``.
    """
    pdp = _require_pdp(db, store_id, pdp_id)
    chosen = _validate_windows(windows)
    deltas = metrics_delta.pdp_deltas(db, store_id=store_id, pdp_id=pdp_id, windows=chosen)

    baseline = metrics_baseline.metrics_baseline_for(db, store_id=store_id, pdp_id=pdp_id)
    tracked = db.scalar(
        select(TrackedSku).where(
            TrackedSku.store_id == store_id,
            TrackedSku.pdp_id == pdp_id,
            TrackedSku.until.is_(None),
        )
    )
    return PdpMetricsOut(
        store_id=str(store_id),
        pdp_id=str(pdp_id),
        sku=pdp.sku,
        title=pdp.title,
        url=pdp.url,
        tracked=tracked is not None,
        tracked_reason=tracked.reason if tracked is not None else None,
        tracked_since=tracked.since.isoformat() if tracked is not None else None,
        baseline=BaselineOut(
            captured=baseline is not None,
            captured_at=baseline.captured_at.isoformat() if baseline is not None else None,
            sku=baseline.sku if baseline is not None else None,
            windows=sorted(baseline.snapshot or {}) if baseline is not None else [],
        ),
        windows=[metrics_delta.window_delta_payload(wd) for wd in deltas],
    )


# --- store-level list (precomputed rollup, index-shaped) --------------------------------------
@router.get("/{store_id}/metrics", response_model=StoreMetricsOut)
def store_metrics(
    store_id: uuid.UUID,
    window: str = Query("30d"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _ctx: AuthContext = Depends(current_session),
    _vis: StoreUser = Depends(require_metrics_visibility),
    db: DbSession = Depends(get_db),
) -> StoreMetricsOut:
    """The tracked population's ROI for a window — read from the precomputed rollup, paged.

    An index range scan on ``(store_id, window)`` — never an O(catalog) recompute on this
    interactive path (spec 02 §4). The rows are as fresh as the last rollup pass (the tail of the
    metrics ingest job); an empty list is the honest "nothing tracked / not rolled up yet" state.

    ``total`` is measured, not inferred: a ``count(*)`` over the same indexed predicate. The caller
    therefore never has to guess the population size from ``len(rows)``, which for any store larger
    than ``limit`` would be a confidently wrong statement about the merchant's catalog (issue #71).
    """
    if window not in _VALID_WINDOWS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"window must be one of {list(_VALID_WINDOWS)}",
        )
    rows = metrics_rollup.store_rollups(
        db, store_id=store_id, window=window, limit=limit, offset=offset
    )
    total = metrics_rollup.store_rollup_total(db, store_id=store_id, window=window)
    pdp_ids = [r.pdp_id for r in rows]
    identity = _identity_by_pdp(db, store_id, pdp_ids)
    reasons = _tracked_reason_by_pdp(db, store_id, pdp_ids)
    return StoreMetricsOut(
        store_id=str(store_id),
        window=window,
        limit=limit,
        offset=offset,
        total=total,
        has_more=offset + len(rows) < total,
        rows=[
            StoreRollupRowOut(
                pdp_id=str(r.pdp_id),
                sku=r.sku,
                title=identity.get(r.pdp_id, (None, None))[0],
                url=identity.get(r.pdp_id, (None, None))[1],
                tracked_reason=reasons.get(r.pdp_id),
                window=r.window,
                deltas=r.deltas,
                attribution=r.attribution,
                current_source_report_id=r.current_source_report_id,
                current_observed_at=(
                    r.current_observed_at.isoformat() if r.current_observed_at else None
                ),
                computed_at=r.computed_at.isoformat(),
            )
            for r in rows
        ],
    )
