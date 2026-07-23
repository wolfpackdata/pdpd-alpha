"""One monthly usage rebate per store per month — the rebate writer's idempotency anchor.

M7 unit 3 (issue #89, spec 01 §15). Unit 3 is the first code to write a ``rebate`` row: the
monthly usage rebate paid in credits. It is **store-scoped, not run-scoped**, so migration 0018's
``uq_credit_ledger_run_rebate`` (partial unique on ``bulk_run_id`` where ``bulk_run_id IS NOT
NULL``) does not guard it — that index only sees run rebates.

This adds ``uq_credit_ledger_store_month_rebate``: a partial unique index on ``(store_id,
reference)`` for ``kind = 'rebate' AND bulk_run_id IS NULL AND reference IS NOT NULL``. The rebate
writer puts the awarded month in ``reference`` (``usage-rebate:YYYY-MM``), so a re-run of the award
job, or two workers racing the same month close, credits the ledger **exactly once** — the second
insert fails at the database, not merely in the application. The invariant is the same *never zero,
never two* the meter debit carries, moved to the rebate.

No column, table, trigger or row is touched: one partial index against ``credit_ledger``.

Revision ID: 0020_monthly_rebate_idempotency
Revises: 0019_store_tier
Create Date: 2026-07-22
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0020_monthly_rebate_idempotency"
down_revision: str | None = "0019_store_tier"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEX = "uq_credit_ledger_store_month_rebate"
_PREDICATE = "kind = 'rebate' AND bulk_run_id IS NULL AND reference IS NOT NULL"


def upgrade() -> None:
    op.create_index(
        _INDEX,
        "credit_ledger",
        ["store_id", "reference"],
        unique=True,
        postgresql_where=sa.text(_PREDICATE),
    )


def downgrade() -> None:
    op.drop_index(_INDEX, table_name="credit_ledger")
