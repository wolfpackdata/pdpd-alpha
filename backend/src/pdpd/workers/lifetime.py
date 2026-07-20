"""The draft/WIP lifetime sweeps (spec 01 §4.3, §13, issue #34).

Draft economics has two clocks: a **saved draft PDP lives 30 days**, and an **abandoned WIP
option lives 3 days**. Both are reclaimed by a sweep that runs as an ordinary queue job (spec 01
§13) — enqueued per store by a scheduler (cron, a later observability unit), claimed and driven
by the worker runtime like any other job.

The sweep is **clock-injectable**: the pure sweep functions take ``now`` so a test can advance
the clock without waiting real days, and the job handler reads an optional injected clock from
its payload (``payload["now"]``, ISO-8601) — falling back to the real clock in production. That
is what "lifetime sweeps via job clock injection" means in the tests.

* **Abandoned WIPs** past their stored ``expires_at`` (slid forward on each turn) are deleted —
  a WIP never enters version history, so reclaiming it loses nothing durable.
* **Saved drafts** older than 30 days are deleted. A draft is an immutable ``pdp_version``
  (``kind=draft``), so its age is measured from ``created_at``; the DB triggers already permit
  deleting a ``draft`` row (never a ``baseline``/``published`` one), and the ``ON DELETE
  CASCADE`` on ``media_item.draft_version_id`` removes the draft's media in the same act (spec
  01 §5) — draft-media lifetime follows its draft.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.editing import WipState
from pdpd.db.models.identity import StoreConnection
from pdpd.db.models.jobs import Job
from pdpd.db.models.versions import PdpVersion
from pdpd.workers import queue

#: A saved draft PDP lives 30 days (spec 01 §4.3).
SAVED_DRAFT_LIFETIME_DAYS = 30
#: An abandoned WIP option lives 3 days (spec 01 §4.3); enforced via ``wip_state.expires_at``.
ABANDONED_WIP_LIFETIME_DAYS = 3


@dataclass(frozen=True)
class SweepOutcome:
    """What one lifetime sweep reclaimed."""

    state: str  # always "succeeded" for the handler
    drafts_swept: int
    wips_swept: int


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def sweep_abandoned_wips(
    db: DbSession, *, now: dt.datetime, store_id: uuid.UUID | None = None
) -> int:
    """Delete WIPs past their abandoned horizon (``expires_at < now``). Returns how many."""
    stmt = delete(WipState).where(WipState.expires_at < now)
    if store_id is not None:
        stmt = stmt.where(WipState.store_id == store_id)
    result = db.execute(stmt, execution_options={"synchronize_session": False})
    return int(result.rowcount or 0)


def sweep_expired_drafts(
    db: DbSession, *, now: dt.datetime, store_id: uuid.UUID | None = None
) -> int:
    """Delete saved drafts older than 30 days. Their draft media cascades away (spec 01 §5).

    Returns how many drafts were swept. A per-row BEFORE DELETE trigger admits only ``draft``
    rows (``baseline``/``published`` are permanent), and the media FK cascade removes each
    draft's media in the same statement.
    """
    cutoff = now - dt.timedelta(days=SAVED_DRAFT_LIFETIME_DAYS)
    stmt = delete(PdpVersion).where(PdpVersion.kind == "draft", PdpVersion.created_at < cutoff)
    if store_id is not None:
        stmt = stmt.where(PdpVersion.store_id == store_id)
    result = db.execute(stmt, execution_options={"synchronize_session": False})
    return int(result.rowcount or 0)


def run_lifetime_sweep(db: DbSession, job: Job, _adapter: object = None) -> SweepOutcome:
    """Job handler: sweep this store's expired drafts and abandoned WIPs (spec 01 §13).

    Store-scoped (``job.store_id``). The clock is injectable via ``payload["now"]`` (ISO-8601) so
    a test can advance it; production uses the real clock. Commits once — the two deletes are one
    maintenance transaction.
    """
    payload = job.payload or {}
    now = _now()
    injected = payload.get("now")
    if injected:
        now = dt.datetime.fromisoformat(injected)
        if now.tzinfo is None:
            now = now.replace(tzinfo=dt.UTC)

    drafts = sweep_expired_drafts(db, now=now, store_id=job.store_id)
    wips = sweep_abandoned_wips(db, now=now, store_id=job.store_id)

    queue.finish_job(
        db, job, progress={"drafts_swept": drafts, "wips_swept": wips, "phase": "done"}
    )
    db.commit()
    return SweepOutcome(state="succeeded", drafts_swept=drafts, wips_swept=wips)


def enqueue_lifetime_sweep(db: DbSession, *, now: dt.datetime | None = None) -> list[Job]:
    """Enqueue a ``lifetime`` sweep job for every store with an active read connection.

    A scheduler calls this (daily); the workers do the sweeping. ``now`` is threaded into each
    job's payload when supplied (clock injection for tests). Does not commit.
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
    payload = {"now": now.isoformat()} if now is not None else None
    return [queue.enqueue(db, store_id=sid, kind="lifetime", payload=payload) for sid in store_ids]


__all__ = [
    "SAVED_DRAFT_LIFETIME_DAYS",
    "ABANDONED_WIP_LIFETIME_DAYS",
    "SweepOutcome",
    "sweep_abandoned_wips",
    "sweep_expired_drafts",
    "run_lifetime_sweep",
    "enqueue_lifetime_sweep",
]
