"""Ingest-side schema: the identifier-index uniqueness, webhook receipts, a claim index.

M1 unit 3 (spec 01 §2, spec 02 §2/§4, spec 03 §2/§9). Adds, all within spec 03's existing
shapes (no M2+ tables):

* **``pdp`` identity uniqueness** — a unique expression index on
  ``(store_id, platform_product_id, COALESCE(platform_variant_id, ''))`` so the catalog ingest
  can UPSERT one row per (product, variant) idempotently. ``COALESCE`` folds the nullable
  variant id to ``''`` so parentless products (NULL variant) collapse to a single identity
  rather than Postgres's "every NULL is distinct" (which would let a resumed ingest duplicate
  them). This is what makes "resume-after-kill without duplicate rows" a database guarantee.
* **``webhook_receipt``** — the idempotency/replay-safety anchor for inbound platform webhooks
  (spec 06 §4): a verified delivery is recorded once per ``(store_id, dedupe_key)``.
* **``ix_job_claim``** — ``(state, kind, created_at)`` to support the worker's
  ``FOR UPDATE SKIP LOCKED`` claim (oldest pending job of a kind first).

Revision ID: 0004_ingest_index
Revises: 0003_connect_session
Create Date: 2026-07-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004_ingest_index"
down_revision: str | None = "0003_connect_session"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")


def upgrade() -> None:
    # The identifier-index identity: one pdp row per (store, product, variant), variant NULL
    # folded to '' so parentless products have a single stable identity for UPSERT.
    op.execute(
        "CREATE UNIQUE INDEX uq_pdp_identity ON pdp "
        "(store_id, platform_product_id, (COALESCE(platform_variant_id, '')))"
    )

    op.create_table(
        "webhook_receipt",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("platform", sa.String(length=64), nullable=False),
        sa.Column("topic", sa.String(length=128), nullable=True),
        sa.Column("dedupe_key", sa.String(length=255), nullable=False),
        sa.Column("enqueued_job_id", sa.Uuid(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["enqueued_job_id"], ["job.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "dedupe_key", name="uq_webhook_receipt_store_dedupe"),
    )
    op.create_index("ix_webhook_receipt_store_id", "webhook_receipt", ["store_id"])

    # The claim index: oldest pending job of a kind first (FOR UPDATE SKIP LOCKED).
    op.create_index("ix_job_claim", "job", ["state", "kind", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_job_claim", table_name="job")
    op.drop_index("ix_webhook_receipt_store_id", table_name="webhook_receipt")
    op.drop_table("webhook_receipt")
    op.execute("DROP INDEX IF EXISTS uq_pdp_identity")
