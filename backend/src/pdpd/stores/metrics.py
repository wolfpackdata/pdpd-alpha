"""The metrics-observation store — recording report snapshots and reading the mirror (spec 03 §6).

This is the persistence seam for M5 unit 1 report ingestion. It does three things and nothing
more, because pdpd is not the system of record for metrics (FR-7):

* **Resolve the SKUs to read** — the PDPs that carry a SKU, so a report read has real keys.
  (Tracked-SKU *population* — the sold-window / paid-window / pdpd-published rules — is its own
  later unit; this unit reads over every SKU-bearing PDP, a superset the population unit narrows.)
* **Translate a report row into an observation honestly** — only KPIs the platform *declared*
  (``supplied_kpis``) **and** *returned* (non-``None``) are recorded. Nothing absent is
  interpolated, estimated, or zero-filled: an absent KPI is simply not a key in the bag.
* **Append snapshots idempotently** — ``INSERT … ON CONFLICT DO NOTHING`` on
  ``(pdp_id, window, source_report_id)``, so a re-read never double-counts and a restatement
  (new source id) appends a new snapshot beside the old one. The table is never updated.

The *mirror* readers (:func:`current_observation`, :func:`observation_history`) exist so tests
and later surfaces can assert "the latest snapshot won, and history was preserved" — the metrics
tracker UI itself is a later unit.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.normalized import REPORT_KPIS, ReportRow
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.metrics import MetricsObservation


@dataclass(frozen=True)
class SkuTarget:
    """A SKU to read reports for, resolved to the PDP row it attributes to."""

    sku: str
    pdp_id: uuid.UUID


@dataclass(frozen=True)
class ObservationRow:
    """One report snapshot ready to persist — the honest projection of a :class:`ReportRow`."""

    pdp_id: uuid.UUID
    sku: str
    window: str
    source_report_id: str
    kpis: dict
    supplied_kpis: list[str]


def resolve_sku_targets(db: DbSession, store_id: uuid.UUID) -> list[SkuTarget]:
    """The store's SKU-bearing PDPs, deterministically ordered by SKU.

    Deterministic order matters: the ingestion job batches this list and resumes by a flat batch
    index, so the same run (or a reclaim of it) must see the same SKUs in the same order. Each
    variant is its own ``pdp`` row, so a SKU maps to exactly one PDP.
    """
    rows = db.execute(
        select(Pdp.sku, Pdp.id)
        .where(Pdp.store_id == store_id, Pdp.sku.is_not(None))
        .order_by(Pdp.sku)
    ).all()
    return [SkuTarget(sku=sku, pdp_id=pdp_id) for sku, pdp_id in rows]


def observation_kpis(row: ReportRow, supplied_kpis: frozenset[str]) -> dict:
    """Project a report row to the KPI bag pdpd is willing to record — the fidelity gate.

    A KPI is recorded **only** when the platform declared it (``supplied_kpis``) *and* the row
    actually carried a value for it. Everything else is absent, never a zero — "the platform does
    not report traffic" and "traffic was zero" must not collapse to the same stored row (spec 03
    §6: fidelity over completeness; the milestone never interpolates).
    """
    kpis: dict = {}
    if "revenue" in supplied_kpis and row.revenue is not None:
        kpis["revenue"] = {
            "amount": row.revenue.amount,
            "currency_code": row.revenue.currency_code,
        }
    if "units" in supplied_kpis and row.units is not None:
        kpis["units"] = row.units
    if "traffic" in supplied_kpis and row.traffic is not None:
        kpis["traffic"] = row.traffic
    if "conversion_rate" in supplied_kpis and row.conversion_rate is not None:
        kpis["conversion_rate"] = row.conversion_rate
    return kpis


def build_observations(
    rows: tuple[ReportRow, ...],
    *,
    window: str,
    source_report_id: str,
    supplied_kpis: frozenset[str],
    pdp_by_sku: dict[str, uuid.UUID],
) -> list[ObservationRow]:
    """Turn a window's report rows into persistable snapshots, dropping empties.

    A row that projects to an empty KPI bag yields **no** observation: there is nothing the
    platform reported to mirror, so recording a bare row would assert data pdpd does not have.
    Only KPI names inside the fixed :data:`REPORT_KPIS` vocabulary are ever stored (a platform
    cannot declare a KPI pdpd has no column semantics for).
    """
    declared = frozenset(supplied_kpis) & REPORT_KPIS
    out: list[ObservationRow] = []
    for row in rows:
        pdp_id = pdp_by_sku.get(row.sku)
        if pdp_id is None:
            continue
        kpis = observation_kpis(row, declared)
        if not kpis:
            continue  # absent means absent — no snapshot for a row with nothing supplied
        out.append(
            ObservationRow(
                pdp_id=pdp_id,
                sku=row.sku,
                window=window,
                source_report_id=source_report_id,
                kpis=kpis,
                supplied_kpis=sorted(declared),
            )
        )
    return out


def record_observations(
    db: DbSession, store_id: uuid.UUID, observations: list[ObservationRow]
) -> int:
    """Append observation snapshots idempotently; return how many rows were newly inserted.

    ``ON CONFLICT DO NOTHING`` on the ``(pdp_id, window, source_report_id)`` dedup key: re-reading
    the same report is a no-op (the return count is 0), and a restatement's new source id inserts
    a fresh snapshot. Does not commit — the caller owns the per-batch transaction so the insert
    and the job's resume cursor advance atomically.
    """
    if not observations:
        return 0
    stmt = (
        pg_insert(MetricsObservation)
        .values(
            [
                {
                    "store_id": store_id,
                    "pdp_id": obs.pdp_id,
                    "sku": obs.sku,
                    "window": obs.window,
                    "source_report_id": obs.source_report_id,
                    "kpis": obs.kpis,
                    "supplied_kpis": obs.supplied_kpis,
                }
                for obs in observations
            ]
        )
        .on_conflict_do_nothing(constraint="uq_metrics_observation_dedup")
        # RETURNING is the reliable inserted-count: ``ON CONFLICT DO NOTHING`` emits a row only
        # for a genuinely-inserted tuple, so the count is exactly the new snapshots — ``rowcount``
        # is unreliable for a multi-values conflict-skipping insert.
        .returning(MetricsObservation.id)
    )
    return len(db.execute(stmt).all())


def current_observation(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID, window: str
) -> MetricsObservation | None:
    """The mirror: the latest snapshot for a PDP in a window (a restatement wins over its prior)."""
    return db.execute(
        select(MetricsObservation)
        .where(
            MetricsObservation.store_id == store_id,
            MetricsObservation.pdp_id == pdp_id,
            MetricsObservation.window == window,
        )
        .order_by(MetricsObservation.observed_at.desc(), MetricsObservation.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def observation_history(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID, window: str
) -> list[MetricsObservation]:
    """Every snapshot for a PDP in a window, oldest first — the append-only history."""
    return list(
        db.execute(
            select(MetricsObservation)
            .where(
                MetricsObservation.store_id == store_id,
                MetricsObservation.pdp_id == pdp_id,
                MetricsObservation.window == window,
            )
            .order_by(MetricsObservation.observed_at.asc(), MetricsObservation.id.asc())
        )
        .scalars()
        .all()
    )


__all__ = [
    "SkuTarget",
    "ObservationRow",
    "resolve_sku_targets",
    "observation_kpis",
    "build_observations",
    "record_observations",
    "current_observation",
    "observation_history",
]
