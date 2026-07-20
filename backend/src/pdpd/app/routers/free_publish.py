"""Free clipboard path endpoints (spec 01 §8b; design 04 §B5).

Two calls, matching the two moments the merchant actually has:

* ``POST /stores/{store_id}/free-publish/pdps/{pdp_id}/clipboard`` — the safety check as a
  **warning**, plus the platform-correct clipboard package and the greyed-preview copy. Never
  blocks: on free, pdpd is not the one publishing.
* ``POST /stores/{store_id}/free-publish/pdps/{pdp_id}/check`` — *"I pasted and launched, now
  check"*. Reads the live public page through the adapter and either commits the
  ``verified_paste`` version or says honestly what it couldn't find.

Store-scoped, CSRF-protected, desktop-only — the free path is a publish surface, and publish is
not a mobile surface (spec 01 §18). An unverified check is a **200** carrying its status, not an
error: "we couldn't find it" is an answer, not a failure of the request.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.registry import UnsupportedPlatformError, build_adapter
from pdpd.app.schemas import ReportOut, report_out
from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    desktop_only,
    get_db,
    require_csrf,
    require_membership,
)
from pdpd.db.models.identity import Store, StoreUser
from pdpd.seams import Seams
from pdpd.stores import free_publish as free_service

router = APIRouter(prefix="/stores", tags=["free-publish"])


def get_seams(request: Request) -> Seams:
    return request.app.state.seams


def _store(db: DbSession, store_id: uuid.UUID) -> Store:
    store = db.get(Store, store_id)
    if store is None:  # pragma: no cover - require_membership already proved the store exists
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="store not found")
    return store


# --- schemas ----------------------------------------------------------------------------------
class ClipboardOut(BaseModel):
    format: str
    mime: str
    content: str
    field_label: str
    html_view_hint: str
    instructions: list[str]
    carries: list[str]
    losses: list[str]
    lossless: bool


class PrepareOut(BaseModel):
    """Findings first, then the copy — the order the merchant meets them (design 04 §B5)."""

    report: ReportOut
    #: Always false on the free path: the safety check warns, it never gates.
    blocks: bool
    clipboard: ClipboardOut
    headline: str
    keep_working_label: str
    check_label: str


class CheckOut(BaseModel):
    status: str
    message: str
    #: This check verified a paste and recorded a new version. Strict on purpose — a repeat check
    #: on an already-recorded page is ``settled`` but not ``verified``: nothing new was recorded.
    verified: bool
    #: The change is on the page and in history; there is nothing left for the merchant to retry.
    settled: bool
    ratio: float
    version_id: str | None = None
    diff_ref: str | None = None


# --- endpoints --------------------------------------------------------------------------------
@router.post("/{store_id}/free-publish/pdps/{pdp_id}/clipboard", response_model=PrepareOut)
def clipboard(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
) -> PrepareOut:
    """Run the safety check as a warning and hand over the platform-correct clipboard package.

    The adapter is passed for **baseline capture only** (issue #55): this is the last moment the
    pristine original still exists on the free path, because the write that follows is the
    merchant's own paste. It is a read-scope call — nothing here writes to the storefront.
    """
    store = _store(db, store_id)
    try:
        adapter = build_adapter(store.platform)
    except UnsupportedPlatformError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    try:
        prep = free_service.prepare_clipboard(
            db,
            store_id=store_id,
            pdp_id=pdp_id,
            user_id=ctx.user.id,
            blobs=seams.blobs,
            gateway=seams.model,
            adapter=adapter,
        )
    except free_service.PdpNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except free_service.NothingToCopyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    pkg = prep.package
    return PrepareOut(
        report=report_out(prep.report),
        blocks=prep.blocks,
        clipboard=ClipboardOut(
            format=pkg.format,
            mime=pkg.mime,
            content=pkg.content,
            field_label=pkg.field_label,
            html_view_hint=pkg.html_view_hint,
            instructions=list(pkg.instructions),
            carries=list(pkg.carries),
            losses=list(pkg.losses),
            lossless=pkg.lossless,
        ),
        headline=prep.headline,
        keep_working_label=prep.keep_working_label,
        check_label=prep.check_label,
    )


@router.post("/{store_id}/free-publish/pdps/{pdp_id}/check", response_model=CheckOut)
def check(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
) -> CheckOut:
    """*"I pasted and launched, now check"* — read the live page and decide, honestly.

    Every outcome is a **200**: a paste that didn't land is information the merchant asked for,
    not a server error. Only :data:`~pdpd.stores.free_publish.VERIFIED` records a version — a
    repeat check answers :data:`~pdpd.stores.free_publish.ALREADY_PUBLISHED` and records nothing,
    so calling this twice can never put two published rows in history.
    """
    store = _store(db, store_id)
    try:
        adapter = build_adapter(store.platform)
    except UnsupportedPlatformError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    try:
        result = free_service.verify_paste(
            db,
            store_id=store_id,
            pdp_id=pdp_id,
            user_id=ctx.user.id,
            adapter=adapter,
            blobs=seams.blobs,
            gateway=seams.model,
        )
    except free_service.PdpNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except free_service.NothingToCopyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return CheckOut(
        status=result.status,
        message=result.message,
        verified=result.verified,
        settled=result.settled,
        ratio=result.ratio,
        version_id=str(result.version.id) if result.version is not None else None,
        diff_ref=result.diff_ref,
    )
