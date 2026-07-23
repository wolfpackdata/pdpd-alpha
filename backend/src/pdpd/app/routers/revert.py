"""Revert endpoints — single PDP and whole bulk run (spec 01 §11, FR-5; issue #56).

Store-scoped and CSRF-protected. Deliberately **not** ``desktop_only``: publish is a desktop-only
surface, but revert is the one live-touching action the mobile view carries (spec 01 §18), so
gating it on desktop would break the mobile safety valve.

* ``POST /stores/{store_id}/pdps/{pdp_id}/revert`` — re-push a stored version. The publish
  sequence's own outcomes (judge block, your-page-changed, auto-revert, push failure) come back
  as a 409 carrying the reason, exactly as they do for a publish; only a *precondition* failure
  (missing confirmation, unknown version, a target that was never live) is a 4xx of its own.
* ``POST /stores/{store_id}/bulk-runs/{bulk_run_id}/revert`` — queue the whole run as one job
  (**202 + job id**, per spec 06 §3's long-running-operation convention).
* ``GET  /stores/{store_id}/bulk-runs/{bulk_run_id}/revert`` — that job's per-page report.

Every route here requires an explicit ``confirm`` — spec 01 §11's *are you sure*. The service
checks it again before touching an adapter, so the confirmation is not merely an edge concern.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.registry import UnsupportedPlatformError, build_adapter
from pdpd.app.schemas import ReportOut, report_out
from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    get_db,
    require_csrf,
    require_membership,
)
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.identity import Store, StoreUser
from pdpd.db.models.jobs import Job
from pdpd.seams import Seams
from pdpd.stores import publish as publish_service
from pdpd.stores import revert as revert_service
from pdpd.stores.publish_consent import WriteConnectionRequired
from pdpd.workers import bulk_revert as bulk_revert_service

router = APIRouter(prefix="/stores", tags=["revert"])

# A revert's outcomes are re-presented, not server errors — the same mapping publish uses, plus
# the idempotent no-op, which is a plain 200 (the page already shows the target).
_OUTCOME_STATUS = {
    publish_service.PUBLISHED: status.HTTP_200_OK,
    revert_service.ALREADY_REVERTED: status.HTTP_200_OK,
    publish_service.YOUR_PAGE_CHANGED: status.HTTP_409_CONFLICT,
    publish_service.JUDGE_BLOCKED: status.HTTP_409_CONFLICT,
    publish_service.REFUSED_BUILDER: status.HTTP_409_CONFLICT,
    publish_service.REFUSED_HEADLESS: status.HTTP_409_CONFLICT,
    publish_service.AUTO_REVERTED: status.HTTP_409_CONFLICT,
    publish_service.PUSH_FAILED: status.HTTP_409_CONFLICT,
}


def get_seams(request: Request) -> Seams:
    return request.app.state.seams


def _adapter_for(platform: str):
    try:
        return build_adapter(platform)
    except UnsupportedPlatformError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


# --- schemas -----------------------------------------------------------------------------------
class RevertIn(BaseModel):
    """A single-PDP revert request. ``confirm`` is spec 01 §11's *are you sure*."""

    version_id: uuid.UUID
    confirm: bool = Field(
        default=False,
        description="Must be true — reverting rewrites the live page.",
    )


class BulkRevertIn(BaseModel):
    confirm: bool = Field(default=False)


class RevertOut(BaseModel):
    status: str
    message: str
    pdp_id: str
    target_version_id: str
    #: The appended version — a revert never mutates, so a successful revert always produces a
    #: *new* id here, never the target's.
    version_id: str | None = None
    provenance: str | None = None
    metered: bool = False
    report: ReportOut | None = None


class BulkRevertJobOut(BaseModel):
    job_id: str
    bulk_run_id: str
    state: str
    pages: int = 0
    reverted: int = 0
    already_reverted: int = 0
    failed: int = 0
    items: list[dict] = []


# --- single revert -------------------------------------------------------------------------------
@router.post("/{store_id}/pdps/{pdp_id}/revert", response_model=RevertOut)
def revert_pdp(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    payload: RevertIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
):
    """Revert this PDP to a stored version by re-pushing it (spec 01 §11).

    Appends; never rewinds. Costs no credits. Never strips media pdpd added. The safety judges
    run invisibly — you do not see a Preservation Report on the way in, but a hard fail comes
    back here as a 409 with one attached, and the revert is blocked pending your call.
    """
    pdp = db.get(Pdp, pdp_id)
    if pdp is None or pdp.store_id != store_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="PDP not found")
    store = db.get(Store, store_id)

    try:
        outcome = revert_service.revert_pdp_to_version(
            db,
            store_id=store_id,
            version_id=payload.version_id,
            user_id=ctx.user.id,
            adapter=_adapter_for(store.platform),
            blobs=seams.blobs,
            gateway=seams.model,
            confirmed=payload.confirm,
            pdp_id=pdp_id,
        )
    except revert_service.RevertConfirmationRequired as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except revert_service.RevertTargetNotLive as exc:
        # The version exists — it is simply not a thing that was ever live, so it is not a thing
        # to return to. 400 rather than 404 says exactly that, and the reason code is what the
        # client renders from (D-023).
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"reason": "not_a_revert_target", "message": str(exc)},
        ) from exc
    except revert_service.RevertTargetError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except WriteConnectionRequired as exc:
        # The same actionable write-authorization moment publish surfaces, in the same shape
        # (D-013): reverting writes to the live store, so it needs the same authorization — and it
        # degrades the same way, distinguishing a revoked authorization from a never-granted one
        # via ``reason_code`` (issue #88). The client authors the sentence from the code (D-023).
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail={"reason": exc.reason_code, "message": str(exc)},
        ) from exc
    except publish_service.PublishError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    db.commit()

    push = outcome.publish
    body = RevertOut(
        status=outcome.status,
        message=outcome.message,
        pdp_id=str(outcome.pdp_id),
        target_version_id=str(outcome.target_version_id),
        version_id=(
            str(push.version.id) if push is not None and push.version is not None else None
        ),
        provenance=(
            push.version.provenance if push is not None and push.version is not None else None
        ),
        metered=False,  # structural: a revert is the one publish path that bills nothing (FR-5)
        report=report_out(push.report) if push is not None and push.report is not None else None,
    )
    code = _OUTCOME_STATUS.get(outcome.status, status.HTTP_409_CONFLICT)
    if code == status.HTTP_200_OK:
        return body
    return JSONResponse(status_code=code, content=body.model_dump())


# --- bulk-run revert ------------------------------------------------------------------------------
def _job_out(job: Job, bulk_run_id: uuid.UUID) -> BulkRevertJobOut:
    progress = job.progress or {}
    items = progress.get("items") or {}
    return BulkRevertJobOut(
        job_id=str(job.id),
        bulk_run_id=str(bulk_run_id),
        state=job.state,
        pages=int(progress.get("pages", 0)),
        reverted=int(progress.get("reverted", 0)),
        already_reverted=int(progress.get("already_reverted", 0)),
        failed=int(progress.get("failed", 0)),
        items=list(items.values()) if isinstance(items, dict) else [],
    )


@router.post(
    "/{store_id}/bulk-runs/{bulk_run_id}/revert",
    response_model=BulkRevertJobOut,
    # Spec 06 §3: every long-running operation — bulk reverts named explicitly — answers
    # **202 + job id**, with progress by polling the GET below. The work has been accepted, not
    # done; a 200 here would claim the pages were already reverted.
    status_code=status.HTTP_202_ACCEPTED,
)
def revert_bulk_run(
    store_id: uuid.UUID,
    bulk_run_id: uuid.UUID,
    payload: BulkRevertIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> BulkRevertJobOut:
    """Queue a revert of an entire bulk run — one resumable job, reported per page (spec 01 §11).

    Returns immediately with the job; poll the GET for progress. Asking twice while a revert of
    the same run is in flight returns the same job rather than racing a second one over the same
    live pages.
    """
    if not payload.confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reverting a bulk run rewrites every page it touched — confirm the revert.",
        )
    plan = revert_service.bulk_run_revert_plan(db, store_id=store_id, bulk_run_id=bulk_run_id)
    if not plan:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="no versions for that bulk run"
        )
    job = bulk_revert_service.enqueue_bulk_revert(
        db, store_id=store_id, bulk_run_id=bulk_run_id, user_id=ctx.user.id
    )
    db.commit()
    return _job_out(job, bulk_run_id)


@router.get("/{store_id}/bulk-runs/{bulk_run_id}/revert", response_model=BulkRevertJobOut)
def bulk_run_revert_status(
    store_id: uuid.UUID,
    bulk_run_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> BulkRevertJobOut:
    """The bulk revert's per-page report: what reverted, what was already reverted, what failed."""
    from sqlalchemy import desc, select

    # Anchored on the store + kind index and narrowed in the database by the payload's run id, so
    # this stays a lookup rather than a scan of every bulk job the store ever queued.
    job = db.scalars(
        select(Job)
        .where(
            Job.store_id == store_id,
            Job.kind == "bulk",
            Job.payload["bulk_run_id"].astext == str(bulk_run_id),
            Job.payload["action"].astext == bulk_revert_service.BULK_REVERT_ACTION,
        )
        .order_by(desc(Job.created_at))
    ).first()
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="no revert job for that bulk run"
        )
    return _job_out(job, bulk_run_id)
