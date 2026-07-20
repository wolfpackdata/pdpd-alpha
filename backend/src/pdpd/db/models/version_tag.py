"""Tag semantics on the version store — a named pointer, never a mutation (ADR 0002, spec 01 §10).

Git's tags are labels *on* a commit; the commit is immutable and the label is not. pdpd's version
store keeps that split literally: ``pdp_version`` is append-only and can never be rewritten, so a
tag — which a user renames, re-points, and deletes — lives in its own table and merely *points*
at a version. Re-tagging moves the pointer; the version it pointed at is untouched and still in
history.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk


class VersionTag(Base):
    """One user-visible label pointing at one immutable version.

    Names are unique **per PDP** — ``v1`` on one page is unrelated to ``v1`` on another. The
    ``version_id`` FK cascades on delete so a discarded draft takes its tags with it; ``baseline``
    and ``published`` rows are undeletable, so their tags are as durable as they are.
    """

    __tablename__ = "version_tag"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    pdp_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("pdp.id"), nullable=False)
    version_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("pdp_version.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(sa.Text, nullable=False)

    created_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"))
    created_at: Mapped[dt.datetime] = created_at()
    updated_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )

    __table_args__ = (sa.UniqueConstraint("pdp_id", "name", name="uq_version_tag_pdp_name"),)
