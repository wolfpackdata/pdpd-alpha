"""Identity & tenancy models (spec 03 §1).

The store — never the account — is the tenant boundary (ADR 0002): every store-scoped table
below carries ``store_id``. The account is the thin layer that exists only for store
switching; users log in to pdpd, but every role lives on a ``store_user`` seat.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk

PLATFORM = sa.Enum("shopify", "bigcommerce", "woocommerce", name="platform")
STORE_USER_ROLE = sa.Enum("admin", "regular", name="store_user_role")
CONNECTION_SCOPE = sa.Enum("read", "write", name="connection_scope")
CONNECTION_STATUS = sa.Enum("active", "revoked", "failed", name="connection_status")


class Account(Base):
    """The thin identity layer — exists for store switching only (spec 03 §1, B1)."""

    __tablename__ = "account"

    id: Mapped[uuid.UUID] = uuid_pk()
    # Stripe customer per account (subscription per store) — accepted default, spec 03 §1.
    stripe_customer_ref: Mapped[str | None] = mapped_column(sa.String(255))
    # Once-ever trial flag; a trial is consumed at the account level.
    trial_used: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.false())
    created_at: Mapped[dt.datetime] = created_at()


class User(Base):
    """A pdpd login (spec 03 §1, B2). No global roles — roles are per store."""

    __tablename__ = "user"

    id: Mapped[uuid.UUID] = uuid_pk()
    account_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("account.id"), nullable=False, index=True
    )
    email: Mapped[str] = mapped_column(sa.String(320), nullable=False, unique=True)
    # Exactly one auth is required (argon2 hash | Google OIDC subject) — see CHECK below.
    password_hash: Mapped[str | None] = mapped_column(sa.Text)
    google_oidc_subject: Mapped[str | None] = mapped_column(sa.String(255), unique=True)
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.CheckConstraint(
            "password_hash IS NOT NULL OR google_oidc_subject IS NOT NULL",
            name="ck_user_has_auth",
        ),
    )


class Store(Base):
    """The tenant (spec 03 §1). Tier, seats, caps, settings all hang here (B1)."""

    __tablename__ = "store"

    id: Mapped[uuid.UUID] = uuid_pk()
    account_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("account.id"), nullable=False, index=True
    )
    platform: Mapped[str] = mapped_column(PLATFORM, nullable=False)
    name: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    public_base_url: Mapped[str | None] = mapped_column(sa.String(2048))
    # The tier — on the STORE, never the account (spec 01 §19): two stores under one account may
    # sit on different tiers at once. NOT NULL defaulting to 'free' and CHECK-constrained to the
    # catalog since migration 0019, so "what may this store do" is never a guess; what each value
    # entitles is :mod:`pdpd.entitlements.catalog`, and only that module.
    tier: Mapped[str] = mapped_column(
        sa.String(64), nullable=False, server_default=sa.text("'free'")
    )
    trial_ends_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))
    tier_started_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))
    settings: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.CheckConstraint(
            "tier IN ('free', 'trial', 'tier_1', 'tier_2', 'tier_3')", name="ck_store_tier_known"
        ),
        # A trial without an end date is an unbounded tier 3 (migration 0019).
        sa.CheckConstraint(
            "tier <> 'trial' OR trial_ends_at IS NOT NULL", name="ck_store_trial_has_end"
        ),
    )


class StoreUser(Base):
    """The seat (spec 03 §1). Seat-band enforcement counts these per store."""

    __tablename__ = "store_user"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("user.id"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(STORE_USER_ROLE, nullable=False)
    metrics_visibility: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.false()
    )
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (sa.UniqueConstraint("store_id", "user_id", name="uq_store_user_store_user"),)


class StoreConnection(Base):
    """A platform connection (spec 03 §1, spec 08 §1).

    Two rows max per store — a mandatory ``read`` (the plagiarism gate) and a separately
    consented ``write`` — enforced by the ``(store_id, scope)`` unique constraint. The
    platform token is never inlined: ``token_ref`` points into the secrets seam.
    """

    __tablename__ = "store_connection"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    scope: Mapped[str] = mapped_column(CONNECTION_SCOPE, nullable=False)
    # The store-account email this connection authenticated as (spec 08 §1).
    platform_identity_email: Mapped[str] = mapped_column(sa.String(320), nullable=False)
    # Pointer into the secrets seam (Key Vault / data-dir keyring) — never the token itself.
    token_ref: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    granted_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"))
    granted_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))
    status: Mapped[str] = mapped_column(
        CONNECTION_STATUS, nullable=False, server_default=sa.text("'active'")
    )
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.UniqueConstraint("store_id", "scope", name="uq_store_connection_store_scope"),
    )
