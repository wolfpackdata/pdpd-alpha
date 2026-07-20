"""The Postgres job queue: claim, enqueue, heartbeat, and finalize (spec 02 §2/§4).

The queue is the ``job`` table. A worker claims work with ``SELECT … FOR UPDATE SKIP LOCKED``
so any number of workers contend on the same table without ever double-claiming a row
(:func:`claim_job`). Claiming flips ``pending`` → ``running`` and stamps ``updated_at`` as the
lease heartbeat; a job whose worker dies leaves it ``running`` with a stale ``updated_at``, and
:func:`claim_job` reclaims it once the lease expires — that is what makes work resumable across
a crash (spec 01 §20: jobs are resumable and idempotent).

Nothing here commits: the caller owns the transaction boundary, because a job's durable unit of
progress (a page of catalog upserts **plus** the cursor advance) must commit atomically.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.jobs import Job

#: Default lease before a ``running`` job is considered abandoned and reclaimable (spec 02 §4).
DEFAULT_LEASE_SECONDS = 300
#: Default cooldown before a ``paused`` job (e.g. rate-budget backoff) is reactivated.
DEFAULT_COOLDOWN_SECONDS = 60
#: Attempts before a repeatedly-failing job is parked in ``failed`` rather than reclaimed.
DEFAULT_MAX_ATTEMPTS = 5


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def claim_job(
    db: DbSession,
    *,
    kinds: Sequence[str],
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> Job | None:
    """Claim the oldest available job of ``kinds``, or ``None`` if none is claimable.

    "Available" is a ``pending`` job **or** a ``running`` job whose lease has expired (its
    worker died). The row is locked ``FOR UPDATE SKIP LOCKED`` so concurrent workers skip a row
    another worker already holds — no two workers ever claim the same job. On claim the job goes
    ``running``, ``attempts`` increments, and ``updated_at`` is refreshed (the lease heartbeat).

    Does not commit — the caller commits to make the claim durable (and release the row lock).
    """
    lease_cutoff = _now() - dt.timedelta(seconds=lease_seconds)
    stmt = (
        select(Job)
        .where(
            Job.kind.in_(tuple(kinds)),
            or_(
                Job.state == "pending",
                and_(Job.state == "running", Job.updated_at < lease_cutoff),
            ),
        )
        .order_by(Job.created_at)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    job = db.execute(stmt).scalars().first()
    if job is None:
        return None
    job.state = "running"
    job.attempts = (job.attempts or 0) + 1
    job.updated_at = _now()
    db.flush()
    return job


def heartbeat(
    db: DbSession,
    job: Job,
    *,
    progress: dict | None = None,
    item_cursor: str | None = None,
) -> None:
    """Refresh the lease and (optionally) persist progress + the resume cursor.

    Called at each durable boundary (a committed page): it keeps the lease alive so the job is
    not reclaimed out from under a live worker, and records where a resume would pick up.
    """
    if progress is not None:
        job.progress = progress
    job.item_cursor = item_cursor
    job.updated_at = _now()
    db.flush()


def finish_job(db: DbSession, job: Job, *, progress: dict | None = None) -> None:
    """Mark a job ``succeeded`` and clear its resume cursor."""
    if progress is not None:
        job.progress = progress
    job.state = "succeeded"
    job.item_cursor = None
    job.updated_at = _now()
    db.flush()


def pause_job(
    db: DbSession, job: Job, *, progress: dict | None = None, item_cursor: str | None
) -> None:
    """Park a job in ``paused`` with its resume cursor preserved (e.g. rate-budget backoff).

    A paused job is not claimed again until :func:`reactivate_paused_jobs` returns it to
    ``pending`` after a cooldown — so an exhausted rate budget slows the run instead of burning
    the budget on tight retries (spec 01 §12 failure modes).
    """
    if progress is not None:
        job.progress = progress
    job.state = "paused"
    job.item_cursor = item_cursor
    job.updated_at = _now()
    db.flush()


def fail_job(db: DbSession, job: Job, *, error: str, progress: dict | None = None) -> None:
    """Park a job in ``failed`` (attempts exhausted). Its cursor is kept for forensics."""
    merged = dict(progress if progress is not None else (job.progress or {}))
    merged["error"] = error
    job.progress = merged
    job.state = "failed"
    job.updated_at = _now()
    db.flush()


def reactivate_paused_jobs(
    db: DbSession,
    *,
    kinds: Sequence[str],
    cooldown_seconds: int = DEFAULT_COOLDOWN_SECONDS,
) -> int:
    """Return ``paused`` jobs older than the cooldown to ``pending``; return how many.

    The real backoff refill lives at the rate-budget seam; this is the queue-side half — a
    paused job becomes claimable again once its cooldown elapses.
    """
    cutoff = _now() - dt.timedelta(seconds=cooldown_seconds)
    rows = (
        db.execute(
            select(Job)
            .where(Job.kind.in_(tuple(kinds)), Job.state == "paused", Job.updated_at < cutoff)
            .with_for_update(skip_locked=True)
        )
        .scalars()
        .all()
    )
    for job in rows:
        job.state = "pending"
        job.updated_at = _now()
    db.flush()
    return len(rows)


def enqueue(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    kind: str,
    payload: dict | None = None,
) -> Job:
    """Insert a fresh ``pending`` job. Does not commit."""
    job = Job(store_id=store_id, kind=kind, state="pending", payload=payload or {})
    db.add(job)
    db.flush()
    return job


def ensure_ingest_job(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    mode: str,
    payload: dict | None = None,
) -> Job:
    """Enqueue an ingest job for a store, **coalescing** onto an in-flight one.

    Webhook bursts and the daily reconciliation sweep must not pile up redundant full re-pages:
    if the store already has a ``pending`` or ``running`` ingest job, that one is returned
    (it will pick up the current catalog state) rather than a duplicate being queued. This is
    the idempotency of the incremental-refresh path (spec 06 §4).
    """
    existing = (
        db.execute(
            select(Job)
            .where(
                Job.store_id == store_id,
                Job.kind == "ingest",
                Job.state.in_(("pending", "running")),
            )
            .order_by(Job.created_at)
            .limit(1)
        )
        .scalars()
        .first()
    )
    if existing is not None:
        return existing
    body = {"mode": mode}
    if payload:
        body.update(payload)
    return enqueue(db, store_id=store_id, kind="ingest", payload=body)


def ensure_metrics_job(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    payload: dict | None = None,
) -> Job:
    """Enqueue a metrics (report-ingestion) job for a store, **coalescing** onto an in-flight one.

    The metrics read is scheduled (daily [ASSUMPTION], spec 01 §14) and idempotent, so a second
    enqueue while one is already ``pending``/``running`` returns the existing job rather than
    piling up a redundant full re-read — the same coalescing discipline as
    :func:`ensure_ingest_job`.
    """
    existing = (
        db.execute(
            select(Job)
            .where(
                Job.store_id == store_id,
                Job.kind == "metrics",
                Job.state.in_(("pending", "running")),
            )
            .order_by(Job.created_at)
            .limit(1)
        )
        .scalars()
        .first()
    )
    if existing is not None:
        return existing
    return enqueue(db, store_id=store_id, kind="metrics", payload=payload or {})


def latest_job(db: DbSession, *, store_id: uuid.UUID, kind: str) -> Job | None:
    """The most recent job of ``kind`` for a store — what the status endpoint reports."""
    return (
        db.execute(
            select(Job)
            .where(Job.store_id == store_id, Job.kind == kind)
            .order_by(sa.desc(Job.created_at))
            .limit(1)
        )
        .scalars()
        .first()
    )


__all__ = [
    "DEFAULT_LEASE_SECONDS",
    "DEFAULT_COOLDOWN_SECONDS",
    "DEFAULT_MAX_ATTEMPTS",
    "claim_job",
    "heartbeat",
    "finish_job",
    "pause_job",
    "fail_job",
    "reactivate_paused_jobs",
    "enqueue",
    "ensure_ingest_job",
    "ensure_metrics_job",
    "latest_job",
]
