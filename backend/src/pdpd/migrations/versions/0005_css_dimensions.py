"""Style & dimensions schema: ``css_template`` and ``catalog_dimensions``.

M1 unit 4 (spec 01 §2.3-2.5, spec 03 §2, issue #25). Adds the two tables the style-ingestion
and catalog-dimensions steps of ingest write, both exactly as spec 03 §2 shapes them (no M2+
tables):

* **``css_template``** — the stylesheet bundle the editor renders a PDP with. Its bytes live in
  the blob seam addressed by ``content_hash``; ``variant_signature`` is the whitespace-insensitive
  consistency key (one row per distinct variant per store, so a re-read upserts). ``source`` is
  ``api`` (the authenticated theme read) or ``upload`` (the direct-upload fallback). There is no
  write path — pdpd never writes theme/CSS assets (hard constraint 3).
* **``catalog_dimensions``** — the catalog-dimensions agent's store map: one snapshot per store
  (``store_id`` unique → a re-learn upserts) carrying the enumerated ``taxonomy``, the
  ``template_inventory``, and the ``proposed_buckets`` (from URL / tags / brand). Input to bulk
  buckets and the CSS-consistency bucketing.

Revision ID: 0005_css_dimensions
Revises: 0004_ingest_index
Create Date: 2026-07-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0005_css_dimensions"
down_revision: str | None = "0004_ingest_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")

CSS_TEMPLATE_SOURCE = postgresql.ENUM(
    "api", "upload", name="css_template_source", create_type=False
)


def upgrade() -> None:
    bind = op.get_bind()
    CSS_TEMPLATE_SOURCE.create(bind, checkfirst=True)

    op.create_table(
        "css_template",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("source", CSS_TEMPLATE_SOURCE, nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("variant_signature", sa.String(length=128), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "variant_signature", name="uq_css_template_store_variant"),
    )
    op.create_index("ix_css_template_store_id", "css_template", ["store_id"])

    op.create_table(
        "catalog_dimensions",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column(
            "taxonomy",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "template_inventory",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "proposed_buckets",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("learned_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.PrimaryKeyConstraint("id"),
        # One current snapshot per store — a re-learn upserts on this key.
        sa.UniqueConstraint("store_id", name="uq_catalog_dimensions_store"),
    )


def downgrade() -> None:
    op.drop_table("catalog_dimensions")
    op.drop_index("ix_css_template_store_id", table_name="css_template")
    op.drop_table("css_template")
    CSS_TEMPLATE_SOURCE.drop(op.get_bind(), checkfirst=True)
