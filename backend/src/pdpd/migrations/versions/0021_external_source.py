"""External-source ingest schema: ``external_source``.

M8 unit 1 (spec 01 §16, ADR 0004, issue #96). One row per ingested external source — a spreadsheet,
an attested product URL, or a born-digital PDF that passed the usability gate. Content-addressed
(``content_hash``, ADR 0002) with ``(store_id, content_hash)`` unique so a re-ingest of identical
content dedups. The normalized extract (``fields``/``rows``/``identifiers``/``text``/``warnings``)
lives in the ``payload`` JSONB. The attestation columns are **not null**: no source comes to rest
without the Terms consent ADR 0004 requires (the version accepted + who accepted it).

A *rejected* or *refused* source is never stored — it never became a source — so there is no status
value here for those; ``status`` is ``ingested`` or ``needs_review`` only.

Revision ID: 0021_external_source
Revises: 0020_monthly_rebate_idempotency
Create Date: 2026-07-22
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0021_external_source"
down_revision: str | None = "0020_monthly_rebate_idempotency"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "external_source",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("extractor", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("attestation_version", sa.Text(), nullable=False),
        sa.Column("attested_by", sa.Uuid(), nullable=False),
        sa.Column("attested_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["attested_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        # A re-ingest of byte-identical content for the same store dedups on this key.
        sa.UniqueConstraint("store_id", "content_hash", name="uq_external_source_store_hash"),
    )
    op.create_index("ix_external_source_store_id", "external_source", ["store_id"])


def downgrade() -> None:
    op.drop_index("ix_external_source_store_id", table_name="external_source")
    op.drop_table("external_source")
