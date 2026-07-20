"""Version-store query shape: tags, the one-baseline-ever constraint, and the scale indexes.

M4 unit 2 (ADR 0002, spec 01 §10, spec 03 §3, issue #55). The version store already held the
four fixed invariants; this migration is what makes it *answer questions at catalog scale*:

* **``version_tag``** — Git's tag semantics as a **named pointer** to a version. A tag is
  deliberately *not* a column on ``pdp_version``: that table is append-only and immutable, so a
  movable/deletable label cannot live on it. The pointer moves; the version never does.
* **One baseline per PDP, ever** — a partial unique index on ``(pdp_id) WHERE kind = 'baseline'``.
  Baseline capture is idempotent *structurally*, not merely by an application check: two racing
  first-edits cannot both win.
* **The scale indexes** (spec 02 §4) — nothing on an interactive path may scan the catalog or
  every version in the store. The temporal ("what was live at T") and bulk-run-grouping paths get
  index shapes; the per-PDP history path already had ``(pdp_id, live_from)``.

Revision ID: 0011_version_queries
Revises: 0010_usage_event_triage
Create Date: 2026-07-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0011_version_queries"
down_revision: str | None = "0010_usage_event_triage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")


def upgrade() -> None:
    # --- exactly one baseline per PDP, ever (issue #55) ---------------------------------------
    # The pristine original is captured once and kept forever. Enforced in the database so that
    # concurrent first-edits cannot both insert one: the loser gets a unique violation, reads the
    # winner's row, and capture stays idempotent.
    op.create_index(
        "uq_pdp_version_one_baseline",
        "pdp_version",
        ["pdp_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'baseline'"),
    )

    # --- scale indexes (spec 02 §4: nothing O(catalog) on an interactive path) -----------------
    # "What was live on this page at T": pdp_id equality + a live_from range, with live_until
    # carried in the index so the open/closed test is answered without a heap visit.
    op.create_index(
        "ix_pdp_version_pdp_temporal",
        "pdp_version",
        ["pdp_id", "live_from", "live_until"],
    )
    # "What changed in this bulk run": tenancy-scoped grouping, so a run's pages are found
    # without touching another store's versions.
    op.create_index(
        "ix_pdp_version_store_bulk_run",
        "pdp_version",
        ["store_id", "bulk_run_id"],
        postgresql_where=sa.text("bulk_run_id IS NOT NULL"),
    )

    # --- version_tag: a named pointer to an immutable version ---------------------------------
    op.create_table(
        "version_tag",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("pdp_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["pdp_id"], ["pdp.id"]),
        # A tag cannot outlive the version it names, and a version is never deleted unless it is
        # a draft — in which case the tag goes with it.
        sa.ForeignKeyConstraint(["version_id"], ["pdp_version.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        # Tag names are unique per PDP — "v1" means something different on another page.
        sa.UniqueConstraint("pdp_id", "name", name="uq_version_tag_pdp_name"),
    )
    op.create_index("ix_version_tag_store_id", "version_tag", ["store_id"])
    op.create_index("ix_version_tag_version_id", "version_tag", ["version_id"])


def downgrade() -> None:
    op.drop_index("ix_version_tag_version_id", table_name="version_tag")
    op.drop_index("ix_version_tag_store_id", table_name="version_tag")
    op.drop_table("version_tag")

    op.drop_index("ix_pdp_version_store_bulk_run", table_name="pdp_version")
    op.drop_index("ix_pdp_version_pdp_temporal", table_name="pdp_version")
    op.drop_index("uq_pdp_version_one_baseline", table_name="pdp_version")
