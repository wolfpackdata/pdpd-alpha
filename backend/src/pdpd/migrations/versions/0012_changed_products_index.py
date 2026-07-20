"""The Version Manager list's index: published versions grouped per page, per store.

M4 unit 4 (spec 01 §10, design 04 §D, issue #57). The Version Manager opens on *the list* —
"only products pdpd has changed since account inception" — which is an aggregate over
``pdp_version`` grouped by ``pdp_id`` and filtered to ``kind = 'published'``.

Without a covering index that is a sweep of every version the store has ever written, on the
first screen the merchant sees. Spec 02 §4 forbids exactly that on an interactive path, so the
grouping gets its own shape: ``(store_id, kind, pdp_id, live_from)`` partial to published rows.
Leading with the two equality columns and following with the group key means the planner can walk
the index in group order, and carrying ``live_from`` lets ``min()``/``max()`` come straight off
it — no heap visit per version.

The index is **partial** on purpose. Drafts and baselines are the bulk of the rows on a store
that has read a big catalog and published to a little of it, and none of them can ever appear in
this aggregate; excluding them keeps the index proportional to what pdpd actually changed.

Revision ID: 0012_changed_products_index
Revises: 0011_version_queries
Create Date: 2026-07-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0012_changed_products_index"
down_revision: str | None = "0011_version_queries"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_pdp_version_store_kind_pdp",
        "pdp_version",
        ["store_id", "kind", "pdp_id", "live_from"],
        postgresql_where=sa.text("kind = 'published'"),
    )


def downgrade() -> None:
    op.drop_index("ix_pdp_version_store_kind_pdp", table_name="pdp_version")
