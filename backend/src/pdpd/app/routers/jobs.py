"""Jobs + activity-log read endpoints (spec 06 §2; ADR 0005).

Two store-scoped reads that back the desktop **jobs view** and are, per ADR 0005, part of the
mobile scope — "background jobs + activity log (a requirement, for debugging and security)". They
are the *same* endpoints on both surfaces; the mobile PWA does not get a parallel API.

* ``GET /stores/{store_id}/jobs`` — the background-job queue for this store (ingest, bulk,
  watch, metrics, digest, lifetime), newest first, with a progress summary. Optional
  ``state`` / ``kind`` filters narrow it in the database rather than in the client.
* ``GET /stores/{store_id}/activity`` — the append-only audit log (spec 03 §9, spec 08 §4):
  who changed which page, when, and — where the action carried one — the prompt. Newest first.

Both are **reads gated only by membership** (the tenant boundary): a job list and an activity
log are a debugging-and-security surface for anyone with a seat on the store, not an admin-only
or metrics-gated one. Neither writes anything, so neither is CSRF-gated.
"""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.orm import Session as DbSession

from pdpd.auth.dependencies import get_db, require_membership
from pdpd.db.models.audit import AuditLog
from pdpd.db.models.identity import StoreUser
from pdpd.db.models.jobs import Job

router = APIRouter(prefix="/stores", tags=["jobs-activity"])


# --- schemas -----------------------------------------------------------------------------------
class JobOut(BaseModel):
    """One background job, with the counts the status surface reads out of its progress blob."""

    id: str
    kind: str
    state: str
    #: A compact roll-up of ``job.progress`` — the counts a watcher wants without the per-item
    #: ledger. ``items`` is deliberately *not* included: the per-page detail lives on the
    #: operation's own endpoint (e.g. the bulk-revert status route), keyed by the same job.
    progress: dict
    created_at: dt.datetime
    updated_at: dt.datetime


class JobsOut(BaseModel):
    jobs: list[JobOut]


class ActivityOut(BaseModel):
    """One audit-log entry — the immutable record of a thing pdpd did to the store."""

    id: str
    action: str
    subject_type: str | None
    subject_id: str | None
    user_id: str | None
    prompt_text: str | None
    created_at: dt.datetime


class ActivityLogOut(BaseModel):
    entries: list[ActivityOut]


_PROGRESS_SUMMARY_KEYS = ("pages", "reverted", "already_reverted", "failed", "processed", "total")


def _progress_summary(progress: dict | None) -> dict:
    """The counts, not the ledger: keep the scalar roll-ups, drop the per-item ``items`` map.

    A job's ``progress`` carries both a handful of counts and, for a fanned-out run, an ``items``
    map with one entry per page. The list view wants the former and would be swamped by the
    latter, so this projects to the known summary keys — the per-item detail stays on the
    operation's own status endpoint.
    """
    if not progress:
        return {}
    return {k: progress[k] for k in _PROGRESS_SUMMARY_KEYS if k in progress}


# --- jobs ---------------------------------------------------------------------------------------
@router.get("/{store_id}/jobs", response_model=JobsOut)
def list_jobs(
    store_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
    state: str | None = Query(default=None),
    kind: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> JobsOut:
    """This store's background jobs, newest first — the queue the jobs view polls.

    Store-scoped by ``require_membership`` (the tenant boundary): a job list never crosses stores.
    ``state`` / ``kind`` filter in the database; ``limit`` caps the page (50 by default, 200 max).
    """
    query = select(Job).where(Job.store_id == store_id)
    if state is not None:
        query = query.where(Job.state == state)
    if kind is not None:
        query = query.where(Job.kind == kind)
    rows = db.scalars(query.order_by(desc(Job.created_at)).limit(limit)).all()
    return JobsOut(
        jobs=[
            JobOut(
                id=str(job.id),
                kind=job.kind,
                state=job.state,
                progress=_progress_summary(job.progress),
                created_at=job.created_at,
                updated_at=job.updated_at,
            )
            for job in rows
        ]
    )


# --- activity log -------------------------------------------------------------------------------
@router.get("/{store_id}/activity", response_model=ActivityLogOut)
def list_activity(
    store_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
    limit: int = Query(default=100, ge=1, le=500),
) -> ActivityLogOut:
    """The store's activity log, newest first — every recorded action pdpd took on the store.

    The log is append-only at the database layer (UPDATE/DELETE refused by trigger, M0 migration),
    so this read cannot show a record that was quietly rewritten. Store-scoped by membership.
    """
    rows = db.scalars(
        select(AuditLog)
        .where(AuditLog.store_id == store_id)
        .order_by(desc(AuditLog.created_at))
        .limit(limit)
    ).all()
    return ActivityLogOut(
        entries=[
            ActivityOut(
                id=str(entry.id),
                action=entry.action,
                subject_type=entry.subject_type,
                subject_id=entry.subject_id,
                user_id=str(entry.user_id) if entry.user_id else None,
                prompt_text=entry.prompt_text,
                created_at=entry.created_at,
            )
            for entry in rows
        ]
    )
