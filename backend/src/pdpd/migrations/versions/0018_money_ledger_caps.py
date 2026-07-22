"""Money: the credit ledger, spend caps, credit purchases — and the sample's measurements.

M6 unit 3 (issue #77, spec 01 §12.4/§12.7/§12.8 + §15, spec 03 §5). Four structural facts land
here, each as a constraint rather than as a rule the application is trusted to follow:

* **The ledger is append-only.** ``credit_ledger_is_append_only`` is a BEFORE UPDATE OR DELETE
  trigger that raises. A balance is the sum of the rows and the rows do not move; a correction is
  an ``adjustment`` row, which is what an audit trail means.
* **Credits never expire.** There is no expiry column and no sweep — the ruled promise (planning
  05 §4) is kept by having nowhere to write an expiry date. ``test_credit_ledger_has_no_expiry``
  asserts the absence, so a future migration that adds one fails the suite loudly.
* **One meter debit per published version.** A partial unique index on ``(store_id, version_id)
  WHERE kind = 'meter_debit'``. The debit is written inside the version's own transaction, so
  "never zero"; this index is "never two", and it holds against a resumed worker, a retried job,
  and two workers racing.
* **Caps are never null and never zero.** NOT NULL + ``> 0`` CHECKs on both columns; removal is
  the recorded ``caps_removed`` flag.

Plus three columns the confidence sample and the cap halt need to state measured facts:
``bulk_page_outcome.diff_magnitude`` (the *largest diffs* stratum's measurement),
``bulk_page_outcome.sample_stratum`` (**why** a page is in the sample), and
``bulk_run.remainder_saved_action_id`` (the saved bulk action a cap halt hands back).

Revision ID: 0018_money_ledger_caps
Revises: 0017_bulk_page_judge_tier
Create Date: 2026-07-21
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0018_money_ledger_caps"
down_revision: str | None = "0017_bulk_page_judge_tier"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")

_CREDIT_LEDGER_KIND = postgresql.ENUM(
    "purchase",
    "allotment",
    "meter_debit",
    "rebate",
    "adjustment",
    name="credit_ledger_kind",
    create_type=False,
)
_CREDIT_PURCHASE_STATUS = postgresql.ENUM(
    "pending", "completed", "cancelled", name="credit_purchase_status", create_type=False
)

#: The append-only guard. Written as a trigger because "append-only" that lives only in a store
#: module is a property of today's callers, not of the data — and the whole point of a ledger is
#: that it is true of every caller, including a psql session at 2am.
_APPEND_ONLY_FN = """
CREATE OR REPLACE FUNCTION credit_ledger_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION
        'credit_ledger is append-only: % is not permitted (append an adjustment row instead)',
        TG_OP;
END;
$$ LANGUAGE plpgsql;
"""


def upgrade() -> None:
    _CREDIT_LEDGER_KIND.create(op.get_bind(), checkfirst=True)
    _CREDIT_PURCHASE_STATUS.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "credit_ledger",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("store.id"),
            nullable=False,
        ),
        sa.Column("entry_micros", sa.BigInteger(), nullable=False),
        sa.Column("kind", _CREDIT_LEDGER_KIND, nullable=False),
        sa.Column("unit_price_micros", sa.BigInteger(), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=True),
        sa.Column(
            "bulk_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("bulk_run.id"),
            nullable=True,
        ),
        sa.Column(
            "version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("pdp_version.id"),
            nullable=True,
        ),
        sa.Column("reference", sa.String(255), nullable=True),
        sa.Column("memo", sa.Text(), nullable=True),
        sa.Column(
            "attributes",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=_NOW),
        sa.CheckConstraint("entry_micros <> 0", name="ck_credit_ledger_nonzero"),
        sa.CheckConstraint(
            "kind <> 'meter_debit' OR (entry_micros < 0 AND version_id IS NOT NULL)",
            name="ck_credit_ledger_meter_debit_shape",
        ),
    )
    op.create_index("ix_credit_ledger_store_id", "credit_ledger", ["store_id"])
    op.create_index("ix_credit_ledger_bulk_run_id", "credit_ledger", ["bulk_run_id"])
    op.create_index(
        "ix_credit_ledger_store_kind_at", "credit_ledger", ["store_id", "kind", "created_at"]
    )
    # THE one-debit-per-published-version index.
    op.create_index(
        "uq_credit_ledger_meter_version",
        "credit_ledger",
        ["store_id", "version_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'meter_debit'"),
    )
    # At most one rebate per run. Nothing writes a ``rebate`` row today (a sampled page is never
    # billed, so there is nothing to give back) — this is a structural guard on the kind, not a
    # record of money that moves.
    op.create_index(
        "uq_credit_ledger_run_rebate",
        "credit_ledger",
        ["bulk_run_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'rebate' AND bulk_run_id IS NOT NULL"),
    )

    op.execute(_APPEND_ONLY_FN)
    op.execute(
        "CREATE TRIGGER credit_ledger_is_append_only "
        "BEFORE UPDATE OR DELETE ON credit_ledger "
        "FOR EACH ROW EXECUTE FUNCTION credit_ledger_append_only();"
    )

    op.create_table(
        "spend_cap",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("store.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("daily_micros", sa.BigInteger(), nullable=False),
        sa.Column("monthly_micros", sa.BigInteger(), nullable=False),
        sa.Column("caps_removed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "removed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("user.id"), nullable=True
        ),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("user.id"), nullable=True
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=_NOW),
        sa.CheckConstraint("daily_micros > 0", name="ck_spend_cap_daily_positive"),
        sa.CheckConstraint("monthly_micros > 0", name="ck_spend_cap_monthly_positive"),
        sa.CheckConstraint(
            "monthly_micros >= daily_micros", name="ck_spend_cap_monthly_not_below_daily"
        ),
        sa.CheckConstraint(
            "caps_removed = false OR removed_at IS NOT NULL",
            name="ck_spend_cap_removal_is_recorded",
        ),
    )

    op.create_table(
        "credit_purchase",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=_UUID_PK),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("store.id"),
            nullable=False,
        ),
        sa.Column(
            "created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("user.id"), nullable=True
        ),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("provider_session_id", sa.String(255), nullable=False),
        sa.Column("provider_event_id", sa.String(255), nullable=True),
        sa.Column("status", _CREDIT_PURCHASE_STATUS, nullable=False),
        sa.Column("amount_micros", sa.BigInteger(), nullable=False),
        sa.Column("credit_micros", sa.BigInteger(), nullable=False),
        sa.Column("live_mode", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "ledger_entry_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("credit_ledger.id"),
            nullable=True,
        ),
        sa.Column("checkout_url", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=_NOW),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "provider", "provider_session_id", name="uq_credit_purchase_provider_session"
        ),
        sa.CheckConstraint("amount_micros > 0", name="ck_credit_purchase_amount_positive"),
        sa.CheckConstraint("credit_micros > 0", name="ck_credit_purchase_credit_positive"),
        sa.CheckConstraint(
            "status <> 'completed' OR (ledger_entry_id IS NOT NULL AND completed_at IS NOT NULL)",
            name="ck_credit_purchase_completed_has_entry",
        ),
    )
    op.create_index("ix_credit_purchase_store_id", "credit_purchase", ["store_id"])
    # The webhook replay guard.
    op.create_index(
        "uq_credit_purchase_provider_event",
        "credit_purchase",
        ["provider", "provider_event_id"],
        unique=True,
        postgresql_where=sa.text("provider_event_id IS NOT NULL"),
    )

    # --- what the sample and the cap halt measure -------------------------------------------
    op.add_column("bulk_page_outcome", sa.Column("sample_stratum", sa.String(64), nullable=True))
    op.add_column("bulk_page_outcome", sa.Column("diff_magnitude", sa.Float(), nullable=True))
    op.add_column(
        "bulk_run",
        sa.Column(
            "remainder_saved_action_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("saved_bulk_action.id"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("bulk_run", "remainder_saved_action_id")
    op.drop_column("bulk_page_outcome", "diff_magnitude")
    op.drop_column("bulk_page_outcome", "sample_stratum")

    op.drop_index("uq_credit_purchase_provider_event", table_name="credit_purchase")
    op.drop_index("ix_credit_purchase_store_id", table_name="credit_purchase")
    op.drop_table("credit_purchase")
    op.drop_table("spend_cap")

    op.execute("DROP TRIGGER IF EXISTS credit_ledger_is_append_only ON credit_ledger;")
    op.execute("DROP FUNCTION IF EXISTS credit_ledger_append_only();")
    op.drop_index("uq_credit_ledger_run_rebate", table_name="credit_ledger")
    op.drop_index("uq_credit_ledger_meter_version", table_name="credit_ledger")
    op.drop_index("ix_credit_ledger_store_kind_at", table_name="credit_ledger")
    op.drop_index("ix_credit_ledger_bulk_run_id", table_name="credit_ledger")
    op.drop_index("ix_credit_ledger_store_id", table_name="credit_ledger")
    op.drop_table("credit_ledger")

    _CREDIT_PURCHASE_STATUS.drop(op.get_bind(), checkfirst=True)
    _CREDIT_LEDGER_KIND.drop(op.get_bind(), checkfirst=True)
