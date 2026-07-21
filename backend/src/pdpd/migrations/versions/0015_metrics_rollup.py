"""metrics_rollup — the precomputed trailing-window ROI cache (M5 unit 3, FR-7, issue #65).

Lands the one table this unit adds: ``metrics_rollup``, the interactive cache a **rollup job**
fills so the store-level ROI surface is a single indexed scan on ``(store_id, window)`` rather
than an O(catalog) recompute of the mirror → baseline → Δ% → attribution chain per page load
(spec 02 §4).

Unlike the other metrics tables this one is a **derived cache, not a record**: it is upserted
each rollup pass from the append-only sources and carries **no immutability trigger** — a stale
row is simply overwritten, and it is never a source of truth. So there is deliberately nothing
here but the table, its uniqueness (the upsert target) and the store-level range index.

Revision ID: 0015_metrics_rollup
Revises: 0014_tracked_sku_baseline
Create Date: 2026-07-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0015_metrics_rollup"
down_revision: str | None = "0014_tracked_sku_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")
# The report-window enum already exists (created by 0013 for metrics_observation).
_METRICS_WINDOW = postgresql.ENUM("30d", "90d", "365d", name="metrics_window", create_type=False)


def upgrade() -> None:
    op.create_table(
        "metrics_rollup",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("pdp_id", sa.Uuid(), nullable=False),
        sa.Column("sku", sa.String(length=255), nullable=True),
        sa.Column("window", _METRICS_WINDOW, nullable=False),
        sa.Column(
            "deltas",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "attribution",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("current_source_report_id", sa.String(length=255), nullable=True),
        sa.Column("current_observed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("computed_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["pdp_id"], ["pdp.id"]),
        sa.PrimaryKeyConstraint("id"),
        # One rollup row per (PDP, window) — the upsert target for a rollup pass.
        sa.UniqueConstraint("pdp_id", "window", name="uq_metrics_rollup_pdp_window"),
    )
    op.create_index("ix_metrics_rollup_store_id", "metrics_rollup", ["store_id"])
    op.create_index("ix_metrics_rollup_pdp_id", "metrics_rollup", ["pdp_id"])
    # The store-level surface: every tracked SKU's rollup for a window, paged by pdp_id — an index
    # range scan on (store_id, window), never an O(catalog) recompute (spec 02 §4).
    op.create_index(
        "ix_metrics_rollup_store_window", "metrics_rollup", ["store_id", "window", "pdp_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_metrics_rollup_store_window", table_name="metrics_rollup")
    op.drop_index("ix_metrics_rollup_pdp_id", table_name="metrics_rollup")
    op.drop_index("ix_metrics_rollup_store_id", table_name="metrics_rollup")
    op.drop_table("metrics_rollup")
