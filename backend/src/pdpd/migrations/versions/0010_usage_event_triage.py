"""Usage metering + the judge's unknown-entity triage cache.

M3 unit 3 (spec 03 §5, spec 05 §2/§6, spec 10, issue #42). Adds the two tables tier-2 judge
escalation is the first to write:

* **``usage_event``** (spec 03 §5) — the raw metering stream (one row per metered action), the
  source of the **tier-2 escalation rate** (spec 10, the D2 NFR watch-metric). Introduced here,
  ahead of the money milestone that will read it, because escalation accounting requires it.
* **``entity_triage``** (spec 05 §6) — the unknown-entity triage cache, keyed by structural
  fingerprint per store: one model call per widget, not per SKU.

Both store-scoped (ADR 0002). Neither is a gate — the deterministic veto stays in code.

Revision ID: 0010_usage_event_triage
Revises: 0009_judge_report
Create Date: 2026-07-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0010_usage_event_triage"
down_revision: str | None = "0009_judge_report"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")

USAGE_EVENT_KIND = postgresql.ENUM(
    "model_call", "platform_call", "publish", "judge", name="usage_event_kind", create_type=False
)


def upgrade() -> None:
    bind = op.get_bind()
    USAGE_EVENT_KIND.create(bind, checkfirst=True)

    op.create_table(
        "usage_event",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("kind", USAGE_EVENT_KIND, nullable=False),
        sa.Column("operation", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("output_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "attributes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["job_id"], ["job.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_usage_event_store_id", "usage_event", ["store_id"])
    op.create_index("ix_usage_event_store_kind", "usage_event", ["store_id", "kind"])
    op.create_index("ix_usage_event_operation", "usage_event", ["operation"])

    op.create_table(
        "entity_triage",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("signature", sa.Text(), nullable=False),
        sa.Column(
            "classification",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "fingerprint", name="uq_entity_triage_store_fingerprint"),
    )
    op.create_index("ix_entity_triage_store_id", "entity_triage", ["store_id"])


def downgrade() -> None:
    op.drop_index("ix_entity_triage_store_id", table_name="entity_triage")
    op.drop_table("entity_triage")

    op.drop_index("ix_usage_event_operation", table_name="usage_event")
    op.drop_index("ix_usage_event_store_kind", table_name="usage_event")
    op.drop_index("ix_usage_event_store_id", table_name="usage_event")
    op.drop_table("usage_event")

    bind = op.get_bind()
    USAGE_EVENT_KIND.drop(bind, checkfirst=True)
