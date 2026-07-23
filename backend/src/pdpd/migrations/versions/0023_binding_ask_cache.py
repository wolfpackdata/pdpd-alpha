"""The binding "ask" cache — one model call per unseen question (issue #97).

M8 unit 2, round-2 fix. The proposal path escalates to the model tier only for the ambiguous middle,
and caches the reply on ``(store_id, fingerprint)`` where the fingerprint is the source's content
address plus the exact prompt. Without this table, refreshing the proposals screen re-spends; with
it, the discipline matches ``entity_triage`` (tier-2 triage): one call per *unseen* question.

Revision ID: 0023_binding_ask_cache
Revises: 0022_source_field_binding
Create Date: 2026-07-22
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0023_binding_ask_cache"
down_revision: str | None = "0022_source_field_binding"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "binding_ask_cache",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.PrimaryKeyConstraint("id"),
        # The cache key: one answer per store per question. Store-scoped by construction, so one
        # merchant's cached answer can never serve another's.
        sa.UniqueConstraint("store_id", "fingerprint", name="uq_binding_ask_store_fingerprint"),
    )
    op.create_index("ix_binding_ask_cache_store_id", "binding_ask_cache", ["store_id"])


def downgrade() -> None:
    op.drop_index("ix_binding_ask_cache_store_id", table_name="binding_ask_cache")
    op.drop_table("binding_ask_cache")
