"""tracked_sku (R8 population) and metrics_baseline (the pre-edit KPI t₀).

M5 unit 2 (FR-7, spec 03 §6, summary 01 R8, issue #64). Lands the remaining two metrics tables
beside ``metrics_observation`` (unit 1):

* ``tracked_sku`` — the population pdpd measures, as **temporal membership intervals**. A SKU
  entering opens a row (``until`` NULL); a SKU leaving as its sale window rolls **closes** it
  (``until`` set) — never a delete, never a rewrite of ``reason``/``since``. Entry and exit are
  both a matter of record. A ``pdpd_published`` interval never closes (the R8 always-tracked
  exception). Discipline is enforced at the database layer: only ``until`` may change, once, and a
  row is never deleted — the same append-only shape as ``pdp_version``.

* ``metrics_baseline`` — the pre-edit KPI snapshot captured at first edit, one per PDP ever, and
  **immutable** (a trigger blocks UPDATE and DELETE): the irreplaceable ROI ``t₀`` (FR-7's
  ``% change vs the pre-edit baseline``) can never be silently recomputed or dropped.

The reusable ``pdpd_append_only_block()`` trigger function (installed by the M0 migration) blocks
the fully-forbidden operations; a dedicated ``pdpd_tracked_sku_no_mutate()`` permits the single
``until``-closing update the population reconciler makes.

Revision ID: 0014_tracked_sku_baseline
Revises: 0013_metrics_observation
Create Date: 2026-07-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0014_tracked_sku_baseline"
down_revision: str | None = "0013_metrics_observation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")
_TRACKED_SKU_REASON = postgresql.ENUM(
    "sold_window", "pdpd_published", name="tracked_sku_reason", create_type=False
)

# tracked_sku: the only permitted UPDATE closes a NULL ``until`` exactly once; every other column
# is immutable. Same shape as ``pdpd_pdp_version_no_mutate`` — an entry/exit record cannot be
# silently rewritten (issue #64), only closed.
_TRACKED_SKU_NO_MUTATE = """
CREATE OR REPLACE FUNCTION pdpd_tracked_sku_no_mutate() RETURNS trigger AS $$
BEGIN
    IF OLD.until IS NOT NULL THEN
        RAISE EXCEPTION 'tracked_sku is append-only: until is already closed (row %)',
            OLD.id USING ERRCODE = 'raise_exception';
    END IF;
    IF NEW.until IS NULL THEN
        RAISE EXCEPTION 'tracked_sku is append-only: the only permitted update is closing '
            'until (row %)', OLD.id USING ERRCODE = 'raise_exception';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id
        OR NEW.store_id IS DISTINCT FROM OLD.store_id
        OR NEW.pdp_id IS DISTINCT FROM OLD.pdp_id
        OR NEW.reason IS DISTINCT FROM OLD.reason
        OR NEW.since IS DISTINCT FROM OLD.since
        OR NEW.created_at IS DISTINCT FROM OLD.created_at
    THEN
        RAISE EXCEPTION 'tracked_sku is append-only: only until may change (row %)',
            OLD.id USING ERRCODE = 'raise_exception';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


def upgrade() -> None:
    bind = op.get_bind()
    _TRACKED_SKU_REASON.create(bind, checkfirst=True)

    # --- tracked_sku -------------------------------------------------------------------------
    op.create_table(
        "tracked_sku",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("pdp_id", sa.Uuid(), nullable=False),
        sa.Column("reason", _TRACKED_SKU_REASON, nullable=False),
        sa.Column("since", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["pdp_id"], ["pdp.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tracked_sku_store_id", "tracked_sku", ["store_id"])
    op.create_index("ix_tracked_sku_pdp_id", "tracked_sku", ["pdp_id"])
    # At most one open interval per PDP — idempotent refreshes and racing publishes cannot both
    # open a second membership; the current-population lookup rides this partial index too.
    op.create_index(
        "uq_tracked_sku_one_open",
        "tracked_sku",
        ["store_id", "pdp_id"],
        unique=True,
        postgresql_where=sa.text("until IS NULL"),
    )
    # Per-PDP membership history — every interval, the entry/exit record.
    op.create_index("ix_tracked_sku_pdp_since", "tracked_sku", ["store_id", "pdp_id", "since"])

    # --- metrics_baseline --------------------------------------------------------------------
    op.create_table(
        "metrics_baseline",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("pdp_id", sa.Uuid(), nullable=False),
        sa.Column("sku", sa.String(length=255), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column(
            "snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "supplied_kpis",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["pdp_id"], ["pdp.id"]),
        sa.PrimaryKeyConstraint("id"),
        # One baseline per PDP, ever — the irreplaceable-t₀ guarantee, enforced by the database.
        sa.UniqueConstraint("pdp_id", name="uq_metrics_baseline_one_per_pdp"),
    )
    op.create_index("ix_metrics_baseline_store_id", "metrics_baseline", ["store_id"])

    # --- append-only / immutability triggers -------------------------------------------------
    op.execute(_TRACKED_SKU_NO_MUTATE)
    # tracked_sku: only ``until`` may change (once); a membership interval is never deleted.
    op.execute(
        "CREATE TRIGGER trg_tracked_sku_no_mutate BEFORE UPDATE ON tracked_sku "
        "FOR EACH ROW EXECUTE FUNCTION pdpd_tracked_sku_no_mutate();"
    )
    op.execute(
        "CREATE TRIGGER trg_tracked_sku_no_delete BEFORE DELETE ON tracked_sku "
        "FOR EACH ROW EXECUTE FUNCTION pdpd_append_only_block();"
    )
    # metrics_baseline: fully immutable — the irreplaceable t₀ is never recomputed or dropped.
    op.execute(
        "CREATE TRIGGER trg_metrics_baseline_no_update BEFORE UPDATE ON metrics_baseline "
        "FOR EACH ROW EXECUTE FUNCTION pdpd_append_only_block();"
    )
    op.execute(
        "CREATE TRIGGER trg_metrics_baseline_no_delete BEFORE DELETE ON metrics_baseline "
        "FOR EACH ROW EXECUTE FUNCTION pdpd_append_only_block();"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_metrics_baseline_no_delete ON metrics_baseline;")
    op.execute("DROP TRIGGER IF EXISTS trg_metrics_baseline_no_update ON metrics_baseline;")
    op.execute("DROP TRIGGER IF EXISTS trg_tracked_sku_no_delete ON tracked_sku;")
    op.execute("DROP TRIGGER IF EXISTS trg_tracked_sku_no_mutate ON tracked_sku;")
    op.execute("DROP FUNCTION IF EXISTS pdpd_tracked_sku_no_mutate();")

    op.drop_index("ix_metrics_baseline_store_id", table_name="metrics_baseline")
    op.drop_table("metrics_baseline")

    op.drop_index("ix_tracked_sku_pdp_since", table_name="tracked_sku")
    op.drop_index("uq_tracked_sku_one_open", table_name="tracked_sku")
    op.drop_index("ix_tracked_sku_pdp_id", table_name="tracked_sku")
    op.drop_index("ix_tracked_sku_store_id", table_name="tracked_sku")
    op.drop_table("tracked_sku")

    _TRACKED_SKU_REASON.drop(op.get_bind(), checkfirst=True)
