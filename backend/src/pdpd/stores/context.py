"""Store context-memory CRUD — the two layers and their cap (spec 01 §17, spec 03 §8, summary 04).

The backend of context memory. Two layers, one contract each:

* **Admin store-level** (:func:`get_store_context` / :func:`set_store_context`) — one row per
  store; admin-only edit is the *router's* gate (AI settings are admin-only, summary 04 §5),
  and this service is the storage. Injected into every AI surface (the prompt-assembly helper
  reads it).
* **Store-user-level** (:func:`get_user_context` / :func:`set_user_context`) — one row per
  ``(store, user)``; **self-only by construction** — every function takes the caller's own
  ``user_id``, so there is no path to write another user's layer. A non-blank row drives the
  session reminder (:func:`user_context_reminder`).

Both setters enforce the **2,000-character cap** (:data:`CONTEXT_CHAR_CAP`) — the API-side half
of the two-place enforcement (the column ``CHECK`` is the other). Over-cap raises
:class:`ContextTooLong`; the router turns it into a 422. Neither setter commits (the request's
``get_db`` dependency owns the transaction), and both upsert on their unique key so a re-save
never duplicates.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.contexts import CONTEXT_CHAR_CAP, StoreContext, StoreUserContext

__all__ = [
    "CONTEXT_CHAR_CAP",
    "ContextTooLong",
    "validate_context_text",
    "get_store_context",
    "set_store_context",
    "get_user_context",
    "set_user_context",
    "user_context_reminder",
]


class ContextTooLong(ValueError):
    """A context write exceeded the 2,000-character cap (summary 04 §4)."""

    def __init__(self, length: int) -> None:
        super().__init__(
            f"context memory is capped at {CONTEXT_CHAR_CAP} characters (got {length})"
        )
        self.length = length


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def validate_context_text(text: str) -> str:
    """Return ``text`` unchanged if within the cap, else raise :class:`ContextTooLong`.

    The cap counts **characters**, not bytes (``len``), matching the column's
    ``char_length`` check — so the two enforcement points agree exactly. The text is stored
    verbatim (no trimming): the free-text field keeps whatever the merchant typed.
    """
    if len(text) > CONTEXT_CHAR_CAP:
        raise ContextTooLong(len(text))
    return text


# --- admin store-level context ---------------------------------------------------------------
def get_store_context(db: DbSession, store_id: uuid.UUID) -> StoreContext | None:
    """The admin store-level context row for a store, or ``None`` if never set."""
    return db.scalar(select(StoreContext).where(StoreContext.store_id == store_id))


def set_store_context(
    db: DbSession, store_id: uuid.UUID, text: str, *, updated_by: uuid.UUID | None
) -> StoreContext:
    """Upsert the admin store-level context (one row per store). Enforces the cap.

    Admin-only is the router's concern; this records ``updated_by`` as the admin who wrote it.
    """
    validate_context_text(text)
    row = get_store_context(db, store_id)
    if row is None:
        row = StoreContext(store_id=store_id, text=text, updated_by=updated_by, updated_at=_now())
        db.add(row)
    else:
        row.text = text
        row.updated_by = updated_by
        row.updated_at = _now()
    db.flush()
    return row


# --- store-user-level context ----------------------------------------------------------------
def get_user_context(
    db: DbSession, store_id: uuid.UUID, user_id: uuid.UUID
) -> StoreUserContext | None:
    """The caller's own store-user-level context row on a store, or ``None`` if never set."""
    return db.scalar(
        select(StoreUserContext).where(
            StoreUserContext.store_id == store_id, StoreUserContext.user_id == user_id
        )
    )


def set_user_context(
    db: DbSession, store_id: uuid.UUID, user_id: uuid.UUID, text: str
) -> StoreUserContext:
    """Upsert the caller's own store-user-level context (one row per store+user); enforces the cap.

    Self-only by construction: ``user_id`` is always the caller's own — the router passes the
    authenticated user, so there is no way to reach another user's layer.
    """
    validate_context_text(text)
    row = get_user_context(db, store_id, user_id)
    if row is None:
        row = StoreUserContext(store_id=store_id, user_id=user_id, text=text, updated_at=_now())
        db.add(row)
    else:
        row.text = text
        row.updated_at = _now()
    db.flush()
    return row


def user_context_reminder(db: DbSession, store_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    """Whether a **non-blank** store-user-level context exists — the session-reminder flag.

    A standing instruction the user set weeks ago must never silently shape today's output
    (summary 04 §2), so a non-blank row raises this flag; blank/whitespace-only or absent does
    not.
    """
    row = get_user_context(db, store_id, user_id)
    return row is not None and bool(row.text.strip())
