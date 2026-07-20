"""The store-connect wizard state (spec 01 §1, spec 06 §2).

Connecting a store is a **blocking wizard** whose steps can stall — OAuth denied, the platform
API down, the identity check refused — and must **resume** where they left off (spec 01 §1
failure modes). The durable record of a *successful* connection is the ``store`` +
``store_connection`` rows; but before success there is no store yet, so the in-flight wizard
state lives here, keyed to the app-authenticated ``user`` who is driving it.

One active wizard per user (the unique ``user_id``): starting a fresh connect — including
"add store" from the switcher — upserts this row. A refused identity check records its reason
here and **never** writes a ``store_connection`` (the token is never stored, spec 08 §1).
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk
from pdpd.db.models.identity import PLATFORM

#: The wizard's resumable step/outcome. ``pending`` = platform chosen, awaiting the OAuth
#: return; the two failure states carry a ``reason`` and keep the wizard open; ``connected``
#: is terminal and carries the resulting ``store_id``.
CONNECT_STATUS = sa.Enum(
    "pending",
    "oauth_denied",
    "identity_failed",
    "connected",
    name="connect_status",
)


class ConnectSession(Base):
    """One user's in-flight store-connect wizard (spec 01 §1)."""

    __tablename__ = "connect_session"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("user.id"), nullable=False, unique=True
    )
    platform: Mapped[str] = mapped_column(PLATFORM, nullable=False)
    status: Mapped[str] = mapped_column(
        CONNECT_STATUS, nullable=False, server_default=sa.text("'pending'")
    )
    # The store domain / storefront base the wizard is connecting (the OAuth entry point).
    shop_domain: Mapped[str | None] = mapped_column(sa.String(2048))
    # A resumable, human-readable reason for a stalled/refused wizard (spec 01 §1 failure modes).
    reason: Mapped[str | None] = mapped_column(sa.Text)
    # Set only on success — the tenant the connection produced (spec 01 §1 step 2).
    store_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("store.id"))
    created_at: Mapped[dt.datetime] = created_at()
    updated_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
