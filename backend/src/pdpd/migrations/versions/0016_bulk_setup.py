"""Bulk setup, the evidence gate, and buckets — spec 03 §4's bulk tables.

M6 unit 1 (issue #75, spec 01 §12.1–12.3 + §12.5). Lands ``saved_bulk_action``, ``bulk_run``,
``bulk_bucket``, ``bulk_page_outcome`` — plus ``bulk_bucket_member``, the constraint that makes
"buckets are disjoint by construction" an actual construction.

The two properties this migration exists to make structural:

* **Exactly one autosave per store/user** — a partial unique index. The bulk setup auto-saves as
  it is built, so there is always a *last* setup and never two.
* **The evidence gate is a CHECK, not a code path** — ``ck_bulk_run_evidence_gate`` refuses any
  ``bulk_run`` state other than ``pending_evidence`` unless the exemplar version, the approving
  user, and the verified-at timestamp are all present. A route that forgot the gate, a worker that
  raced it, or a hand-written ``UPDATE`` all fail at the database.
* **A run carries the scope it was approved against** — ``bulk_run`` holds its own copy of the
  selection rule and the resolved page-id list, and ``ck_bulk_run_scope_recorded`` refuses a run
  without one. The saved action it came from stays editable (the autosave is upserted as the setup
  is built); the run's record of what the human approved does not move with it.

``pdp_version.bulk_run_id`` deliberately stays a bare grouping key (no FK added here): reverts and
version queries already treat it as one, and adding the reference is a separate, migrating change
once the fan-out is the only writer of bulk-run ids.

Revision ID: 0016_bulk_setup
Revises: 0015_metrics_rollup
Create Date: 2026-07-21
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0016_bulk_setup"
down_revision: str | None = "0015_metrics_rollup"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")

_SAVED_BULK_ACTION_STATUS = postgresql.ENUM(
    "autosave", "named", "run_snapshot", name="saved_bulk_action_status", create_type=False
)
_SELECTION_RULE_KIND = postgresql.ENUM(
    "catalog",
    "collection",
    "url_pattern",
    "title_pattern",
    name="selection_rule_kind",
    create_type=False,
)
_BULK_RUN_STATE = postgresql.ENUM(
    "pending_evidence",
    "approved",
    "running",
    "paused_between_buckets",
    "stopped_at_cap",
    "done",
    name="bulk_run_state",
    create_type=False,
)
_BULK_BUCKET_DERIVATION = postgresql.ENUM(
    "collection",
    "tag",
    "url",
    "product_type",
    "vendor",
    "template",
    "size_fallback",
    name="bulk_bucket_derivation",
    create_type=False,
)
_BULK_BUCKET_STATE = postgresql.ENUM(
    "pending", "running", "paused", "done", "skipped", name="bulk_bucket_state", create_type=False
)
_BULK_PAGE_OUTCOME = postgresql.ENUM(
    "published",
    "flagged_skipped",
    "css_mismatch",
    "judge_failed",
    "error",
    name="bulk_page_outcome_kind",
    create_type=False,
)

_ENUMS = (
    _SAVED_BULK_ACTION_STATUS,
    _SELECTION_RULE_KIND,
    _BULK_RUN_STATE,
    _BULK_BUCKET_DERIVATION,
    _BULK_BUCKET_STATE,
    _BULK_PAGE_OUTCOME,
)


def upgrade() -> None:
    bind = op.get_bind()
    for enum in _ENUMS:
        enum.create(bind, checkfirst=True)

    # --- saved_bulk_action -------------------------------------------------------------------
    op.create_table(
        "saved_bulk_action",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=True),
        sa.Column("status", _SAVED_BULK_ACTION_STATUS, nullable=False),
        # The exemplar is a REFERENCE, never a copy — there is no content column here.
        sa.Column("exemplar_version_id", sa.Uuid(), nullable=True),
        sa.Column("selection_rule_kind", _SELECTION_RULE_KIND, nullable=False),
        sa.Column(
            "selection_rule_params",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "resolved_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("cost_estimate_at_save", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("saved_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["user.id"]),
        sa.ForeignKeyConstraint(["exemplar_version_id"], ["pdp_version.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "status <> 'named' OR (label IS NOT NULL AND btrim(label) <> '')",
            name="ck_saved_bulk_action_named_has_label",
        ),
    )
    op.create_index("ix_saved_bulk_action_store_id", "saved_bulk_action", ["store_id"])
    # Exactly one autosave per store/user (spec 03 §4) — enforced, not assumed.
    op.create_index(
        "uq_saved_bulk_action_one_autosave",
        "saved_bulk_action",
        ["store_id", "created_by"],
        unique=True,
        postgresql_where=sa.text("status = 'autosave'"),
    )
    op.create_index(
        "ix_saved_bulk_action_store_status",
        "saved_bulk_action",
        ["store_id", "status", "saved_at"],
    )

    # --- bulk_run ----------------------------------------------------------------------------
    op.create_table(
        "bulk_run",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("saved_bulk_action_id", sa.Uuid(), nullable=False),
        sa.Column("state", _BULK_RUN_STATE, nullable=False),
        # The approved scope, COPIED onto the run when it is opened. A run never reads its scope
        # back out of saved_bulk_action, so editing a saved action (the autosave is upserted on
        # every keystroke of the setup) cannot move an open run's target set.
        sa.Column("selection_rule_kind", _SELECTION_RULE_KIND, nullable=False),
        sa.Column(
            "selection_rule_params",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "approved_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("scope_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scope_confirmed_by", sa.Uuid(), nullable=True),
        sa.Column("exemplar_version_id", sa.Uuid(), nullable=True),
        sa.Column("exemplar_pdp_id", sa.Uuid(), nullable=True),
        sa.Column("evidence_content_hash", sa.String(length=64), nullable=True),
        sa.Column("approved_by", sa.Uuid(), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "totals",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["saved_bulk_action_id"], ["saved_bulk_action.id"]),
        sa.ForeignKeyConstraint(["exemplar_version_id"], ["pdp_version.id"]),
        sa.ForeignKeyConstraint(["exemplar_pdp_id"], ["pdp.id"]),
        sa.ForeignKeyConstraint(["approved_by"], ["user.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["user.id"]),
        sa.ForeignKeyConstraint(["scope_confirmed_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        # THE EVIDENCE GATE (spec 01 §12.3). A run leaves pending_evidence only with the full
        # triple: exemplar published version + the approving user + the verified-at timestamp.
        sa.CheckConstraint(
            "state = 'pending_evidence' OR ("
            "exemplar_version_id IS NOT NULL AND approved_by IS NOT NULL "
            "AND verified_at IS NOT NULL)",
            name="ck_bulk_run_evidence_gate",
        ),
        # THE APPROVED SCOPE IS PART OF THE RECORD. A run always carries the page-id list it was
        # approved against; an empty list is a measurement, a missing one is a run nobody can say
        # was signed off on anything.
        sa.CheckConstraint(
            "jsonb_typeof(approved_snapshot -> 'pdp_ids') IS NOT DISTINCT FROM 'array'",
            name="ck_bulk_run_scope_recorded",
        ),
    )
    op.create_index("ix_bulk_run_store_id", "bulk_run", ["store_id"])
    op.create_index("ix_bulk_run_saved_bulk_action_id", "bulk_run", ["saved_bulk_action_id"])
    op.create_index("ix_bulk_run_store_state", "bulk_run", ["store_id", "state", "created_at"])

    # --- bulk_bucket -------------------------------------------------------------------------
    op.create_table(
        "bulk_bucket",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("bulk_run_id", sa.Uuid(), nullable=False),
        sa.Column("derivation", _BULK_BUCKET_DERIVATION, nullable=False),
        sa.Column("derivation_value", sa.String(length=512), nullable=False),
        sa.Column("user_order", sa.Integer(), nullable=False),
        sa.Column("state", _BULK_BUCKET_STATE, server_default=sa.text("'pending'"), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("uncertainty", sa.Float(), nullable=True),
        sa.Column("published_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("skipped_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failed_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["bulk_run_id"], ["bulk_run.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("bulk_run_id", "user_order", name="uq_bulk_bucket_run_order"),
        sa.UniqueConstraint(
            "bulk_run_id", "derivation", "derivation_value", name="uq_bulk_bucket_run_value"
        ),
        # Non-empty by construction (spec 03 §4).
        sa.CheckConstraint("size > 0", name="ck_bulk_bucket_non_empty"),
    )
    op.create_index("ix_bulk_bucket_bulk_run_id", "bulk_bucket", ["bulk_run_id"])

    # --- bulk_bucket_member ------------------------------------------------------------------
    op.create_table(
        "bulk_bucket_member",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("bulk_run_id", sa.Uuid(), nullable=False),
        sa.Column("bucket_id", sa.Uuid(), nullable=False),
        sa.Column("pdp_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["bulk_run_id"], ["bulk_run.id"]),
        sa.ForeignKeyConstraint(["bucket_id"], ["bulk_bucket.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["pdp_id"], ["pdp.id"]),
        sa.PrimaryKeyConstraint("id"),
        # Disjoint by construction: a page belongs to exactly one bucket of a run.
        sa.UniqueConstraint("bulk_run_id", "pdp_id", name="uq_bulk_bucket_member_run_pdp"),
    )
    op.create_index("ix_bulk_bucket_member_bulk_run_id", "bulk_bucket_member", ["bulk_run_id"])
    op.create_index("ix_bulk_bucket_member_bucket_id", "bulk_bucket_member", ["bucket_id"])

    # --- bulk_page_outcome -------------------------------------------------------------------
    op.create_table(
        "bulk_page_outcome",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("bulk_run_id", sa.Uuid(), nullable=False),
        sa.Column("bucket_id", sa.Uuid(), nullable=True),
        sa.Column("pdp_id", sa.Uuid(), nullable=False),
        sa.Column("outcome", _BULK_PAGE_OUTCOME, nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=True),
        sa.Column("sampled", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["bulk_run_id"], ["bulk_run.id"]),
        sa.ForeignKeyConstraint(["bucket_id"], ["bulk_bucket.id"]),
        sa.ForeignKeyConstraint(["pdp_id"], ["pdp.id"]),
        sa.ForeignKeyConstraint(["version_id"], ["pdp_version.id"]),
        sa.PrimaryKeyConstraint("id"),
        # One outcome per page per run — the resume anchor that makes exactly-once metering
        # possible (spec 01 §12.7).
        sa.UniqueConstraint("bulk_run_id", "pdp_id", name="uq_bulk_page_outcome_run_pdp"),
    )
    op.create_index("ix_bulk_page_outcome_bulk_run_id", "bulk_page_outcome", ["bulk_run_id"])
    op.create_index("ix_bulk_page_outcome_pdp_id", "bulk_page_outcome", ["pdp_id"])
    op.create_index(
        "ix_bulk_page_outcome_run_outcome", "bulk_page_outcome", ["bulk_run_id", "outcome"]
    )


def downgrade() -> None:
    op.drop_table("bulk_page_outcome")
    op.drop_table("bulk_bucket_member")
    op.drop_table("bulk_bucket")
    op.drop_table("bulk_run")
    op.drop_table("saved_bulk_action")
    bind = op.get_bind()
    for enum in _ENUMS:
        enum.drop(bind, checkfirst=True)
