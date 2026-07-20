"""Media backend + the lifetime-sweep job kind.

M2 unit 3 (spec 01 §4.3/§5, spec 03 §3, issue #34). Adds the one M2 media table and the
queue kind the draft/WIP lifetime sweeps run under:

* **``media_item``** (spec 03 §3) — pdpd-added product media, content-addressed through the
  **blob seam** (image bytes) or a ``youtube_link`` url. Hard-constraint-#4 territory, enforced
  at the **database** layer, not merely in application code:

  - ``added_by_pdpd`` — the provenance flag, ``true`` from day one for every pdpd upload.
  - **Never primary for pdpd-added** — a ``CHECK`` forbids a placed pdpd item at position 0
    (the frozen primary slot); a placed item is ``position >= 1``, an unplaced "store for
    later" asset is ``position IS NULL``.
  - **Kind payload integrity** — an ``image`` carries a ``blob_ref`` (and no url); a
    ``youtube_link`` carries a ``youtube_url`` (and no blob).
  - **Draft-media lifetime follows its draft** — ``draft_version_id`` references the owning
    draft ``pdp_version`` **``ON DELETE CASCADE``**, so discarding (or sweeping) a draft
    removes its media in the same act (spec 01 §5).
  - The reconciliation **states** ``greyed_out`` / ``confirmed_removed`` exist in the enum now;
    the read-back-driven reconciliation UI arrives with M3's publish machinery.

* **``job_kind`` gains ``lifetime``** — the 30-day saved-draft / 3-day abandoned-WIP sweeps run
  as ordinary queue jobs (spec 01 §13); this is the kind they claim under.

Revision ID: 0008_media_lifecycle
Revises: 0007_wip_state
Create Date: 2026-07-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0008_media_lifecycle"
down_revision: str | None = "0007_wip_state"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID_PK = sa.text("gen_random_uuid()")
_NOW = sa.text("now()")

MEDIA_KIND = postgresql.ENUM("image", "youtube_link", name="media_kind", create_type=False)
MEDIA_STATE = postgresql.ENUM(
    "draft", "published", "greyed_out", "confirmed_removed", name="media_state", create_type=False
)


def upgrade() -> None:
    bind = op.get_bind()
    MEDIA_KIND.create(bind, checkfirst=True)
    MEDIA_STATE.create(bind, checkfirst=True)

    # The lifetime sweeps are ordinary queue jobs (spec 01 §13). PG 12+ allows ADD VALUE inside
    # a transaction as long as the new value is not *used* in the same transaction — this
    # migration only declares it (no job rows are inserted here).
    op.execute("ALTER TYPE job_kind ADD VALUE IF NOT EXISTS 'lifetime'")

    op.create_table(
        "media_item",
        sa.Column("id", sa.Uuid(), server_default=_UUID_PK, nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        # The PDP this media is placed on — NULL for a "store for later" library asset.
        sa.Column("pdp_id", sa.Uuid(), nullable=True),
        # The owning draft, when this is draft media: its lifetime follows the draft (ON DELETE
        # CASCADE), so a draft discard/sweep removes the media in the same act (spec 01 §5).
        sa.Column("draft_version_id", sa.Uuid(), nullable=True),
        sa.Column("kind", MEDIA_KIND, nullable=False),
        # image → the content-addressed blob-seam pointer; youtube_link → the url. Exactly one,
        # enforced by ck_media_kind_payload below.
        sa.Column("blob_ref", sa.String(length=128), nullable=True),
        sa.Column("youtube_url", sa.String(length=2048), nullable=True),
        sa.Column("filename", sa.String(length=512), nullable=True),
        sa.Column("content_type", sa.String(length=255), nullable=True),
        # The provenance flag — true from day one for every pdpd upload (spec 03 §3).
        sa.Column("added_by_pdpd", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("state", MEDIA_STATE, server_default=sa.text("'draft'"), nullable=False),
        # Carousel position: >= 1 when placed (never 0, the frozen primary), NULL when unplaced
        # (a store-for-later asset). ck_media_pdpd_never_primary enforces it.
        sa.Column("position", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["store.id"]),
        sa.ForeignKeyConstraint(["pdp_id"], ["pdp.id"]),
        # Draft media lifetime follows the draft — cascade on discard/sweep (spec 01 §5).
        sa.ForeignKeyConstraint(["draft_version_id"], ["pdp_version.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        # Hard constraint 4: a pdpd-added item is never at the primary slot. A placed item is
        # position >= 1; an unplaced (store-for-later) asset is position NULL.
        sa.CheckConstraint(
            "NOT added_by_pdpd OR position IS NULL OR position >= 1",
            name="ck_media_pdpd_never_primary",
        ),
        # Kind payload integrity: an image has a blob and no url; a youtube_link the reverse.
        sa.CheckConstraint(
            "(kind = 'image' AND blob_ref IS NOT NULL AND youtube_url IS NULL) "
            "OR (kind = 'youtube_link' AND youtube_url IS NOT NULL AND blob_ref IS NULL)",
            name="ck_media_kind_payload",
        ),
    )
    op.create_index("ix_media_item_store_id", "media_item", ["store_id"])
    op.create_index("ix_media_item_pdp_id", "media_item", ["pdp_id"])
    op.create_index("ix_media_item_draft_version_id", "media_item", ["draft_version_id"])


def downgrade() -> None:
    op.drop_index("ix_media_item_draft_version_id", table_name="media_item")
    op.drop_index("ix_media_item_pdp_id", table_name="media_item")
    op.drop_index("ix_media_item_store_id", table_name="media_item")
    op.drop_table("media_item")

    bind = op.get_bind()
    MEDIA_STATE.drop(bind, checkfirst=True)
    MEDIA_KIND.drop(bind, checkfirst=True)
    # Postgres cannot DROP a single enum value; 'lifetime' is left on job_kind. A downgrade past
    # this point is a dev-only path and the extra value is inert (no rows reference it once
    # media_item and any lifetime jobs are gone).
