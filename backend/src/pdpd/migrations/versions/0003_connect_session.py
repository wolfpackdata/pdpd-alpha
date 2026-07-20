"""Connect wizard: the resumable store-connect session (spec 01 §1, spec 06 §2).

Adds ``connect_session`` — the in-flight state of a user's blocking connect wizard, so a
denied OAuth, a downed platform, or a refused identity check can be resumed where it stalled
(spec 01 §1 failure modes). The durable record of a *successful* connection stays the
``store`` + ``store_connection`` rows; this table holds only the pre-success, per-user wizard
state (one active wizard per user — a unique ``user_id``).

Revision ID: 0003_connect_session
Revises: 0002_auth_session
Create Date: 2026-07-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0003_connect_session"
down_revision: str | None = "0002_auth_session"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The platform enum already exists (created by the M0 core migration); reference, never recreate.
PLATFORM = postgresql.ENUM(
    "shopify", "bigcommerce", "woocommerce", name="platform", create_type=False
)
CONNECT_STATUS = postgresql.ENUM(
    "pending",
    "oauth_denied",
    "identity_failed",
    "connected",
    name="connect_status",
    create_type=False,
)

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")


def upgrade() -> None:
    bind = op.get_bind()
    CONNECT_STATUS.create(bind, checkfirst=True)

    op.create_table(
        "connect_session",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("platform", PLATFORM, nullable=False),
        sa.Column("status", CONNECT_STATUS, server_default=sa.text("'pending'"), nullable=False),
        sa.Column("shop_domain", sa.String(length=2048), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("store_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", name="uq_connect_session_user"),
    )


def downgrade() -> None:
    op.drop_table("connect_session")
    bind = op.get_bind()
    CONNECT_STATUS.drop(bind, checkfirst=True)
