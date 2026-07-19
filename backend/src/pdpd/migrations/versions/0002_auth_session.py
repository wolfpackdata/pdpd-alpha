"""Auth: the server-side session table (spec 06 §1, spec 08 §1).

Adds ``session`` — the Postgres-backed session store the app-auth layer reads on every
authenticated request. The cookie carries an opaque token; the row keeps only its SHA-256
hash (``token_hash``, unique). ``expires_at`` is the rolling 30-day horizon.

Revision ID: 0002_auth_session
Revises: 0001_m0_core
Create Date: 2026-07-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0002_auth_session"
down_revision: str | None = "0001_m0_core"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SESSION_SCOPE = postgresql.ENUM("desktop", "mobile", name="session_scope", create_type=False)

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")


def upgrade() -> None:
    bind = op.get_bind()
    SESSION_SCOPE.create(bind, checkfirst=True)

    op.create_table(
        "session",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("csrf_token", sa.String(length=64), nullable=False),
        sa.Column("scope", SESSION_SCOPE, server_default=sa.text("'desktop'"), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_session_token_hash"),
    )
    op.create_index("ix_session_user_id", "session", ["user_id"])
    op.create_index("ix_session_expires_at", "session", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_session_expires_at", table_name="session")
    op.drop_index("ix_session_user_id", table_name="session")
    op.drop_table("session")

    bind = op.get_bind()
    SESSION_SCOPE.drop(bind, checkfirst=True)
