"""Server-side session model (spec 06 §1, spec 08 §1, ADR 0009).

Sessions live in Postgres — the cookie carries only an opaque random token; the row stores
its **SHA-256 hash** (never the token itself), so a database leak does not hand out live
sessions. Lifetime is **30 days rolling**: ``expires_at`` slides forward on each authenticated
use (the session service does the sliding). A per-session ``csrf_token`` backs the CSRF check
on mutating routes.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk

# The session surface: desktop is full; mobile is the PWA-lite scope (ADR 0005, spec 06 §2).
# Enforced server-side as a named group on the session — never by UI absence.
SESSION_SCOPE = sa.Enum("desktop", "mobile", name="session_scope")


class Session(Base):
    """A server-side login session (spec 06 §1).

    The cookie value hashes to ``token_hash``. ``expires_at`` is the rolling 30-day window;
    ``revoked_at`` marks a logout. A row is *valid* iff it is unrevoked and unexpired.
    """

    __tablename__ = "session"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("user.id"), nullable=False, index=True)
    # SHA-256 hex of the opaque cookie token — the token itself is never stored.
    token_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False, unique=True)
    csrf_token: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    scope: Mapped[str] = mapped_column(
        SESSION_SCOPE, nullable=False, server_default=sa.text("'desktop'")
    )
    last_used_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    # The rolling lifetime horizon — slid forward on each authenticated use.
    expires_at: Mapped[dt.datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = created_at()
