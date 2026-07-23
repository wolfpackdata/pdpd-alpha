"""Catalog & PDP identity models (spec 03 §2).

The M0 core tables — the normalized ``pdp`` page identity (whose identifier columns are the
omnibox index) and ``field_mapping`` (no row = pdpd does not read or write that field — no
defaults, ever) — plus the two M1 style/dimensions tables (``css_template``,
``catalog_dimensions``, added by migration ``0005_css_dimensions``): the CSS the editor
renders with and the catalog-dimensions agent's store map.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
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

# Where a css_template's stylesheet bytes came from (spec 03 §2): the authenticated theme read
# or the direct-upload fallback taken when the read is unavailable (spec 01 §2). There is no
# write source — pdpd never writes theme/CSS assets (hard constraint 3).
CSS_TEMPLATE_SOURCE = sa.Enum("api", "upload", name="css_template_source")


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
    # The narrow manual/whitelist fallback (ADR 0003, issue #97): a value the user supplies for a
    # **designated** metafield the platform will not serve — WooCommerce ``_``-protected meta,
    # BigCommerce cross-app private metafields. Null on the normal path; only ever meaningful for a
    # metafield-addressed mapping the user actually created, so it can never widen what pdpd reads.
    manual_value: Mapped[str | None] = mapped_column(sa.Text)
    mapped_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"))
    mapped_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.UniqueConstraint("store_id", "pdp_field", name="uq_field_mapping_store_field"),
    )


class CssTemplate(Base):
    """A stylesheet bundle the editor renders a PDP with (spec 03 §2, spec 01 §2.3).

    The bytes live in the blob seam addressed by ``content_hash`` (content-addressed, ADR
    0009) — this row is metadata only. ``variant_signature`` is a whitespace-insensitive
    signature of the bundle, the key bulk uses to verify a target PDP's CSS matches the loaded
    one (spec 01 §12.6); it is what a re-read upserts on, so an unchanged theme never creates a
    duplicate row. ``source`` records whether the bundle came from the authenticated theme read
    or the upload fallback. **Never written back to the store** — there is no write path.
    """

    __tablename__ = "css_template"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(CSS_TEMPLATE_SOURCE, nullable=False)
    # The blob address of the stylesheet bytes (exact-bytes SHA-256 → blob seam).
    content_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    # Whitespace-insensitive bundle signature — the consistency-comparison key.
    variant_signature: Mapped[str] = mapped_column(sa.String(128), nullable=False)
    fetched_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        # One row per distinct CSS variant per store — a re-read of the same theme upserts.
        sa.UniqueConstraint("store_id", "variant_signature", name="uq_css_template_store_variant"),
    )


class CatalogDimensions(Base):
    """The catalog-dimensions agent's store map (spec 03 §2, spec 01 §2.4).

    One current snapshot per store (``store_id`` unique — a re-learn upserts). It is the input
    to bulk buckets (spec 01 §12.5) and the CSS-consistency bucketing: the enumerated
    ``taxonomy`` (tags, collections, product types, vendors/brands), the ``template_inventory``
    (each detected template variant + how many PDPs render with it), and the ``proposed_buckets``
    the agent derives from URL / tags / brand. ``model`` records which gateway produced the
    snapshot (the deterministic stub until go-live, D-003).
    """

    __tablename__ = "catalog_dimensions"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, unique=True
    )
    # {tags: [...], collections: [...], product_types: [...], vendors: [...]}
    taxonomy: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    # [{template_ref, pdp_count}, ...]
    template_inventory: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
    )
    # [{kind: tag|brand|url, value, size}, ...] — proposed, user only orders (spec 01 §12.5).
    proposed_buckets: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
    )
    model: Mapped[str | None] = mapped_column(sa.String(128))
    learned_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    created_at: Mapped[dt.datetime] = created_at()
