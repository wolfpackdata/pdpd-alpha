"""In-app notifications — the digest envelope (spec 03 §9, spec 01 §13, issue #98).

One row per delivered notification. The only producer in this build is the **watch-run digest**:
external-source detections arrive as *one digest per watch-run, never one per page* (spec 01 §13),
so a run that touched forty pages still writes exactly one row here.

``payload`` is **machine-readable** (D-023): entry codes, ids, and counts — never a server-authored
sentence for a merchant to read verbatim. The client authors the copy those codes map to. There is
no ``text``/``title``/``body`` column on purpose; adding one would be the boundary rule's failure
mode, not an oversight.

``user_id`` is the scope: ``NULL`` means store-scoped (every seat sees it), a value means that one
user. ``email_sent`` records whether the optional email went out (in-app always, email optional per
user setting, spec 01 §13) — this build never sends one, so it is always false and the column is
the seam, not a claim.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk

#: The notification kinds this build produces. ``watch_digest`` is the watch run's one digest.
NOTIFICATION_KIND = sa.Enum("watch_digest", name="notification_kind")


class Notification(Base):
    """One in-app notification, store-scoped, with a machine-readable payload."""

    __tablename__ = "notification"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    #: ``NULL`` → store-scoped (every seat); set → that one user's notification.
    user_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"))
    kind: Mapped[str] = mapped_column(NOTIFICATION_KIND, nullable=False)
    #: Codes, ids, and counts — never merchant prose (D-023).
    payload: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    read_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))
    #: The optional-email seam (spec 01 §13). No email is sent in this build.
    email_sent: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.false())
    created_at: Mapped[dt.datetime] = created_at()


__all__ = ["NOTIFICATION_KIND", "Notification"]
