"""Context-memory endpoints — the two layers and their permission split (spec 01 §17, issue #32).

The store context-memory surface, store-scoped. Two layers with a deliberate permission split
(summary 04 §5):

* **Admin store-level** (``/context/store``) — read by any member (the app shows it), **write
  admin-only + CSRF** (AI settings are admin-only). One row per store.
* **Store-user-level** (``/context/user``) — read and write by any member, **their own only**:
  the endpoints carry no target-user parameter, so the authenticated caller's id is the only
  one reachable (self-only by construction). A non-blank layer exposes the ``reminder`` flag
  (spec 01 §17).

Both writes enforce the **2,000-character cap** at the API (a 2,001-char body is 422); the
column ``CHECK`` is the second enforcement point.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    get_db,
    require_admin,
    require_csrf,
    require_membership,
)
from pdpd.db.models.identity import StoreUser
from pdpd.stores import context as context_service

router = APIRouter(prefix="/stores", tags=["context-memory"])


# --- schemas ---------------------------------------------------------------------------------
class ContextWrite(BaseModel):
    text: str


class StoreContextOut(BaseModel):
    store_id: str
    text: str
    updated_by: str | None
    updated_at: str | None
    char_cap: int


class UserContextOut(BaseModel):
    store_id: str
    text: str
    updated_at: str | None
    char_cap: int
    # A non-blank user context drives the dismissible session-start reminder (spec 01 §17).
    reminder: bool


# --- serializers -----------------------------------------------------------------------------
def _store_out(store_id: uuid.UUID, row) -> StoreContextOut:
    return StoreContextOut(
        store_id=str(store_id),
        text=row.text if row is not None else "",
        updated_by=str(row.updated_by) if row is not None and row.updated_by is not None else None,
        updated_at=row.updated_at.isoformat() if row is not None else None,
        char_cap=context_service.CONTEXT_CHAR_CAP,
    )


def _user_out(store_id: uuid.UUID, row) -> UserContextOut:
    text = row.text if row is not None else ""
    return UserContextOut(
        store_id=str(store_id),
        text=text,
        updated_at=row.updated_at.isoformat() if row is not None else None,
        char_cap=context_service.CONTEXT_CHAR_CAP,
        reminder=bool(text.strip()),
    )


def _guard_cap(text: str) -> None:
    try:
        context_service.validate_context_text(text)
    except context_service.ContextTooLong as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


# --- admin store-level context ---------------------------------------------------------------
@router.get("/{store_id}/context/store", response_model=StoreContextOut)
def get_store_context(
    store_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> StoreContextOut:
    """The admin store-level context (readable by any member)."""
    return _store_out(store_id, context_service.get_store_context(db, store_id))


@router.put("/{store_id}/context/store", response_model=StoreContextOut)
def put_store_context(
    store_id: uuid.UUID,
    payload: ContextWrite,
    ctx: AuthContext = Depends(current_session),
    _admin: StoreUser = Depends(require_admin),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> StoreContextOut:
    """Set the admin store-level context. Admin-only, CSRF-protected, capped at 2,000 chars."""
    _guard_cap(payload.text)
    row = context_service.set_store_context(db, store_id, payload.text, updated_by=ctx.user.id)
    return _store_out(store_id, row)


# --- store-user-level context ----------------------------------------------------------------
@router.get("/{store_id}/context/user", response_model=UserContextOut)
def get_user_context(
    store_id: uuid.UUID,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> UserContextOut:
    """The caller's own store-user-level context, with the session-reminder flag."""
    return _user_out(store_id, context_service.get_user_context(db, store_id, ctx.user.id))


@router.put("/{store_id}/context/user", response_model=UserContextOut)
def put_user_context(
    store_id: uuid.UUID,
    payload: ContextWrite,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> UserContextOut:
    """Set the caller's own store-user-level context — self-only, CSRF-protected, 2,000-char cap."""
    _guard_cap(payload.text)
    row = context_service.set_user_context(db, store_id, ctx.user.id, payload.text)
    return _user_out(store_id, row)
