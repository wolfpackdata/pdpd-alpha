"""Group rules, the cached relevance verdict, the needs-review queue, and the add-on (issue #99).

M8 unit 4 (ADR 0003 decisions 1 & 3, spec 01 §16.6–16.7). Four tables and five enums:

* ``source_group_rule`` — the platform-neutral dynamic rule pdpd owns (predicate + source),
  re-evaluated against the platform filter API so a growing catalog auto-inherits the source.
* ``relevance_verdict`` — the cached verdict keyed on the ``(source, product)`` content-hash pair,
  so an unchanged pair never re-judges.
* ``relevance_review`` — the needs-review queue an uncertain verdict lands in, never skipped.
* ``store_addon_subscription`` — the per-store add-on that gates the whole external-source feature.

Revision ID: 0025_group_rules_relevance_addon
Revises: 0024_source_watch
Create Date: 2026-07-23
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0025_group_rules_relevance_addon"
down_revision: str | None = "0024_source_watch"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")

_PREDICATE_KIND = sa.Enum(
    "brand",
    "tag",
    "title_contains",
    "url_contains",
    "product_type",
    "identifier",
    name="group_predicate_kind",
)
_DECIDED_BY = sa.Enum("identifier", "lexical", "model", name="relevance_decided_by")
_OUTCOME = sa.Enum("accept", "reject", "uncertain", name="relevance_outcome")
_REVIEW_STATUS = sa.Enum("open", "resolved", name="relevance_review_status")
_ADDON_STATUS = sa.Enum("active", "cancelled", name="store_addon_status")


def upgrade() -> None:
    op.create_table(
        "source_group_rule",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("predicate_kind", _PREDICATE_KIND, nullable=False),
        sa.Column("predicate_value", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("last_resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["source_id"], ["external_source.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "source_id", name="uq_source_group_rule_store_source"),
    )
    op.create_index("ix_source_group_rule_store_id", "source_group_rule", ["store_id"])
    op.create_index("ix_source_group_rule_source_id", "source_group_rule", ["source_id"])

    op.create_table(
        "relevance_verdict",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("source_content_hash", sa.Text(), nullable=False),
        sa.Column("product_content_hash", sa.Text(), nullable=False),
        sa.Column("stage", sa.Integer(), nullable=False),
        sa.Column("decided_by", _DECIDED_BY, nullable=False),
        sa.Column("outcome", _OUTCOME, nullable=False),
        sa.Column(
            "features",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "store_id",
            "source_content_hash",
            "product_content_hash",
            name="uq_relevance_verdict_pair",
        ),
    )
    op.create_index("ix_relevance_verdict_store_id", "relevance_verdict", ["store_id"])

    op.create_table(
        "relevance_review",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("pdp_id", sa.Uuid(), nullable=False),
        sa.Column("source_content_hash", sa.Text(), nullable=False),
        sa.Column("product_content_hash", sa.Text(), nullable=False),
        sa.Column("status", _REVIEW_STATUS, server_default=sa.text("'open'"), nullable=False),
        sa.Column("reason_code", sa.Text(), nullable=False),
        sa.Column(
            "features",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("resolved_by", sa.Uuid(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution", _OUTCOME, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["source_id"], ["external_source.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["pdp_id"], ["pdp.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resolved_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "store_id", "source_id", "pdp_id", name="uq_relevance_review_source_pdp"
        ),
    )
    op.create_index("ix_relevance_review_store_id", "relevance_review", ["store_id"])
    op.create_index("ix_relevance_review_source_id", "relevance_review", ["source_id"])
    op.create_index("ix_relevance_review_pdp_id", "relevance_review", ["pdp_id"])

    op.create_table(
        "store_addon_subscription",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("addon", sa.Text(), nullable=False),
        sa.Column("status", _ADDON_STATUS, server_default=sa.text("'active'"), nullable=False),
        sa.Column("started_by", sa.Uuid(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["started_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", name="uq_store_addon_subscription_store"),
    )
    op.create_index(
        "ix_store_addon_subscription_store_id", "store_addon_subscription", ["store_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_store_addon_subscription_store_id", table_name="store_addon_subscription")
    op.drop_table("store_addon_subscription")
    op.drop_index("ix_relevance_review_pdp_id", table_name="relevance_review")
    op.drop_index("ix_relevance_review_source_id", table_name="relevance_review")
    op.drop_index("ix_relevance_review_store_id", table_name="relevance_review")
    op.drop_table("relevance_review")
    op.drop_index("ix_relevance_verdict_store_id", table_name="relevance_verdict")
    op.drop_table("relevance_verdict")
    op.drop_index("ix_source_group_rule_source_id", table_name="source_group_rule")
    op.drop_index("ix_source_group_rule_store_id", table_name="source_group_rule")
    op.drop_table("source_group_rule")
    bind = op.get_bind()
    _ADDON_STATUS.drop(bind, checkfirst=True)
    _REVIEW_STATUS.drop(bind, checkfirst=True)
    _OUTCOME.drop(bind, checkfirst=True)
    _DECIDED_BY.drop(bind, checkfirst=True)
    _PREDICATE_KIND.drop(bind, checkfirst=True)
