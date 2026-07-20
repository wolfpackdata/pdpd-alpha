"""The preservation judge's persisted result.

M3 unit 1 (spec 01 §6, spec 03 §3, spec 05 §1/§4, issue #40). Adds the one M3 table the
deterministic preservation judge writes:

* **``judge_report``** (spec 03 §3) — the Preservation Report's data for one PDP version: the
  ``outcome`` (``pass`` / ``soft_fail`` / ``hard_fail``), the ``tier_reached`` (1 deterministic,
  2 with a model classification folded in — which can only protect more, never upgrade), the
  ``manifest_delta`` grouped by cause (the merchant-facing report body; research §7), and the
  typed, per-product, logged ``overrides`` ("publish anyway" — never bulk, never a default). Row
  is store-scoped (ADR 0002 tenancy) and references the ``pdp_version`` it judged.

The judge's *veto* is deterministic code, not this table (:mod:`pdpd.judge.tier1`). This is the
record the report UI and the audit trail read.

Revision ID: 0009_judge_report
Revises: 0008_media_lifecycle
Create Date: 2026-07-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0009_judge_report"
down_revision: str | None = "0008_media_lifecycle"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")

JUDGE_OUTCOME = postgresql.ENUM(
    "pass", "soft_fail", "hard_fail", name="judge_outcome", create_type=False
)


def upgrade() -> None:
    bind = op.get_bind()
    JUDGE_OUTCOME.create(bind, checkfirst=True)

    op.create_table(
        "judge_report",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("tier_reached", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("outcome", JUDGE_OUTCOME, nullable=False),
        sa.Column(
            "manifest_delta",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "overrides",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["version_id"], ["pdp_version.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_judge_report_store_id", "judge_report", ["store_id"])
    op.create_index("ix_judge_report_version", "judge_report", ["version_id"])


def downgrade() -> None:
    op.drop_index("ix_judge_report_version", table_name="judge_report")
    op.drop_index("ix_judge_report_store_id", table_name="judge_report")
    op.drop_table("judge_report")

    bind = op.get_bind()
    JUDGE_OUTCOME.drop(bind, checkfirst=True)
