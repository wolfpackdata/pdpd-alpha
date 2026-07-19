"""M0 core schema: identity/tenancy, catalog/PDP, the append-only version store, jobs, audit.

Creates the M0 core tables (spec 03) and installs the ADR 0002 append-only guarantees at the
**database** layer via triggers:

* ``pdp_version`` — UPDATE is forbidden except closing a NULL ``live_until`` exactly once;
  DELETE is forbidden for ``baseline`` / ``published`` rows and allowed for ``draft`` rows.
* ``audit_log`` — UPDATE and DELETE are both forbidden.

M1+ tables are added by later migrations.

Revision ID: 0001_m0_core
Revises:
Create Date: 2026-07-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0001_m0_core"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# --- enum types (created explicitly so downgrade can drop them) -------------------------
PLATFORM = postgresql.ENUM(
    "shopify", "bigcommerce", "woocommerce", name="platform", create_type=False
)
STORE_USER_ROLE = postgresql.ENUM("admin", "regular", name="store_user_role", create_type=False)
CONNECTION_SCOPE = postgresql.ENUM("read", "write", name="connection_scope", create_type=False)
CONNECTION_STATUS = postgresql.ENUM(
    "active", "revoked", "failed", name="connection_status", create_type=False
)
PDP_FIELD = postgresql.ENUM(
    "description",
    "bullets",
    "seo_description",
    "tags",
    "media",
    "title_readonly",
    name="pdp_field",
    create_type=False,
)
PDP_VERSION_KIND = postgresql.ENUM(
    "baseline", "published", "draft", name="pdp_version_kind", create_type=False
)
PDP_VERSION_PROVENANCE = postgresql.ENUM(
    "pdpd_push", "verified_paste", "revert_of", name="pdp_version_provenance", create_type=False
)
JOB_KIND = postgresql.ENUM(
    "ingest", "bulk", "watch", "metrics", "digest", name="job_kind", create_type=False
)
JOB_STATE = postgresql.ENUM(
    "pending", "running", "paused", "succeeded", "failed", name="job_state", create_type=False
)

_ALL_ENUMS = (
    PLATFORM,
    STORE_USER_ROLE,
    CONNECTION_SCOPE,
    CONNECTION_STATUS,
    PDP_FIELD,
    PDP_VERSION_KIND,
    PDP_VERSION_PROVENANCE,
    JOB_KIND,
    JOB_STATE,
)

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")


# --- append-only enforcement: trigger function bodies ----------------------------------
# pdp_version: the only permitted UPDATE is closing a NULL live_until exactly once; every
# other column must be identical between OLD and NEW.
_PDP_VERSION_NO_MUTATE = """
CREATE OR REPLACE FUNCTION pdpd_pdp_version_no_mutate() RETURNS trigger AS $$
BEGIN
    IF OLD.live_until IS NOT NULL THEN
        RAISE EXCEPTION 'pdp_version is append-only: live_until is already closed (row %)',
            OLD.id USING ERRCODE = 'raise_exception';
    END IF;
    IF NEW.live_until IS NULL THEN
        RAISE EXCEPTION 'pdp_version is append-only: the only permitted update is closing '
            'live_until (row %)', OLD.id USING ERRCODE = 'raise_exception';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id
        OR NEW.store_id IS DISTINCT FROM OLD.store_id
        OR NEW.pdp_id IS DISTINCT FROM OLD.pdp_id
        OR NEW.content_hash IS DISTINCT FROM OLD.content_hash
        OR NEW.fields IS DISTINCT FROM OLD.fields
        OR NEW.body_blob_ref IS DISTINCT FROM OLD.body_blob_ref
        OR NEW.kind IS DISTINCT FROM OLD.kind
        OR NEW.provenance IS DISTINCT FROM OLD.provenance
        OR NEW.revert_of_version_id IS DISTINCT FROM OLD.revert_of_version_id
        OR NEW.live_from IS DISTINCT FROM OLD.live_from
        OR NEW.bulk_run_id IS DISTINCT FROM OLD.bulk_run_id
        OR NEW.created_by IS DISTINCT FROM OLD.created_by
        OR NEW.judge_report_ref IS DISTINCT FROM OLD.judge_report_ref
        OR NEW.diff_ref IS DISTINCT FROM OLD.diff_ref
        OR NEW.created_at IS DISTINCT FROM OLD.created_at
    THEN
        RAISE EXCEPTION 'pdp_version is append-only: only live_until may change (row %)',
            OLD.id USING ERRCODE = 'raise_exception';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

# pdp_version: baseline and published rows are permanent; draft rows are deletable.
_PDP_VERSION_NO_DELETE = """
CREATE OR REPLACE FUNCTION pdpd_pdp_version_no_delete() RETURNS trigger AS $$
BEGIN
    IF OLD.kind IN ('baseline', 'published') THEN
        RAISE EXCEPTION 'pdp_version of kind % cannot be deleted (row %)', OLD.kind, OLD.id
            USING ERRCODE = 'raise_exception';
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;
"""

# audit_log: fully append-only — no UPDATE, no DELETE.
_APPEND_ONLY_BLOCK = """
CREATE OR REPLACE FUNCTION pdpd_append_only_block() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: % is forbidden', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'raise_exception';
END;
$$ LANGUAGE plpgsql;
"""


def upgrade() -> None:
    bind = op.get_bind()
    for enum in _ALL_ENUMS:
        enum.create(bind, checkfirst=True)

    # --- identity & tenancy (spec 03 §1) ------------------------------------------------
    op.create_table(
        "account",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("stripe_customer_ref", sa.String(length=255), nullable=True),
        sa.Column("trial_used", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "user",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=True),
        sa.Column("google_oidc_subject", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.CheckConstraint(
            "password_hash IS NOT NULL OR google_oidc_subject IS NOT NULL",
            name="ck_user_has_auth",
        ),
        sa.ForeignKeyConstraint(["account_id"], ["account.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email"),
        sa.UniqueConstraint("google_oidc_subject"),
    )
    op.create_index("ix_user_account_id", "user", ["account_id"])

    op.create_table(
        "store",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("platform", PLATFORM, nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("public_base_url", sa.String(length=2048), nullable=True),
        sa.Column("tier", sa.String(length=64), nullable=True),
        sa.Column("trial_ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tier_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "settings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["account.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_store_account_id", "store", ["account_id"])

    op.create_table(
        "store_user",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", STORE_USER_ROLE, nullable=False),
        sa.Column("metrics_visibility", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "user_id", name="uq_store_user_store_user"),
    )
    op.create_index("ix_store_user_store_id", "store_user", ["store_id"])
    op.create_index("ix_store_user_user_id", "store_user", ["user_id"])

    op.create_table(
        "store_connection",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("scope", CONNECTION_SCOPE, nullable=False),
        sa.Column("platform_identity_email", sa.String(length=320), nullable=False),
        sa.Column("token_ref", sa.String(length=255), nullable=False),
        sa.Column("granted_by", sa.Uuid(), nullable=True),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", CONNECTION_STATUS, server_default=sa.text("'active'"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["granted_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "scope", name="uq_store_connection_store_scope"),
    )
    op.create_index("ix_store_connection_store_id", "store_connection", ["store_id"])

    # --- catalog & PDP identity (spec 03 §2) --------------------------------------------
    op.create_table(
        "pdp",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("platform_product_id", sa.String(length=255), nullable=False),
        sa.Column("platform_variant_id", sa.String(length=255), nullable=True),
        sa.Column("sku", sa.String(length=255), nullable=True),
        sa.Column("upc", sa.String(length=255), nullable=True),
        sa.Column("parent_id", sa.String(length=255), nullable=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("url", sa.String(length=2048), nullable=True),
        sa.Column("template_ref", sa.String(length=255), nullable=True),
        sa.Column("tracked", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_pdp_store_id", "pdp", ["store_id"])
    op.create_index("ix_pdp_store_platform_product", "pdp", ["store_id", "platform_product_id"])
    op.create_index("ix_pdp_store_sku", "pdp", ["store_id", "sku"])
    op.create_index("ix_pdp_store_upc", "pdp", ["store_id", "upc"])
    op.create_index("ix_pdp_store_parent", "pdp", ["store_id", "parent_id"])
    op.create_index("ix_pdp_store_url", "pdp", ["store_id", "url"])

    op.create_table(
        "field_mapping",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("pdp_field", PDP_FIELD, nullable=False),
        sa.Column("platform_address", sa.String(length=512), nullable=False),
        sa.Column("mapped_by", sa.Uuid(), nullable=True),
        sa.Column("mapped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["mapped_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "pdp_field", name="uq_field_mapping_store_field"),
    )
    op.create_index("ix_field_mapping_store_id", "field_mapping", ["store_id"])

    # --- the append-only version store (spec 03 §3, ADR 0002) ---------------------------
    op.create_table(
        "pdp_version",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("pdp_id", sa.Uuid(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "fields",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("body_blob_ref", sa.String(length=128), nullable=True),
        sa.Column("kind", PDP_VERSION_KIND, nullable=False),
        sa.Column("provenance", PDP_VERSION_PROVENANCE, nullable=False),
        sa.Column("revert_of_version_id", sa.Uuid(), nullable=True),
        sa.Column("live_from", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("live_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("bulk_run_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("judge_report_ref", sa.Uuid(), nullable=True),
        sa.Column("diff_ref", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["pdp_id"], ["pdp.id"]),
        sa.ForeignKeyConstraint(["revert_of_version_id"], ["pdp_version.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_pdp_version_store_id", "pdp_version", ["store_id"])
    op.create_index("ix_pdp_version_pdp_id", "pdp_version", ["pdp_id"])
    op.create_index("ix_pdp_version_bulk_run_id", "pdp_version", ["bulk_run_id"])
    op.create_index("ix_pdp_version_pdp_live_from", "pdp_version", ["pdp_id", "live_from"])
    op.create_index("ix_pdp_version_content_hash", "pdp_version", ["content_hash"])

    # --- jobs (spec 03 §9) --------------------------------------------------------------
    op.create_table(
        "job",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("kind", JOB_KIND, nullable=False),
        sa.Column("state", JOB_STATE, server_default=sa.text("'pending'"), nullable=False),
        sa.Column(
            "progress",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("item_cursor", sa.String(length=255), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_job_store_id", "job", ["store_id"])
    op.create_index("ix_job_state_kind", "job", ["state", "kind"])

    # --- audit log (spec 03 §9, spec 08 §4) ---------------------------------------------
    op.create_table(
        "audit_log",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=255), nullable=False),
        sa.Column("subject_type", sa.String(length=64), nullable=True),
        sa.Column("subject_id", sa.String(length=255), nullable=True),
        sa.Column("prompt_text", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_log_store_id", "audit_log", ["store_id"])
    op.create_index("ix_audit_log_store_created", "audit_log", ["store_id", "created_at"])

    # --- append-only enforcement at the database layer (ADR 0002) -----------------------
    op.execute(_PDP_VERSION_NO_MUTATE)
    op.execute(_PDP_VERSION_NO_DELETE)
    op.execute(_APPEND_ONLY_BLOCK)

    op.execute(
        "CREATE TRIGGER trg_pdp_version_no_mutate BEFORE UPDATE ON pdp_version "
        "FOR EACH ROW EXECUTE FUNCTION pdpd_pdp_version_no_mutate();"
    )
    op.execute(
        "CREATE TRIGGER trg_pdp_version_no_delete BEFORE DELETE ON pdp_version "
        "FOR EACH ROW EXECUTE FUNCTION pdpd_pdp_version_no_delete();"
    )
    op.execute(
        "CREATE TRIGGER trg_audit_log_no_update BEFORE UPDATE ON audit_log "
        "FOR EACH ROW EXECUTE FUNCTION pdpd_append_only_block();"
    )
    op.execute(
        "CREATE TRIGGER trg_audit_log_no_delete BEFORE DELETE ON audit_log "
        "FOR EACH ROW EXECUTE FUNCTION pdpd_append_only_block();"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_log_no_delete ON audit_log;")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_log_no_update ON audit_log;")
    op.execute("DROP TRIGGER IF EXISTS trg_pdp_version_no_delete ON pdp_version;")
    op.execute("DROP TRIGGER IF EXISTS trg_pdp_version_no_mutate ON pdp_version;")
    op.execute("DROP FUNCTION IF EXISTS pdpd_append_only_block();")
    op.execute("DROP FUNCTION IF EXISTS pdpd_pdp_version_no_delete();")
    op.execute("DROP FUNCTION IF EXISTS pdpd_pdp_version_no_mutate();")

    op.drop_table("audit_log")
    op.drop_table("job")
    op.drop_table("pdp_version")
    op.drop_table("field_mapping")
    op.drop_table("pdp")
    op.drop_table("store_connection")
    op.drop_table("store_user")
    op.drop_table("store")
    op.drop_table("user")
    op.drop_table("account")

    bind = op.get_bind()
    for enum in reversed(_ALL_ENUMS):
        enum.drop(bind, checkfirst=True)
