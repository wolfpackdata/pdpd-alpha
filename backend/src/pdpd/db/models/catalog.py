"""Catalog & PDP identity models (spec 03 §2).

Only the two M0 tables live here: the normalized ``pdp`` page identity (whose identifier
columns are the omnibox index) and ``field_mapping`` (no row = pdpd does not read or write
that field — no defaults, ever). ``catalog_dimensions`` and ``css_template`` are M1+ and are
owned by later migrations.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk

# The five mapped fields (spec 03 §2). Title is read-only by construction — a title_readonly
# mapping tells pdpd where to *read* the title, never to write it.
PDP_FIELD = sa.Enum(
    "description",
    "bullets",
    "seo_description",
    "tags",
    "media",
    "title_readonly",
    name="pdp_field",
)


class Pdp(Base):
    """The normalized product/page identity (spec 03 §2), store-scoped.

    The identifier columns (``sku``, ``upc``, ``parent_id``, ``title``, ``url``,
    ``platform_product_id``) are the omnibox index — every lookup is store-scoped, so the
    indexes below lead with ``store_id``.
    """

    __tablename__ = "pdp"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    platform_product_id: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    platform_variant_id: Mapped[str | None] = mapped_column(sa.String(255))
    sku: Mapped[str | None] = mapped_column(sa.String(255))
    upc: Mapped[str | None] = mapped_column(sa.String(255))
    parent_id: Mapped[str | None] = mapped_column(sa.String(255))
    # Whichever store field the user mapped as Title (read-only by construction).
    title: Mapped[str | None] = mapped_column(sa.Text)
    url: Mapped[str | None] = mapped_column(sa.String(2048))
    template_ref: Mapped[str | None] = mapped_column(sa.String(255))
    tracked: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.false())
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        # Store-scoped omnibox indexes — nothing looks a PDP up cross-store.
        sa.Index("ix_pdp_store_platform_product", "store_id", "platform_product_id"),
        sa.Index("ix_pdp_store_sku", "store_id", "sku"),
        sa.Index("ix_pdp_store_upc", "store_id", "upc"),
        sa.Index("ix_pdp_store_parent", "store_id", "parent_id"),
        sa.Index("ix_pdp_store_url", "store_id", "url"),
    )


class FieldMapping(Base):
    """Which platform field/metafield each pdpd field maps to (spec 03 §2).

    **No row = pdpd does not read or write that field.** No defaults, ever (R7 Q15). One
    mapping per field per store, enforced by the unique constraint.
    """

    __tablename__ = "field_mapping"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    pdp_field: Mapped[str] = mapped_column(PDP_FIELD, nullable=False)
    # The platform's field / metafield address for this mapping.
    platform_address: Mapped[str] = mapped_column(sa.String(512), nullable=False)
    mapped_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"))
    mapped_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.UniqueConstraint("store_id", "pdp_field", name="uq_field_mapping_store_field"),
    )
