"""The platform-report ingestion job handler (FR-7, spec 03 §6, spec 04 §1, issue #63).

Reads the connected store's per-SKU reports through the adapter's ``read_reports`` and folds each
window into the append-only ``metrics_observation`` mirror. pdpd is never the system of record —
every row is a snapshot of the platform's own report, attributed to its source report id.

The handler targets the same three properties as catalog ingest, over the metrics domain:

* **Resumable.** SKUs are batched and every window/batch reads one report; each batch commits its
  observations **together with** the job's ``item_cursor`` (a flat batch index), so a crash or a
  rate-budget pause resumes from the last committed batch — never from the top.
* **Idempotent per (SKU, window, source report).** The insert is ``ON CONFLICT DO NOTHING`` on the
  dedup key, so re-reading a window (a resumed batch, a scheduled re-run) never double-counts.
* **Rate-budget honored.** Every ``read_reports`` call passes through the per-store budget at the
  adapter seam; an exhausted budget **pauses** the job with its cursor preserved (the run slows,
  it never burns the budget on retries) and resumes later with a refilled budget.

**Fidelity over completeness.** What the platform does not supply is absent, never interpolated:
a missing window yields no rows, a SKU absent from a window yields no observation, and a KPI the
platform did not declare is never recorded (the honesty gate lives in
:mod:`pdpd.stores.metrics`). A restated report — one whose numbers change between reads — carries
a new source report id, so it lands a fresh snapshot beside the old one without mutating history.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.errors import RateBudgetExceeded
from pdpd.adapters.interface import PlatformAdapter
from pdpd.adapters.normalized import ReportWindow
from pdpd.db.models.jobs import Job
from pdpd.stores import metrics as metrics_store
from pdpd.workers import queue

#: The windows a metrics ingest reads when the payload does not narrow them (spec 03 §6: the paid
#: trailing 30/90/365; the free tier reads only 30d, which the enqueuer sets via the payload).
DEFAULT_WINDOWS: tuple[str, ...] = ("30d", "90d", "365d")
#: SKUs per ``read_reports`` call. A real platform answers a windowed report in one query; the
#: normalized interface takes explicit SKUs, so the ingest batches them — the batch is the unit of
#: rate-budget charge and of resumable progress. A modest default keeps a batch cheap to retry.
DEFAULT_BATCH_SIZE = 200


@dataclass(frozen=True)
class MetricsIngestOutcome:
    """The result of a metrics ingest run: terminal state plus running totals."""

    state: str  # "succeeded" | "paused"
    observations_written: int
    reads: int


def _windows(payload: dict) -> list[ReportWindow]:
    raw = payload.get("windows") or DEFAULT_WINDOWS
    return [ReportWindow(w) for w in raw]


def _progress(observations_written: int, reads: int, phase: str, next_cursor: str | None) -> dict:
    return {
        "observations_written": observations_written,
        "reads": reads,
        "phase": phase,
        "next_cursor": next_cursor,
    }


def _batches(skus: list[str], batch_size: int) -> list[list[str]]:
    return [skus[i : i + batch_size] for i in range(0, len(skus), batch_size)]


def run_metrics_ingest(db: DbSession, job: Job, adapter: PlatformAdapter) -> MetricsIngestOutcome:
    """Ingest platform reports into the observation mirror, resuming from ``job.item_cursor``.

    Commits once per (window, SKU-batch) so the run is crash-resumable and idempotent. Returns
    when every window/batch is read (``succeeded``) or the rate budget is exhausted (``paused``).
    """
    payload = job.payload or {}
    windows = _windows(payload)
    batch_size = int(payload.get("batch_size", DEFAULT_BATCH_SIZE))
    prior = job.progress or {}
    written = int(prior.get("observations_written", 0))
    reads = int(prior.get("reads", 0))

    targets = metrics_store.resolve_sku_targets(db, job.store_id)
    pdp_by_sku = {t.sku: t.pdp_id for t in targets}
    batches = _batches([t.sku for t in targets], batch_size)

    # A flat batch index across (window, batch) makes the resume cursor a single integer: the next
    # unit to process. With no SKUs there is nothing to read — finish immediately.
    units = len(windows) * len(batches)
    start = int(job.item_cursor) if job.item_cursor else 0

    for unit in range(start, units):
        window_idx, batch_idx = divmod(unit, len(batches))
        window = windows[window_idx]
        batch = batches[batch_idx]
        try:
            result = adapter.read_reports(tuple(batch), window)
        except RateBudgetExceeded:
            # Slow, don't spin: park with the cursor for the unit we could not read.
            cursor = str(unit)
            queue.pause_job(
                db,
                job,
                progress=_progress(written, reads, "rate_budget_paused", cursor),
                item_cursor=cursor,
            )
            db.commit()
            return MetricsIngestOutcome(state="paused", observations_written=written, reads=reads)

        reads += 1
        # A missing window (report_id is None) or a SKU absent from the report yields no rows —
        # absent, never zero-filled. build_observations also drops any row with nothing supplied.
        observations = (
            metrics_store.build_observations(
                result.rows,
                window=window.value,
                source_report_id=result.report_id,
                supplied_kpis=result.supplied_kpis,
                pdp_by_sku=pdp_by_sku,
            )
            if result.report_id is not None
            else []
        )
        written += metrics_store.record_observations(db, job.store_id, observations)

        # Durable batch boundary: observations + the cursor advance commit together, so a crash
        # here resumes from the next unit and never double-counts a committed batch.
        next_cursor = str(unit + 1)
        queue.heartbeat(
            db,
            job,
            progress=_progress(written, reads, "reading", next_cursor),
            item_cursor=next_cursor,
        )
        db.commit()

    queue.finish_job(db, job, progress=_progress(written, reads, "done", None))
    db.commit()
    return MetricsIngestOutcome(state="succeeded", observations_written=written, reads=reads)


__all__ = [
    "DEFAULT_WINDOWS",
    "DEFAULT_BATCH_SIZE",
    "MetricsIngestOutcome",
    "run_metrics_ingest",
]
