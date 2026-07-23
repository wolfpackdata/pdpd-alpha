"""Source field binding + manufacturer marking + the metafield gap fallback.

M8 unit 2 (spec 01 §16.3, ADR 0003 decision 2, issue #97). Three changes, all in service of binding
an external source's facts to a PDP's fields **safely by default**:

* ``source_field_binding`` — one row per **confirmed** binding (a source fact → a writable,
  user-mapped PDP field). Never the title; never bulk auto-bound.
* ``external_source.is_manufacturer`` — the user marks which source is the manufacturer (default
  false; a source is never the manufacturer until the user says so).
* ``field_mapping.manual_value`` — the narrow manual/whitelist fallback for a **designated**
  metafield the platform will not serve (WooCommerce ``_``-protected, BigCommerce cross-app). Null
  on the normal path; only ever meaningful for a metafield-addressed mapping the user created.

Revision ID: 0022_source_field_binding
Revises: 0021_external_source
Create Date: 2026-07-22
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0022_source_field_binding"
down_revision: str | None = "0021_external_source"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")


def upgrade() -> None:
    # The user's manufacturer marking on a source (spec 01 §16.1).
    op.add_column(
        "external_source",
        sa.Column(
            "is_manufacturer",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    # The narrow manual/whitelist fallback for a designated, platform-gapped metafield (ADR 0003).
    op.add_column("field_mapping", sa.Column("manual_value", sa.Text(), nullable=True))

    op.create_table(
        "source_field_binding",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("source_key", sa.Text(), nullable=False),
        sa.Column("pdp_field", sa.Text(), nullable=False),
        sa.Column("rationale_code", sa.Text(), nullable=True),
        sa.Column("confirmed_by", sa.Uuid(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["source_id"], ["external_source.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["confirmed_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        # One source fact binds to one target — a re-confirm updates in place, never duplicates.
        sa.UniqueConstraint(
            "store_id", "source_id", "source_key", name="uq_source_binding_store_source_key"
        ),
    )
    op.create_index("ix_source_field_binding_store_id", "source_field_binding", ["store_id"])
    op.create_index("ix_source_field_binding_source_id", "source_field_binding", ["source_id"])


def downgrade() -> None:
    op.drop_index("ix_source_field_binding_source_id", table_name="source_field_binding")
    op.drop_index("ix_source_field_binding_store_id", table_name="source_field_binding")
    op.drop_table("source_field_binding")
    op.drop_column("field_mapping", "manual_value")
    op.drop_column("external_source", "is_manufacturer")
