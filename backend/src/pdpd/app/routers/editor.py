"""Editor endpoints — load a PDP, run NL turns (SSE), undo, save-as-draft (spec 01 §4, spec 06).

The core editing loop as an API, store-scoped (``require_membership``) and **sandboxed at every
point** — no route here can reach a store (no adapter is imported anywhere on the editor path;
the sandbox-guarantee test asserts it). Mutating routes are CSRF-protected.

Every route also proves **PDP ownership** with ``_require_pdp`` before touching the ``pdp_id`` in
its path: membership proves the caller belongs to ``store_id``, but a PDP owned by another store
is **404** here — store is the tenant boundary (issue #102). The service's version read is
store-scoped as well, so the guard is not the only thing between a foreign UUID and a tenant's
body.

* ``GET  /stores/{store_id}/editor/pdps/{pdp_id}/load`` — load the pristine/live version, the
  session's one stylesheet (``PreviewBlocked`` → 409 without one), both context layers, and the
  greyed-media placeholder state; creates or resumes the WIP.
* ``POST /stores/{store_id}/editor/pdps/{pdp_id}/turn`` — one NL turn over the model-gateway
  **stub**, streamed as **Server-Sent Events** (accepted assumption, spec 02 §3). A turn that
  fails safely (model error, lost mask token, emission violation) streams an ``error`` event and
  leaves the WIP unchanged.
* ``POST /stores/{store_id}/editor/pdps/{pdp_id}/undo`` — undo the last turn (empty stack says so).
* ``POST /stores/{store_id}/editor/pdps/{pdp_id}/draft`` — save-as-draft fork into a
  ``pdp_version`` (``kind=draft``).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    get_db,
    require_csrf,
    require_fair_use,
    require_membership,
)
from pdpd.catalog.css import PreviewBlockedError
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.identity import StoreUser
from pdpd.guardrails.config import NL_TURN
from pdpd.seams import Seams
from pdpd.stores import editing as editing_service

router = APIRouter(prefix="/stores", tags=["editor"])


def _require_pdp(db: DbSession, store_id: uuid.UUID, pdp_id: uuid.UUID) -> Pdp:
    """Prove the ``pdp_id`` in the path is owned by ``store_id`` — else 404 (issue #102).

    ``require_membership`` proves the caller belongs to ``store_id``; nothing else proves the
    ``pdp_id`` does. Store is the tenant boundary, so a PDP that belongs to another store is
    **not found** here — indistinguishable from a nonexistent one, exactly as
    ``GET /stores/{A}/pdps/{B_pdp}/versions`` already answers. Every editor route calls this
    before touching the PDP so no foreign UUID reaches another tenant's body or a WIP row.
    """
    pdp = db.get(Pdp, pdp_id)
    if pdp is None or pdp.store_id != store_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="PDP not found")
    return pdp


# How the streamed body is chunked into SSE ``delta`` events (deterministic; the stub is not a
# real streaming model — spec 02 §3's accepted assumption is only about the transport shape).
_SSE_CHUNK = 160


# --- seam access -----------------------------------------------------------------------------
def get_seams(request: Request) -> Seams:
    return request.app.state.seams


# --- schemas ---------------------------------------------------------------------------------
class CssOut(BaseModel):
    template_id: str
    source: str
    variant_signature: str
    content: str
    defined_classes: list[str]


class LoadOut(BaseModel):
    pdp_id: str
    wip_id: str
    loaded_version_id: str
    version_kind: str
    body: str
    fields: dict
    css: CssOut
    admin_context: str | None
    user_context: str | None
    user_context_reminder: bool
    turn_count: int
    undo_available: bool
    expires_at: str
    greyed_media: list


class TurnRequest(BaseModel):
    prompt: str


class UndoOut(BaseModel):
    undone: bool
    body: str
    turn_count: int
    undo_available: bool
    message: str | None


class DraftRequest(BaseModel):
    # When the 10-draft cap is hit, the caller re-submits naming a draft to discard first
    # (the oldest is the one-click default). Absent on a normal save.
    discard_version_id: str | None = None


class DraftOut(BaseModel):
    version_id: str
    kind: str
    content_hash: str
    turn_count: int


class DraftSummaryOut(BaseModel):
    version_id: str
    content_hash: str
    created_at: str


class DraftsOut(BaseModel):
    cap: int
    count: int
    drafts: list[DraftSummaryOut]


# --- helpers ---------------------------------------------------------------------------------
def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _chunks(text: str) -> Iterator[str]:
    if not text:
        return
    for i in range(0, len(text), _SSE_CHUNK):
        yield text[i : i + _SSE_CHUNK]


# --- endpoints -------------------------------------------------------------------------------
@router.get("/{store_id}/editor/pdps/{pdp_id}/load", response_model=LoadOut)
def load_pdp(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
) -> LoadOut:
    """Load a PDP into an editing session (spec 01 §4). 409 if the store has no stylesheet."""
    _require_pdp(db, store_id, pdp_id)
    try:
        session = editing_service.load_pdp(
            db, store_id=store_id, pdp_id=pdp_id, user_id=ctx.user.id, blobs=seams.blobs
        )
    except PreviewBlockedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except editing_service.NoLoadableVersionError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return LoadOut(
        pdp_id=str(session.pdp_id),
        wip_id=str(session.wip_id),
        loaded_version_id=str(session.loaded_version_id),
        version_kind=session.version_kind,
        body=session.body,
        fields=session.fields,
        css=CssOut(
            template_id=str(session.css.template_id),
            source=session.css.source,
            variant_signature=session.css.variant_signature,
            content=session.css.content,
            defined_classes=list(session.css.defined_classes),
        ),
        admin_context=session.admin_context,
        user_context=session.user_context,
        user_context_reminder=session.user_context_reminder,
        turn_count=session.turn_count,
        undo_available=session.undo_available,
        expires_at=session.expires_at.isoformat(),
        greyed_media=list(session.greyed_media),
    )


@router.post(
    "/{store_id}/editor/pdps/{pdp_id}/turn",
    # The parallel-NL-turns guardrail (spec 06 §5), per user: an abusive seat firing rewrites far
    # faster than a person can read them is paused, alone, before it costs the instance. Not a
    # quota — free editing is unlimited (§19) — and sized so no honest editing session reaches it.
    dependencies=[Depends(require_fair_use(NL_TURN))],
)
def run_turn(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    payload: TurnRequest,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
) -> StreamingResponse:
    """Run one NL turn, streamed as SSE. The turn runs the sandboxed pipeline over the stub gateway.

    The turn is applied to the DB before streaming (so persistence is atomic under ``get_db``);
    the stream then reports the outcome. On a safe failure the WIP is unchanged and an ``error``
    event is streamed with the reason.
    """
    _require_pdp(db, store_id, pdp_id)
    try:
        applied = editing_service.apply_turn(
            db,
            store_id=store_id,
            pdp_id=pdp_id,
            user_id=ctx.user.id,
            prompt=payload.prompt,
            gateway=seams.model,
            blobs=seams.blobs,
        )
    except PreviewBlockedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except editing_service.NoLoadableVersionError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    result = applied.result

    def stream() -> Iterator[str]:
        yield _sse("accepted", {"prompt": payload.prompt})
        if result.applied:
            for chunk in _chunks(applied.body):
                yield _sse("delta", {"text": chunk})
            yield _sse(
                "complete",
                {
                    "status": result.status,
                    "body": applied.body,
                    "turn_count": applied.turn_count,
                    "undo_available": applied.undo_available,
                    "model": result.model_result.model if result.model_result else None,
                },
            )
        else:
            # A safe failure — the WIP is unchanged; report it plainly (spec 01 §4).
            yield _sse(
                "error",
                {
                    "status": result.status,
                    "reason": result.reason,
                    "turn_count": applied.turn_count,
                    "undo_available": applied.undo_available,
                },
            )

    return StreamingResponse(stream(), media_type="text/event-stream")


@router.post("/{store_id}/editor/pdps/{pdp_id}/undo", response_model=UndoOut)
def undo_turn(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> UndoOut:
    """Undo the last turn; an empty undo stack says so rather than erroring (spec 01 §4)."""
    _require_pdp(db, store_id, pdp_id)
    try:
        outcome = editing_service.undo(db, store_id=store_id, pdp_id=pdp_id, user_id=ctx.user.id)
    except editing_service.NoLoadableVersionError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return UndoOut(
        undone=outcome.undone,
        body=outcome.body,
        turn_count=outcome.turn_count,
        undo_available=outcome.undo_available,
        message=outcome.message,
    )


@router.get("/{store_id}/editor/pdps/{pdp_id}/drafts", response_model=DraftsOut)
def list_drafts(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> DraftsOut:
    """This PDP's draft PDPs, oldest first — the draft economics view (spec 01 §4.3)."""
    _require_pdp(db, store_id, pdp_id)
    drafts = editing_service.list_drafts(db, store_id=store_id, pdp_id=pdp_id)
    return DraftsOut(
        cap=editing_service.DRAFT_CAP,
        count=len(drafts),
        drafts=[
            DraftSummaryOut(
                version_id=str(d.version_id),
                content_hash=d.content_hash,
                created_at=d.created_at.isoformat(),
            )
            for d in drafts
        ],
    )


@router.post("/{store_id}/editor/pdps/{pdp_id}/draft", response_model=DraftOut)
def save_draft(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    payload: DraftRequest | None = None,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
) -> DraftOut:
    """Save the current WIP as a draft PDP — a ``pdp_version`` fork, ``kind=draft`` (spec 01 §4).

    At the 10-draft cap the save is refused **409** with the discard prompt (the drafts and the
    oldest as the one-click default); re-submit with ``discard_version_id`` to discard one first.
    """
    _require_pdp(db, store_id, pdp_id)
    discard_id = None
    if payload is not None and payload.discard_version_id is not None:
        discard_id = uuid.UUID(payload.discard_version_id)
    try:
        saved = editing_service.save_as_draft(
            db,
            store_id=store_id,
            pdp_id=pdp_id,
            user_id=ctx.user.id,
            blobs=seams.blobs,
            discard_version_id=discard_id,
        )
    except editing_service.NoLoadableVersionError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except editing_service.DraftNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except editing_service.DraftCapReached as exc:
        # The discard prompt shape: the current drafts + the oldest as the one-click default.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "reason": "draft_cap_reached",
                "message": str(exc),
                "cap": exc.cap,
                "default_discard_version_id": (
                    str(exc.default_discard_version_id)
                    if exc.default_discard_version_id is not None
                    else None
                ),
                "drafts": [
                    {
                        "version_id": str(d.version_id),
                        "content_hash": d.content_hash,
                        "created_at": d.created_at.isoformat(),
                    }
                    for d in exc.drafts
                ],
            },
        ) from exc

    return DraftOut(
        version_id=str(saved.version.id),
        kind=saved.version.kind,
        content_hash=saved.version.content_hash,
        turn_count=saved.turn_count,
    )


@router.delete(
    "/{store_id}/editor/pdps/{pdp_id}/drafts/{version_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def discard_draft(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    version_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> None:
    """Discard a draft PDP — its draft media cascades away with it (spec 01 §5). 204 on success."""
    _require_pdp(db, store_id, pdp_id)
    try:
        editing_service.discard_draft(db, store_id=store_id, pdp_id=pdp_id, version_id=version_id)
    except editing_service.DraftNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
