"""Catalog endpoints — ingestion status for the connect wizard (spec 06 §2/§3, spec 01 §2).

The omnibox resolve/search endpoints are M2; what M1 unit 3 exposes is **ingestion status**: the
wizard shows the catalog filling in as the background ingest job pages through it. Store-scoped
(``require_membership``), read-only, poll-shaped (spec 06 §3: long-running work reports via job
status).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from pdpd.auth.dependencies import get_db, require_membership
from pdpd.db.models.identity import StoreUser
from pdpd.workers import queue

router = APIRouter(prefix="/catalog", tags=["catalog"])


class IngestionStatus(BaseModel):
    store_id: str
    job_id: str | None
    # "none" when no ingest has ever been enqueued; otherwise the job state
    # (pending | running | paused | succeeded | failed).
    state: str
    mode: str | None
    items_upserted: int
    pages: int
    phase: str | None
    updated_at: str | None


@router.get("/{store_id}/ingestion", response_model=IngestionStatus)
def ingestion_status(
    store_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> IngestionStatus:
    """The latest ingest job's state and progress for this store (the wizard's poll target)."""
    job = queue.latest_job(db, store_id=store_id, kind="ingest")
    if job is None:
        return IngestionStatus(
            store_id=str(store_id),
            job_id=None,
            state="none",
            mode=None,
            items_upserted=0,
            pages=0,
            phase=None,
            updated_at=None,
        )
    progress = job.progress or {}
    return IngestionStatus(
        store_id=str(store_id),
        job_id=str(job.id),
        state=job.state,
        mode=progress.get("mode"),
        items_upserted=int(progress.get("items_upserted", 0)),
        pages=int(progress.get("pages", 0)),
        phase=progress.get("phase"),
        updated_at=job.updated_at.isoformat() if job.updated_at else None,
    )
