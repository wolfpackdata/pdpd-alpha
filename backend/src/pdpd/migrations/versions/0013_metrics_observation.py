"""metrics_observation: the append-only mirror of the platform's own reports.

M5 unit 1 (FR-7, spec 03 §6, spec 04 §1 ``read_reports``, issue #63). Lands the first of the
three metrics tables — the observation snapshot. ``tracked_sku`` (population) and
``metrics_baseline`` (captured at first edit) are their own later units and stay out of the
schema here.

The table is an **append-only event/snapshot model**: one row per (PDP, window, source report),
KPI values as a JSONB key-value bag (R2 — the paid KPI list stays cheap to change). The unique
constraint on ``(pdp_id, window, source_report_id)`` is what makes report ingestion idempotent
(re-reading a window cannot double-count) and restatement-safe (a restated report carries a new
source id and appends a fresh snapshot beside the old one — history is never mutated).

No append-only *trigger* is installed: unlike ``pdp_version`` / ``audit_log`` (which application
code legitimately closes/reads and so need a DB guard), nothing ever issues an UPDATE against
this table — the ingestion path is INSERT … ON CONFLICT DO NOTHING only. Append-only here is a
property of the sole writer, matching ``usage_event``.

Revision ID: 0013_metrics_observation
Revises: 0012_changed_products_index
Create Date: 2026-07-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0013_metrics_observation"
down_revision: str | None = "0012_changed_products_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")
_METRICS_WINDOW = postgresql.ENUM("30d", "90d", "365d", name="metrics_window", create_type=False)


def upgrade() -> None:
    bind = op.get_bind()
    _METRICS_WINDOW.create(bind, checkfirst=True)

    op.create_table(
        "metrics_observation",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("pdp_id", sa.Uuid(), nullable=False),
        sa.Column("sku", sa.String(length=255), nullable=False),
        sa.Column("window", _METRICS_WINDOW, nullable=False),
        sa.Column("source_report_id", sa.String(length=255), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column(
            "kpis",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "supplied_kpis",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["pdp_id"], ["pdp.id"]),
        sa.PrimaryKeyConstraint("id"),
        # Idempotency per (SKU, window, source report): a re-read cannot double-count; a
        # restatement (new source_report_id) appends rather than clobbers.
        sa.UniqueConstraint(
            "pdp_id", "window", "source_report_id", name="uq_metrics_observation_dedup"
        ),
    )
    op.create_index("ix_metrics_observation_store_id", "metrics_observation", ["store_id"])
    op.create_index("ix_metrics_observation_pdp_id", "metrics_observation", ["pdp_id"])
    # The mirror lookup: the latest observation for a PDP in a window, store-scoped.
    op.create_index(
        "ix_metrics_observation_mirror",
        "metrics_observation",
        ["store_id", "pdp_id", "window", "observed_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_metrics_observation_mirror", table_name="metrics_observation")
    op.drop_index("ix_metrics_observation_pdp_id", table_name="metrics_observation")
    op.drop_index("ix_metrics_observation_store_id", table_name="metrics_observation")
    op.drop_table("metrics_observation")
    _METRICS_WINDOW.drop(op.get_bind(), checkfirst=True)
