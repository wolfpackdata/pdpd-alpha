"""The recurring-source surface: links, watches, "look for changes now", digests (issue #98).

Spec 01 §16.4–16.5, spec 06 §sources/notifications. Store-scoped (``require_membership``); every
mutation carries the CSRF token, like the ingest and binding routes. Refusals are machine-readable
(D-023): a **422** with a ``reason`` code, never a server-authored sentence.

* ``POST/GET/DELETE /stores/{id}/sources/{sid}/pdps`` — which PDPs a source speaks for.
* ``PUT/GET/PATCH/DELETE /stores/{id}/…/watch(es)`` — the fixed presets with day + month-set
  placement, and the pause switch.
* ``POST /stores/{id}/watches/{wid}/check-now`` — the single on-demand check. Runs **inline**, so
  the merchant gets the answer; the fetch is the same one fetch a scheduled tick makes.
* ``POST /stores/{id}/watches/check-now`` — the **bulk** on-demand check. Enqueues one ``watch``
  job; the workers do the fetching.
* ``GET /stores/{id}/notifications`` + ``POST …/{nid}/read`` — the digest inbox.
* ``POST /stores/{id}/editor/pdps/{pdp}/flesh-out`` — *"flesh out my description with the
  manufacturer's details"*: one ordinary editing turn with the bound source as context, ending in a
  **WIP**. It is not a publish route and has no publish path.
* ``POST /stores/{id}/editor/pdps/{pdp}/supersede`` — the surgical part-number swap on the WIP.

Nothing in this module imports a platform adapter or the publish service. A watch drafts and
notifies; a person publishes.
"""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session as DbSession

from pdpd.ai.fence_mask import FenceMaskError
from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    get_db,
    require_csrf,
    require_membership,
)
from pdpd.catalog.css import PreviewBlockedError
from pdpd.db.models.identity import StoreUser
from pdpd.seams import Seams
from pdpd.sources import fleshout as fleshout_service
from pdpd.sources import watch as watch_service
from pdpd.sources.fetcher import SourceFetcher
from pdpd.sources.schedule import WatchPreset
from pdpd.sources.supersession import supersede_part_number
from pdpd.sources.watch import WatchError
from pdpd.stores import editing as editing_service
from pdpd.stores import notifications as notification_service
from pdpd.workers import watch as watch_worker

router = APIRouter(prefix="/stores", tags=["source-watch"])


def get_seams(request: Request) -> Seams:
    return request.app.state.seams


def get_fetcher(request: Request) -> SourceFetcher:
    """The source-fetch seam for this instance (the recording mock — no egress in this build)."""
    return request.app.state.source_fetcher


def _watch_error(exc: WatchError) -> HTTPException:
    code = status.HTTP_422_UNPROCESSABLE_ENTITY
    if exc.reason in (
        watch_service.WatchReason.SOURCE_NOT_FOUND,
        watch_service.WatchReason.WATCH_NOT_FOUND,
        watch_service.WatchReason.PDP_NOT_FOUND,
    ):
        code = status.HTTP_404_NOT_FOUND
    return HTTPException(status_code=code, detail={"reason": exc.reason.value})


# --- schemas ---------------------------------------------------------------------------------
class LinkIn(BaseModel):
    pdp_id: uuid.UUID


class LinkOut(BaseModel):
    source_id: str
    pdp_ids: list[str]


class WatchIn(BaseModel):
    preset: WatchPreset
    #: 1–28 so the placement exists in every month of every year.
    day_of_month: int = Field(default=1, ge=1, le=28)
    #: 1–12: which month of the 3-/6-month set the watch lands in. Ignored by ``monthly``.
    anchor_month: int = Field(default=1, ge=1, le=12)


class WatchOut(BaseModel):
    id: str
    source_id: str
    preset: str
    day_of_month: int
    anchor_month: int
    enabled: bool
    last_content_hash: str | None
    last_checked_at: str | None


class WatchesOut(BaseModel):
    watches: list[WatchOut]


class EnabledIn(BaseModel):
    enabled: bool


class DigestEntryOut(BaseModel):
    watch_id: str
    source_id: str
    pdp_id: str
    outcome: str
    mode: str
    draft_version_id: str | None
    judge_outcome: str | None
    part_number_from: str | None
    part_number_to: str | None


class RunOut(BaseModel):
    run_id: str
    trigger: str
    checked: int
    detections: int
    notification_id: str | None
    entries: list[DigestEntryOut]


class BulkCheckIn(BaseModel):
    #: Empty → every enabled watch in the store.
    watch_ids: list[uuid.UUID] = Field(default_factory=list)


class BulkCheckOut(BaseModel):
    job_id: str
    watch_ids: list[str]


class NotificationOut(BaseModel):
    id: str
    kind: str
    payload: dict
    read_at: str | None
    created_at: str


class NotificationsOut(BaseModel):
    unread: int
    notifications: list[NotificationOut]


class FleshOutIn(BaseModel):
    source_id: uuid.UUID


class FleshOutOut(BaseModel):
    status: str
    body: str
    turn_count: int
    undo_available: bool
    facts_used: int
    reason: str | None = None


class SupersedeIn(BaseModel):
    old_part_number: str
    new_part_number: str
    #: The label the previous-numbers line carries. The **client** owns this wording (D-023); the
    #: server owns only the placement.
    label: str | None = None


class SupersedeOut(BaseModel):
    changed: bool
    body: str
    replacements: int
    previous_part_numbers: list[str]
    reason: str | None = None


def _watch_out(row) -> WatchOut:
    return WatchOut(
        id=str(row.id),
        source_id=str(row.source_id),
        preset=row.preset,
        day_of_month=row.day_of_month,
        anchor_month=row.anchor_month,
        enabled=row.enabled,
        last_content_hash=row.last_content_hash,
        last_checked_at=row.last_checked_at.isoformat() if row.last_checked_at else None,
    )


def _run_out(outcome) -> RunOut:
    return RunOut(
        run_id=str(outcome.run_id),
        trigger=outcome.trigger,
        checked=outcome.checked,
        detections=outcome.detections,
        notification_id=str(outcome.notification_id) if outcome.notification_id else None,
        entries=[
            DigestEntryOut(
                watch_id=str(e.watch_id),
                source_id=str(e.source_id),
                pdp_id=str(e.pdp_id),
                outcome=e.outcome.value,
                mode=e.mode.value,
                draft_version_id=str(e.draft_version_id) if e.draft_version_id else None,
                judge_outcome=e.judge_outcome,
                part_number_from=e.part_number_from,
                part_number_to=e.part_number_to,
            )
            for e in outcome.entries
        ],
    )


# --- source ↔ PDP links ------------------------------------------------------------------------
@router.post("/{store_id}/sources/{source_id}/pdps", response_model=LinkOut)
def link_pdp(
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    payload: LinkIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> LinkOut:
    """Attach a source to a PDP (idempotent). A third source on a page is refused (1–2 only)."""
    try:
        watch_service.link_source_to_pdp(
            db,
            store_id=store_id,
            source_id=source_id,
            pdp_id=payload.pdp_id,
            user_id=ctx.user.id,
        )
    except WatchError as exc:
        raise _watch_error(exc) from exc
    ids = watch_service.linked_pdp_ids(db, store_id=store_id, source_id=source_id)
    return LinkOut(source_id=str(source_id), pdp_ids=[str(i) for i in ids])


@router.get("/{store_id}/sources/{source_id}/pdps", response_model=LinkOut)
def get_links(
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> LinkOut:
    """The PDPs this source speaks for."""
    ids = watch_service.linked_pdp_ids(db, store_id=store_id, source_id=source_id)
    return LinkOut(source_id=str(source_id), pdp_ids=[str(i) for i in ids])


@router.delete("/{store_id}/sources/{source_id}/pdps/{pdp_id}", response_model=LinkOut)
def unlink_pdp(
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    pdp_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> LinkOut:
    """Detach a source from a PDP."""
    watch_service.unlink_source_from_pdp(db, store_id=store_id, source_id=source_id, pdp_id=pdp_id)
    ids = watch_service.linked_pdp_ids(db, store_id=store_id, source_id=source_id)
    return LinkOut(source_id=str(source_id), pdp_ids=[str(i) for i in ids])


# --- watches ----------------------------------------------------------------------------------
@router.put("/{store_id}/sources/{source_id}/watch", response_model=WatchOut)
def put_watch(
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    payload: WatchIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> WatchOut:
    """Place (or re-place) the watch on a source. One watch per source; the presets are fixed."""
    try:
        row = watch_service.create_watch(
            db,
            store_id=store_id,
            source_id=source_id,
            user_id=ctx.user.id,
            preset=payload.preset.value,
            day_of_month=payload.day_of_month,
            anchor_month=payload.anchor_month,
        )
    except WatchError as exc:
        raise _watch_error(exc) from exc
    return _watch_out(row)


@router.get("/{store_id}/watches", response_model=WatchesOut)
def list_watches(
    store_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> WatchesOut:
    """This store's watches."""
    return WatchesOut(
        watches=[_watch_out(w) for w in watch_service.list_watches(db, store_id=store_id)]
    )


@router.patch("/{store_id}/watches/{watch_id}", response_model=WatchOut)
def patch_watch(
    store_id: uuid.UUID,
    watch_id: uuid.UUID,
    payload: EnabledIn,
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> WatchOut:
    """Pause or resume a watch without losing its placement or its last-seen hash."""
    try:
        row = watch_service.set_watch_enabled(
            db, store_id=store_id, watch_id=watch_id, enabled=payload.enabled
        )
    except WatchError as exc:
        raise _watch_error(exc) from exc
    return _watch_out(row)


@router.delete("/{store_id}/watches/{watch_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_watch(
    store_id: uuid.UUID,
    watch_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> None:
    """Remove a watch. Past runs survive it (history is append-only)."""
    try:
        watch_service.delete_watch(db, store_id=store_id, watch_id=watch_id)
    except WatchError as exc:
        raise _watch_error(exc) from exc


# --- "look for changes now" --------------------------------------------------------------------
@router.post("/{store_id}/watches/{watch_id}/check-now", response_model=RunOut)
def check_now(
    store_id: uuid.UUID,
    watch_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
    fetcher: SourceFetcher = Depends(get_fetcher),
) -> RunOut:
    """Check one source now, regardless of its placed day — a person asked.

    Runs inline (the merchant is waiting) through the same :func:`~pdpd.sources.watch.run_watches`
    a scheduled tick uses. An unchanged source still drafts nothing and notifies nobody.
    """
    try:
        row = watch_service.get_watch(db, store_id=store_id, watch_id=watch_id)
    except WatchError as exc:
        raise _watch_error(exc) from exc
    outcome = watch_service.run_watches(
        db,
        store_id=store_id,
        watches=(row,),
        now=dt.datetime.now(dt.UTC),
        gateway=seams.model,
        blobs=seams.blobs,
        fetcher=fetcher,
        trigger="on_demand",
    )
    return _run_out(outcome)


@router.post("/{store_id}/watches/check-now", response_model=BulkCheckOut)
def check_now_bulk(
    store_id: uuid.UUID,
    payload: BulkCheckIn | None = None,
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> BulkCheckOut:
    """Check many sources now — enqueued as one ``watch`` job; the workers do the fetching."""
    requested = payload.watch_ids if payload is not None else []
    if not requested:
        requested = [w.id for w in watch_service.list_watches(db, store_id=store_id) if w.enabled]
    job = watch_worker.enqueue_on_demand_check(db, store_id=store_id, watch_ids=list(requested))
    return BulkCheckOut(job_id=str(job.id), watch_ids=[str(w) for w in requested])


# --- the digest inbox ---------------------------------------------------------------------------
@router.get("/{store_id}/notifications", response_model=NotificationsOut)
def list_notifications(
    store_id: uuid.UUID,
    unread_only: bool = False,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> NotificationsOut:
    """The digest inbox, newest first. Payloads are codes and ids — the client authors the copy."""
    rows = notification_service.list_notifications(
        db, store_id=store_id, user_id=ctx.user.id, unread_only=unread_only
    )
    return NotificationsOut(
        unread=notification_service.unread_count(db, store_id=store_id, user_id=ctx.user.id),
        notifications=[
            NotificationOut(
                id=str(r.id),
                kind=r.kind,
                payload=r.payload,
                read_at=r.read_at.isoformat() if r.read_at else None,
                created_at=r.created_at.isoformat(),
            )
            for r in rows
        ],
    )


@router.post("/{store_id}/notifications/{notification_id}/read", response_model=NotificationOut)
def mark_notification_read(
    store_id: uuid.UUID,
    notification_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> NotificationOut:
    """Mark one notification read (idempotent)."""
    try:
        row = notification_service.mark_read(db, store_id=store_id, notification_id=notification_id)
    except notification_service.NotificationNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail={"reason": "notification_not_found"}
        ) from exc
    return NotificationOut(
        id=str(row.id),
        kind=row.kind,
        payload=row.payload,
        read_at=row.read_at.isoformat() if row.read_at else None,
        created_at=row.created_at.isoformat(),
    )


# --- flesh out / supersede (the editing session) -----------------------------------------------
@router.post("/{store_id}/editor/pdps/{pdp_id}/flesh-out", response_model=FleshOutOut)
def flesh_out(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    payload: FleshOutIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
) -> FleshOutOut:
    """*"Flesh out my description with the manufacturer's details"* — one ordinary turn, to a WIP.

    The bound source is context, not a bypass: M2's mask/verify/emission bound all run, the result
    is a **WIP**, and nothing is published. Saving it as a draft is the existing draft endpoint;
    publishing it is the existing publish flow, with its consent and its judge.
    """
    try:
        applied = fleshout_service.flesh_out(
            db,
            store_id=store_id,
            pdp_id=pdp_id,
            user_id=ctx.user.id,
            source_id=payload.source_id,
            gateway=seams.model,
            blobs=seams.blobs,
        )
    except PreviewBlockedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except editing_service.NoLoadableVersionError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    turn = applied.applied
    return FleshOutOut(
        status=turn.result.status,
        body=turn.body,
        turn_count=turn.turn_count,
        undo_available=turn.undo_available,
        facts_used=applied.facts_used,
        reason=turn.result.reason,
    )


@router.post("/{store_id}/editor/pdps/{pdp_id}/supersede", response_model=SupersedeOut)
def supersede(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    payload: SupersedeIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> SupersedeOut:
    """Swap a superseded part number in the WIP, in place, and record the previous number.

    Surgical by construction: only the number and the previous-numbers line change. The edit lands
    on the WIP and joins the undo stack like any turn, so it is reversible before it is ever a
    version — and after, M4's revert applies.
    """
    wip = editing_service.current_wip(db, store_id=store_id, pdp_id=pdp_id, user_id=ctx.user.id)
    if wip is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"reason": "no_editing_session"},
        )
    body = str(wip.current_fields.get("description", ""))
    kwargs = {} if payload.label is None else {"label": payload.label}
    try:
        result = supersede_part_number(
            body, old=payload.old_part_number, new=payload.new_part_number, **kwargs
        )
    except FenceMaskError as exc:  # pragma: no cover - the service already returns a code
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"reason": "mask_failed"},
        ) from exc

    if result.changed:
        editing_service.overwrite_wip(
            db,
            wip=wip,
            new_body=result.body,
            prompt=f"supersede {payload.old_part_number} → {payload.new_part_number}",
        )
    return SupersedeOut(
        changed=result.changed,
        body=result.body,
        replacements=result.replacements,
        previous_part_numbers=list(result.previous_numbers),
        reason=result.reason.value if result.reason else None,
    )


__all__ = ["router"]
