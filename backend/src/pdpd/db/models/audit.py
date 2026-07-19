"""The append-only audit log (spec 03 §9, spec 08 §4).

Who changed which page, when, and via which prompt. Append-only at the **database** layer:
UPDATE and DELETE are both refused by trigger (see the M0 migration), so the record of what
pdpd did to a store cannot be quietly rewritten.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk


class AuditLog(Base):
    """One immutable audit entry (spec 03 §9), store-scoped."""

    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"))
    action: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    # The subject the action touched (pdp / version / run / setting) and its id.
    subject_type: Mapped[str | None] = mapped_column(sa.String(64))
    subject_id: Mapped[str | None] = mapped_column(sa.String(255))
    # The prompt text where applicable (spec 08 §4) — prompts are records, minimized at
    # capture time (orders/customers never reach here).
    prompt_text: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (sa.Index("ix_audit_log_store_created", "store_id", "created_at"),)
