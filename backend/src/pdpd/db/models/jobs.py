"""The Postgres job queue (spec 03 §9, spec 02 §2).

Everything long-running is a ``job`` row; workers pull with ``FOR UPDATE SKIP LOCKED``. The
table is the queue shape only — the worker loop is a later unit. The ``(state, kind)`` index
supports the polling query.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk

JOB_KIND = sa.Enum("ingest", "bulk", "watch", "metrics", "digest", "lifetime", name="job_kind")
JOB_STATE = sa.Enum("pending", "running", "paused", "succeeded", "failed", name="job_state")


class Job(Base):
    """A queued unit of long-running work (spec 03 §9), store-scoped."""

    __tablename__ = "job"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(JOB_KIND, nullable=False)
    state: Mapped[str] = mapped_column(
        JOB_STATE, nullable=False, server_default=sa.text("'pending'")
    )
    # Progress detail and the enqueue payload, both flexible JSONB.
    progress: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    payload: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    # Per-item cursor so a resumed run continues without double-processing (spec 02 §4).
    item_cursor: Mapped[str | None] = mapped_column(sa.String(255))
    attempts: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default=sa.text("0"))
    created_at: Mapped[dt.datetime] = created_at()
    updated_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )

    __table_args__ = (sa.Index("ix_job_state_kind", "state", "kind"),)
