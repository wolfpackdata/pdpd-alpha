"""The WIP PDP editing-session model (spec 03 §3, migration ``0007_wip_state``).

``wip_state`` is the **WIP PDP** — ephemeral by design (a 3-day abandoned lifetime), overwritten
each NL turn with a server-side undo stack, and it **never enters version history**. Keeping a
direction is an explicit save-as-draft fork into a ``pdp_version`` (``kind=draft``); the WIP
itself is never a version row.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk


class WipState(Base):
    """One editing session's WIP PDP (spec 03 §3).

    One row per ``(store_id, pdp_id, user_id)`` — a session is a user editing one PDP — so a
    re-load of the same PDP resumes the same WIP rather than forking a second.
    """

    __tablename__ = "wip_state"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    pdp_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("pdp.id"), nullable=False, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("user.id"), nullable=False)

    # The current WIP body — the mapped-field payloads (the description is the load-bearing one
    # the editing agent rewrites). Overwritten each turn.
    current_fields: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    # The server-side undo stack — last N turns, newest last (the service caps depth). Each entry
    # is a prior body snapshot + the prompt that produced the turn.
    undo_stack: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
    )

    # The pristine/live version the session loaded from, and the session's one loaded stylesheet.
    loaded_version_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("pdp_version.id"))
    loaded_css_template_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("css_template.id")
    )

    turn_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default=sa.text("0"))
    updated_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    # The 3-day abandoned horizon (spec 01 §4.3), slid forward on each turn.
    expires_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now() + interval '3 days'"),
    )
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.UniqueConstraint("store_id", "pdp_id", "user_id", name="uq_wip_state_session"),
        sa.Index("ix_wip_state_expires_at", "expires_at"),
    )
