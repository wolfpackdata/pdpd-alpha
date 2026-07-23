"""Source → PDP field bindings (spec 01 §16.3, ADR 0003 decision 2, issue #97).

One row per **confirmed** binding: a fact from an external source (a source ``source_key`` — a
manufacturer part number, a fitment/inclusions field, a spec) related to a **writable** pdpd field
(description, bullets, SEO description, tags, media — **never the title**). The user confirms each
binding one or two at a time; a proposal is not a binding until confirmed, so a row here is always a
deliberate act — there is no bulk auto-bind.

The two invariants this table carries (guarded in :mod:`pdpd.sources.binding`, not just documented):

* ``pdp_field`` is drawn from the **writable** set — a row can never target ``title_readonly`` (hard
  constraint 2: pdpd never writes the title).
* pdpd binds only to a **user-mapped** field — the confirm path refuses a target with no
  :class:`~pdpd.db.models.catalog.FieldMapping`, so a binding can never write a field the user did
  not map.

``(store_id, source_id, source_key)`` is unique: one source fact binds to one target.
Nothing here renders to a merchant (D-023): ``source_key``/``pdp_field``/``rationale_code`` are
machine handles the client maps to copy.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk


class SourceFieldBinding(Base):
    """A confirmed relation from one source fact to one writable, user-mapped PDP field."""

    __tablename__ = "source_field_binding"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("external_source.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: The key of the fact within the source's normalized extract (a ``fields`` or ``identifiers``
    #: key), e.g. ``"mpn"``, ``"fitment"``, ``"in_the_box"``.
    source_key: Mapped[str] = mapped_column(sa.Text, nullable=False)
    #: The writable PDP field this fact feeds — never ``title_readonly`` (guarded on confirm).
    pdp_field: Mapped[str] = mapped_column(sa.Text, nullable=False)
    #: Why the AI proposed relating them — a machine code (D-023), not merchant copy.
    rationale_code: Mapped[str | None] = mapped_column(sa.Text)
    #: Who confirmed the binding (authorship of the confirmation; not a completion marker).
    confirmed_by: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("user.id"), nullable=False)
    confirmed_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.UniqueConstraint(
            "store_id", "source_id", "source_key", name="uq_source_binding_store_source_key"
        ),
    )


__all__ = ["SourceFieldBinding"]
