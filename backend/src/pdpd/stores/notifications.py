"""Reading and clearing in-app notifications (spec 01 §13, spec 06, issue #98).

A thin service over :class:`~pdpd.db.models.notifications.Notification`. The only producer today is
the watch run's digest (:mod:`pdpd.sources.watch`), which writes **one** row per run; this module is
the read side — list, count unread, mark read.

Store-scoped throughout (the store is the tenant boundary), with the user scope layered on top: a
row with ``user_id IS NULL`` is for every seat, a row with a ``user_id`` only for that person.
Nothing here composes merchant copy — a caller gets the payload's codes and ids (D-023).
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import or_, select
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.notifications import Notification

__all__ = ["NotificationNotFound", "list_notifications", "unread_count", "mark_read"]


class NotificationNotFound(Exception):
    """The notification does not exist in this store (or is scoped to another user)."""


def _visible(store_id: uuid.UUID, user_id: uuid.UUID | None):
    scope = Notification.user_id.is_(None)
    if user_id is not None:
        scope = or_(scope, Notification.user_id == user_id)
    return (Notification.store_id == store_id, scope)


def list_notifications(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    user_id: uuid.UUID | None = None,
    unread_only: bool = False,
    limit: int = 50,
) -> tuple[Notification, ...]:
    """This store's notifications visible to ``user_id``, newest first."""
    stmt = select(Notification).where(*_visible(store_id, user_id))
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    stmt = stmt.order_by(Notification.created_at.desc(), Notification.id).limit(max(1, limit))
    return tuple(db.scalars(stmt).all())


def unread_count(db: DbSession, *, store_id: uuid.UUID, user_id: uuid.UUID | None = None) -> int:
    """How many visible notifications are unread."""
    rows = db.scalars(
        select(Notification.id).where(*_visible(store_id, user_id), Notification.read_at.is_(None))
    ).all()
    return len(rows)


def mark_read(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    notification_id: uuid.UUID,
    now: dt.datetime | None = None,
) -> Notification:
    """Stamp a notification read (idempotent — the first stamp stands)."""
    row = db.scalar(
        select(Notification).where(
            Notification.id == notification_id, Notification.store_id == store_id
        )
    )
    if row is None:
        raise NotificationNotFound(str(notification_id))
    if row.read_at is None:
        row.read_at = now or dt.datetime.now(dt.UTC)
        db.flush()
    return row
