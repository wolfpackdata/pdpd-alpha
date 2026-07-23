"""Source→PDP links, scheduled watches, watch runs, and the notification digest (issue #98).

M8 unit 3. Four tables and two enums:

* ``source_pdp_link`` — which PDPs a source speaks for (unit 2 bound a source to *fields*; a watch
  needs the *page*).
* ``source_watch`` — the fixed presets (monthly / 3-mo / 6-mo) with day + month-set placement, plus
  ``last_content_hash``: change detection's entire state, so an unchanged source re-drafts nothing.
* ``watch_run`` — one row per run, carrying the id of the **one** digest it raised (spec 01 §13).
* ``notification`` — the in-app digest envelope (spec 03 §9), payload machine-readable (D-023).

``job_kind`` already carries ``watch`` from the M0 core schema, so the queue needs no change here.

Revision ID: 0024_source_watch
Revises: 0023_binding_ask_cache
Create Date: 2026-07-23
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0024_source_watch"
down_revision: str | None = "0023_binding_ask_cache"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")

_WATCH_PRESET = sa.Enum("monthly", "quarterly", "semiannual", name="watch_preset")
_WATCH_TRIGGER = sa.Enum("scheduled", "on_demand", name="watch_trigger")
_NOTIFICATION_KIND = sa.Enum("watch_digest", name="notification_kind")


def upgrade() -> None:
    # Each enum is used by exactly one column, so ``create_table`` emits its ``CREATE TYPE`` —
    # pre-creating them here as well would raise ``DuplicateObject`` on a fresh cluster.
    op.create_table(
        "source_pdp_link",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("pdp_id", sa.Uuid(), nullable=False),
        sa.Column("linked_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["source_id"], ["external_source.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["pdp_id"], ["pdp.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["linked_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "source_id", "pdp_id", name="uq_source_pdp_link"),
    )
    op.create_index("ix_source_pdp_link_store_id", "source_pdp_link", ["store_id"])
    op.create_index("ix_source_pdp_link_source_id", "source_pdp_link", ["source_id"])
    op.create_index("ix_source_pdp_link_pdp_id", "source_pdp_link", ["pdp_id"])

    op.create_table(
        "source_watch",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("preset", _WATCH_PRESET, nullable=False),
        sa.Column("day_of_month", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("anchor_month", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("last_content_hash", sa.Text(), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("anchored_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["source_id"], ["external_source.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "source_id", name="uq_source_watch_store_source"),
        sa.CheckConstraint("day_of_month BETWEEN 1 AND 28", name="ck_source_watch_day"),
        sa.CheckConstraint("anchor_month BETWEEN 1 AND 12", name="ck_source_watch_anchor_month"),
    )
    op.create_index("ix_source_watch_store_id", "source_watch", ["store_id"])
    op.create_index("ix_source_watch_source_id", "source_watch", ["source_id"])

    op.create_table(
        "notification",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("kind", _NOTIFICATION_KIND, nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("email_sent", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_notification_store_id", "notification", ["store_id"])

    op.create_table(
        "watch_run",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("watch_id", sa.Uuid(), nullable=True),
        sa.Column("trigger", _WATCH_TRIGGER, nullable=False),
        sa.Column("ran_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("checked", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("detections", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("notification_id", sa.Uuid(), nullable=True),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["watch_id"], ["source_watch.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["notification_id"], ["notification.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_watch_run_store_id", "watch_run", ["store_id"])
    op.create_index("ix_watch_run_watch_id", "watch_run", ["watch_id"])


def downgrade() -> None:
    op.drop_index("ix_watch_run_watch_id", table_name="watch_run")
    op.drop_index("ix_watch_run_store_id", table_name="watch_run")
    op.drop_table("watch_run")
    op.drop_index("ix_notification_store_id", table_name="notification")
    op.drop_table("notification")
    op.drop_index("ix_source_watch_source_id", table_name="source_watch")
    op.drop_index("ix_source_watch_store_id", table_name="source_watch")
    op.drop_table("source_watch")
    op.drop_index("ix_source_pdp_link_pdp_id", table_name="source_pdp_link")
    op.drop_index("ix_source_pdp_link_source_id", table_name="source_pdp_link")
    op.drop_index("ix_source_pdp_link_store_id", table_name="source_pdp_link")
    op.drop_table("source_pdp_link")
    bind = op.get_bind()
    _NOTIFICATION_KIND.drop(bind, checkfirst=True)
    _WATCH_TRIGGER.drop(bind, checkfirst=True)
    _WATCH_PRESET.drop(bind, checkfirst=True)
