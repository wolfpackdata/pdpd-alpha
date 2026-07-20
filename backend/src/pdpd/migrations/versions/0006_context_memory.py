"""Context-memory schema: ``store_context`` and ``store_user_context``.

M2 unit 1 (spec 01 §17, spec 03 §8, summary 04, issue #32). Adds the two context-memory
layers exactly as spec 03 §8 shapes them:

* **``store_context``** — the admin store-level layer, one row per store (``store_id`` unique
  → a re-save upserts). Injected into every AI surface; admin-only edit.
* **``store_user_context``** — the store-user-level layer, one row per ``(store_id, user_id)``.
  The user's own layer; injected into that user's chat/editing sessions only; a non-blank row
  drives the session reminder.

Both carry the **2,000-character cap as a column ``CHECK``** (``char_length(text) <= 2000``) —
the last line of defense behind the API's own cap enforcement. "Admin wins on conflict" is a
prompt-assembly fact, never a schema one — no ordering column exists here on purpose.

Revision ID: 0006_context_memory
Revises: 0005_css_dimensions
Create Date: 2026-07-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0006_context_memory"
down_revision: str | None = "0005_css_dimensions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")
_CAP = 2000


def upgrade() -> None:
    op.create_table(
        "store_context",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("text", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["updated_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        # One admin context per store — a re-save upserts on this key.
        sa.UniqueConstraint("store_id", name="uq_store_context_store"),
        sa.CheckConstraint(f"char_length(text) <= {_CAP}", name="ck_store_context_cap"),
    )

    op.create_table(
        "store_user_context",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("text", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        # One context per (store, user) — a re-save upserts on this key.
        sa.UniqueConstraint("store_id", "user_id", name="uq_store_user_context_store_user"),
        sa.CheckConstraint(f"char_length(text) <= {_CAP}", name="ck_store_user_context_cap"),
    )
    op.create_index("ix_store_user_context_store_id", "store_user_context", ["store_id"])
    op.create_index("ix_store_user_context_user_id", "store_user_context", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_store_user_context_user_id", table_name="store_user_context")
    op.drop_index("ix_store_user_context_store_id", table_name="store_user_context")
    op.drop_table("store_user_context")
    op.drop_table("store_context")
