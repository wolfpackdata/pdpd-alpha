"""Every store has a tier, and it is one pdpd knows.

M7 unit 1 (issue #87, spec 01 §19, spec 03 §1). M0 landed ``store.tier`` as a nullable free-text
column with an explicit note that the tier catalog was later work. This is that work, and it makes
three facts structural rather than conventional:

* **``store.tier`` is NOT NULL, defaulting to ``'free'``.** A store with no tier is a store whose
  entitlements every caller has to guess at, and every guess is a place to guess wrong. Existing
  rows backfill to ``'free'`` — the tier a store has if nobody has said otherwise, and the safe
  direction: the backfill can only ever remove abilities from a store that was never sold any.

* **``ck_store_tier_known`` pins the value to the catalog** (``free`` / ``trial`` / ``tier_1`` /
  ``tier_2`` / ``tier_3`` — :data:`pdpd.entitlements.catalog.KNOWN_TIERS`). The entitlement
  authority resolves an unknown tier *down* to free, which is safe but silent; the CHECK makes it
  loud, at the write, where the typo actually is. A new tier is a migration, deliberately: adding
  one should be a decision with a diff, not a string someone put in a settings form.

* **``ck_store_trial_has_end`` — a trial always has an end date.** ``tier = 'trial'`` with a NULL
  ``trial_ends_at`` would be an unbounded free tier 3, i.e. the one shape of this table that gives
  away the product. The authority also treats a missing end date as expired, so the two agree; the
  CHECK is what stops the row existing at all.

Nothing here deletes, renames or moves a row: the migration is one backfill and three DDL
statements against ``store``.

Revision ID: 0019_store_tier
Revises: 0018_money_ledger_caps
Create Date: 2026-07-22
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0019_store_tier"
down_revision: str | None = "0018_money_ledger_caps"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Kept in step with :data:`pdpd.entitlements.catalog.KNOWN_TIERS`; a unit test asserts they match,
#: so the constraint cannot drift away from the code that resolves against it.
_KNOWN_TIERS = ("free", "trial", "tier_1", "tier_2", "tier_3")

_TIER_LIST = ", ".join(f"'{t}'" for t in _KNOWN_TIERS)


def upgrade() -> None:
    # Backfill first: NULL is "M0 did not know yet", and free is what that means now. Anything the
    # column already holds that is *not* in the catalog is also brought to free rather than left to
    # fail the CHECK — a pre-catalog string was never an entitlement, so this grants nothing.
    op.execute(f"UPDATE store SET tier = 'free' WHERE tier IS NULL OR tier NOT IN ({_TIER_LIST});")
    op.alter_column(
        "store",
        "tier",
        existing_type=sa.String(length=64),
        nullable=False,
        server_default=sa.text("'free'"),
    )
    op.create_check_constraint("ck_store_tier_known", "store", f"tier IN ({_TIER_LIST})")
    op.create_check_constraint(
        "ck_store_trial_has_end", "store", "tier <> 'trial' OR trial_ends_at IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_constraint("ck_store_trial_has_end", "store", type_="check")
    op.drop_constraint("ck_store_tier_known", "store", type_="check")
    op.alter_column(
        "store",
        "tier",
        existing_type=sa.String(length=64),
        nullable=True,
        server_default=None,
    )
