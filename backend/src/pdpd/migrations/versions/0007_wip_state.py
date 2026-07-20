"""The WIP PDP editing session: ``wip_state``.

M2 unit 2 (spec 01 §4, spec 02 §3, spec 03 §3, issue #33). One **WIP PDP** per editing session
— *ephemeral by design*, it **never enters version history** (that is what ``pdp_version`` is
for). Each NL turn overwrites the current body with an easy undo; keeping a direction is an
explicit save-as-draft fork into a ``pdp_version`` row.

Shape (spec 03 §3):

* **``current_fields``** — the current WIP body (the mapped-field payloads; the description is
  the load-bearing one the editing agent rewrites).
* **``undo_stack``** — the server-side undo stack, **last N turns** (accepted assumption, spec 02
  §3); the service caps it. Client-side undo mirrors it; this is the durable half.
* **``loaded_version_id``** — the pristine/live ``pdp_version`` the session loaded from.
* **``loaded_css_template_id``** — the session's **one** loaded stylesheet (spec 01 §4: exactly
  one CSS per session); recording it here is what makes "one CSS per session" a stored fact.
* **``expires_at``** — the **3-day abandoned lifetime** (spec 01 §4.3); slid forward on each turn,
  a sweep (later unit) reclaims WIPs past it. Nothing here is ever promoted to a version by age.

One WIP per ``(store, pdp, user)`` — a session is a user editing one PDP — enforced by a unique
constraint (a re-load of the same PDP resumes the same WIP).

Revision ID: 0007_wip_state
Revises: 0006_context_memory
Create Date: 2026-07-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0007_wip_state"
down_revision: str | None = "0006_context_memory"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")
# The 3-day abandoned lifetime (spec 01 §4.3) as a server default; the service slides it forward.
_ABANDON_AFTER = sa.text("now() + interval '3 days'")


def upgrade() -> None:
    op.create_table(
        "wip_state",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("pdp_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        # The current WIP body — mapped-field payloads (description is the load-bearing one).
        sa.Column(
            "current_fields",
            sa.dialects.postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        # The server-side undo stack (last N turns; the service caps it). Newest last.
        sa.Column(
            "undo_stack",
            sa.dialects.postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("loaded_version_id", sa.Uuid(), nullable=True),
        sa.Column("loaded_css_template_id", sa.Uuid(), nullable=True),
        # How many turns have been applied to this WIP (monotonic; distinct from undo depth).
        sa.Column("turn_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        # The 3-day abandoned horizon — slid forward on each turn.
        sa.Column(
            "expires_at", sa.DateTime(timezone=True), server_default=_ABANDON_AFTER, nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["pdp_id"], ["pdp.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["loaded_version_id"], ["pdp_version.id"]),
        sa.ForeignKeyConstraint(["loaded_css_template_id"], ["css_template.id"]),
        sa.PrimaryKeyConstraint("id"),
        # One WIP per session — a re-load of the same PDP resumes it, never duplicates.
        sa.UniqueConstraint("store_id", "pdp_id", "user_id", name="uq_wip_state_session"),
    )
    op.create_index("ix_wip_state_store_id", "wip_state", ["store_id"])
    op.create_index("ix_wip_state_pdp_id", "wip_state", ["pdp_id"])
    # The sweep's scan key — reclaim WIPs past their abandoned horizon.
    op.create_index("ix_wip_state_expires_at", "wip_state", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_wip_state_expires_at", table_name="wip_state")
    op.drop_index("ix_wip_state_pdp_id", table_name="wip_state")
    op.drop_index("ix_wip_state_store_id", table_name="wip_state")
    op.drop_table("wip_state")
