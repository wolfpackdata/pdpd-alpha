"""Per-page judge tier on ``bulk_page_outcome`` — the run's escalation accounting.

M6 unit 2 (issue #76, spec 01 §12.6 + spec 10). The tier-2 escalation rate is the milestone's
economic claim (D2: ≥95% of pages settle at tier 1), and a claim that expensive has to be read off
per-page data rather than off a counter. ``judge_tier`` records which tier each page's judge pass
actually reached; NULL means the judge never ran on that page (it was bucketed before it, or it
failed earlier), which is what keeps the rate's denominator "pages pdpd judged" instead of "pages
pdpd walked".

Revision ID: 0017_bulk_page_judge_tier
Revises: 0016_bulk_setup
Create Date: 2026-07-21
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0017_bulk_page_judge_tier"
down_revision: str | None = "0016_bulk_setup"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("bulk_page_outcome", sa.Column("judge_tier", sa.SmallInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("bulk_page_outcome", "judge_tier")
