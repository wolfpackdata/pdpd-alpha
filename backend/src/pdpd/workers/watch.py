"""The watch job — a clock-injectable queue job that detects, drafts, and digests (issue #98).

Spec 01 §13: everything long-running is a job. A watch tick is one, and it follows exactly the
pattern the lifetime sweeps established (:mod:`pdpd.workers.lifetime`) — **the clock is injected
through the payload** (``payload["now"]``, ISO-8601), falling back to the real clock in production,
so a test drives a year of monthly ticks in milliseconds instead of waiting for one.

Two shapes of payload, one handler:

* ``{"trigger": "scheduled"}`` — the scheduler's tick. The job runs every **due** watch for its
  store, where "due" is the preset's placed day having arrived (:mod:`pdpd.sources.schedule`).
* ``{"trigger": "on_demand", "watch_ids": [...]}`` — *"look for changes now"* in bulk. The named
  watches run regardless of placement, because a person asked.

The single-source *"look for changes now"* does not come through here at all: it runs inline in
the request so the merchant gets an answer, through the very same
:func:`pdpd.sources.watch.run_watches`. One run path, three entry points.

The handler takes the adapter its signature requires and **never uses it** — deliberately. A watch
cannot reach the merchant's store: it drafts and it notifies, and a person publishes.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.identity import StoreConnection
from pdpd.db.models.jobs import Job
from pdpd.db.models.watch import SourceWatch
from pdpd.seams import Seams
from pdpd.sources import watch as watch_service
from pdpd.workers import queue

__all__ = [
    "WatchJobOutcome",
    "run_watch_job",
    "enqueue_watch_tick",
    "enqueue_on_demand_check",
]


@dataclass(frozen=True)
class WatchJobOutcome:
    """What one watch job did — the counts the job's progress records."""

    state: str
    checked: int
    detections: int
    drafts: int
    notification_id: uuid.UUID | None


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _clock(payload: dict) -> dt.datetime:
    """The job's clock: ``payload["now"]`` when injected (tests), the real clock otherwise."""
    injected = payload.get("now")
    if not injected:
        return _now()
    moment = dt.datetime.fromisoformat(injected)
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=dt.UTC)


def run_watch_job(db: DbSession, job: Job, _adapter: object, seams: Seams) -> WatchJobOutcome:
    """Job handler: run this store's due (or named) watches, draft, and raise one digest.

    Commits once — the detections, the drafts, the digest and the job's own progress are one
    transaction, so a crash mid-run leaves no half-digest behind. The rollback restores each
    watch's last-seen content hash along with everything else, so the reclaimed job re-detects the
    same change and lands **exactly one** draft and one digest, not two and not none. Measured: run
    to completion → 1 detection, 1 draft; ``rollback()``; the watch's hash is byte-identical to its
    pre-run value; re-run → 1 detection, 1 draft, and the store ends with 1 notification and 1
    draft version.
    """
    payload = job.payload or {}
    now = _clock(payload)
    trigger = payload.get("trigger") or "scheduled"

    watch_ids = payload.get("watch_ids") or []
    if watch_ids:
        watches = tuple(
            db.scalars(
                select(SourceWatch)
                .where(
                    SourceWatch.store_id == job.store_id,
                    SourceWatch.id.in_([uuid.UUID(str(w)) for w in watch_ids]),
                    SourceWatch.enabled.is_(True),
                )
                .order_by(SourceWatch.created_at, SourceWatch.id)
            ).all()
        )
    else:
        watches = watch_service.due_watches(db, store_id=job.store_id, now=now)

    outcome = watch_service.run_watches(
        db,
        store_id=job.store_id,
        watches=watches,
        now=now,
        gateway=seams.model,
        blobs=seams.blobs,
        fetcher=seams.fetcher,
        trigger=trigger,
    )

    queue.finish_job(
        db,
        job,
        progress={
            "checked": outcome.checked,
            "detections": outcome.detections,
            "drafts": len(outcome.drafted_version_ids),
            "run_id": str(outcome.run_id),
            "notification_id": (str(outcome.notification_id) if outcome.notification_id else None),
            "phase": "done",
        },
    )
    db.commit()
    return WatchJobOutcome(
        state="succeeded",
        checked=outcome.checked,
        detections=outcome.detections,
        drafts=len(outcome.drafted_version_ids),
        notification_id=outcome.notification_id,
    )


def enqueue_watch_tick(db: DbSession, *, now: dt.datetime | None = None) -> list[Job]:
    """Enqueue a scheduled ``watch`` job for every store with an active read connection.

    The scheduler calls this (daily); the workers decide, per store, which watches are due.
    ``now`` is threaded into each payload when supplied — clock injection. Does not commit.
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
    payload: dict = {"trigger": "scheduled"}
    if now is not None:
        payload["now"] = now.isoformat()
    return [
        queue.enqueue(db, store_id=sid, kind="watch", payload=dict(payload)) for sid in store_ids
    ]


def enqueue_on_demand_check(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    watch_ids: list[uuid.UUID],
    now: dt.datetime | None = None,
) -> Job:
    """Enqueue the bulk *"look for changes now"* over ``watch_ids`` — placement is bypassed.

    A person asked, so the placed day is irrelevant; content-hash detection still applies, so a
    bulk check of forty unchanged sources still drafts nothing and notifies nobody.
    """
    payload: dict = {"trigger": "on_demand", "watch_ids": [str(w) for w in watch_ids]}
    if now is not None:
        payload["now"] = now.isoformat()
    return queue.enqueue(db, store_id=store_id, kind="watch", payload=payload)
