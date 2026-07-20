"""The daily reconciliation sweep (spec 01 §2).

Webhooks keep the identifier index fresh incrementally, but deliveries can be missed (downtime,
a platform hiccup). The safety net is a **daily reconciliation sweep**: enqueue one ingest job
per connected store to re-page its catalog and reconcile the index (the ingest upsert is
idempotent, so a re-page picks up anything the webhooks missed). The sweep is an *enqueuer* — a
scheduler (cron, a later observability unit) calls it daily; the workers do the actual paging.

It **coalesces** onto any in-flight ingest for a store (via
:func:`~pdpd.workers.queue.ensure_ingest_job`), so a store already ingesting is not handed a
redundant second job.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.identity import StoreConnection
from pdpd.db.models.jobs import Job
from pdpd.workers import queue


def enqueue_reconciliation_sweep(db: DbSession) -> list[Job]:
    """Enqueue a ``reconcile`` ingest job for every store with an active read connection.

    Returns the jobs touched (freshly created or the coalesced in-flight ones). Does not commit.
    """
    store_ids = (
        db.execute(
            select(StoreConnection.store_id)
            .where(StoreConnection.scope == "read", StoreConnection.status == "active")
            .distinct()
        )
        .scalars()
        .all()
    )

    jobs: list[Job] = []
    for store_id in store_ids:
        jobs.append(queue.ensure_ingest_job(db, store_id=store_id, mode="reconcile"))
    return jobs


__all__ = ["enqueue_reconciliation_sweep"]
