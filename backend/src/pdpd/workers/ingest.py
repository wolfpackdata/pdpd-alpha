"""The catalog ingest job handler (spec 01 §2, spec 02 §4).

Pages the connected store's catalog through the adapter's ``list_catalog`` and folds each page
into the identifier index (``pdp`` rows) idempotently. The design targets three properties the
issue calls out:

* **Resumable mid-catalog.** Each page commits its upserts **together with** the job's
  ``item_cursor`` advance, so a crash resumes from the last committed page — never from the top,
  never skipping. The index "works on what's ingested so far" (spec 01 §2) because committed
  pages are visible immediately.
* **Idempotent per item.** The upsert is keyed on the ``uq_pdp_identity`` index, so re-seeing an
  item (a resumed page, a reconciliation re-page, a webhook-driven refresh) updates its row
  rather than duplicating it.
* **Rate-budget honored.** Every ``list_catalog`` call passes through the per-store rate budget
  at the adapter seam. When the budget is exhausted the job **pauses** with its cursor
  preserved (the run slows; it never burns the budget on retries — spec 01 §12) and resumes
  later with a refilled budget.

Modes (``payload.mode``): ``full`` (the connect-time first ingest), ``reconcile`` (the daily
sweep), and ``refresh`` (a webhook-driven incremental). All three re-page and upsert — the
upsert's idempotency makes a re-page a reconciliation, picking up new and changed items. (Row
*deletion* on a merchant-side product delete is out of this skeleton's scope — spec 03 §2 has
no removed-state column — and is noted for a later unit.)
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.errors import RateBudgetExceeded
from pdpd.adapters.interface import PlatformAdapter
from pdpd.catalog.index import upsert_catalog_items
from pdpd.db.models.jobs import Job
from pdpd.workers import queue


@dataclass(frozen=True)
class IngestOutcome:
    """The result of an ingest run: terminal state plus the running totals."""

    state: str  # "succeeded" | "paused"
    items_upserted: int
    pages: int


def _progress(
    mode: str, items_upserted: int, pages: int, phase: str, next_cursor: str | None
) -> dict:
    return {
        "mode": mode,
        "items_upserted": items_upserted,
        "pages": pages,
        "phase": phase,
        "next_cursor": next_cursor,
    }


def run_ingest(db: DbSession, job: Job, adapter: PlatformAdapter) -> IngestOutcome:
    """Ingest the catalog into the identifier index, resuming from ``job.item_cursor``.

    Commits once per page (upserts + cursor) so the run is crash-resumable and the index is
    live as it fills. Returns when the catalog is exhausted (``succeeded``) or the rate budget
    is (``paused``).
    """
    payload = job.payload or {}
    mode = str(payload.get("mode", "full"))
    prior = job.progress or {}
    # Resume the running totals so a reclaimed job's progress is monotonic, not reset.
    items_upserted = int(prior.get("items_upserted", 0))
    pages = int(prior.get("pages", 0))
    cursor = job.item_cursor  # None on a fresh job; the last-committed page boundary on resume

    while True:
        try:
            page = adapter.list_catalog(cursor)
        except RateBudgetExceeded:
            # Slow, don't spin: park with the cursor for the page we could not fetch.
            queue.pause_job(
                db,
                job,
                progress=_progress(mode, items_upserted, pages, "rate_budget_paused", cursor),
                item_cursor=cursor,
            )
            db.commit()
            return IngestOutcome(state="paused", items_upserted=items_upserted, pages=pages)

        items_upserted += upsert_catalog_items(db, job.store_id, page.items)
        pages += 1
        cursor = page.next_cursor

        # Durable page boundary: the upserts and the cursor advance commit together, so a crash
        # here resumes cleanly and never double-writes a committed page.
        queue.heartbeat(
            db,
            job,
            progress=_progress(mode, items_upserted, pages, "paging", cursor),
            item_cursor=cursor,
        )
        db.commit()

        if page.next_cursor is None:
            break

    queue.finish_job(db, job, progress=_progress(mode, items_upserted, pages, "done", None))
    db.commit()
    return IngestOutcome(state="succeeded", items_upserted=items_upserted, pages=pages)


__all__ = ["IngestOutcome", "run_ingest"]
