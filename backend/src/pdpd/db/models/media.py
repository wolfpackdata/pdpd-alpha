"""The pdpd-added media model: ``media_item`` (spec 03 §3, migration ``0008_media_lifecycle``).

Hard-constraint-#4 territory — additive only, the primary slot frozen, provenance flagged from
day one. The invariants that matter are enforced at the **database** layer (see the migration's
``CHECK`` constraints and the ``ON DELETE CASCADE`` on the owning draft); this model is the
application view of that table.

* ``added_by_pdpd`` — the provenance flag, ``True`` for every pdpd upload.
* ``position`` — the carousel slot: ``>= 1`` when placed (never ``0``, the frozen primary),
  ``None`` when unplaced (a "store for later" library asset).
* ``draft_version_id`` — the owning draft when this is draft media; its lifetime follows that
  draft (``ON DELETE CASCADE``), so a draft discard/sweep removes the media in the same act.
* ``state`` — ``draft`` / ``published`` today; ``greyed_out`` / ``confirmed_removed`` exist for
  the M3 read-back reconciliation and are unused in M2.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk

#: The two media kinds v1 models (spec 03 §3). A video *file* is refused at the API with the
#: YouTube alternative stated; a YouTube *link* is its own first-class kind.
MEDIA_KIND = sa.Enum("image", "youtube_link", name="media_kind")
#: draft / published are live in M2; greyed_out / confirmed_removed exist for M3 reconciliation.
MEDIA_STATE = sa.Enum("draft", "published", "greyed_out", "confirmed_removed", name="media_state")


class MediaItem(Base):
    """One pdpd-added media item (spec 03 §3)."""

    __tablename__ = "media_item"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    # NULL for a store-for-later library asset; set when the item is placed on a PDP.
    pdp_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("pdp.id"), index=True)
    # The owning draft — draft media lifetime follows it (cascade on the draft's delete).
    draft_version_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("pdp_version.id", ondelete="CASCADE"), index=True
    )

    kind: Mapped[str] = mapped_column(MEDIA_KIND, nullable=False)
    # Exactly one of these carries the payload (DB CHECK ck_media_kind_payload):
    # image → blob_ref (the content-addressed blob-seam pointer); youtube_link → youtube_url.
    blob_ref: Mapped[str | None] = mapped_column(sa.String(128))
    youtube_url: Mapped[str | None] = mapped_column(sa.String(2048))
    filename: Mapped[str | None] = mapped_column(sa.String(512))
    content_type: Mapped[str | None] = mapped_column(sa.String(255))

    # The provenance flag — always True for a pdpd upload (spec 03 §3).
    added_by_pdpd: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.true()
    )
    state: Mapped[str] = mapped_column(
        MEDIA_STATE, nullable=False, server_default=sa.text("'draft'")
    )
    # >= 1 when placed (never 0, the frozen primary), NULL when unplaced (store-for-later).
    position: Mapped[int | None] = mapped_column(sa.Integer)

    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.CheckConstraint(
            "NOT added_by_pdpd OR position IS NULL OR position >= 1",
            name="ck_media_pdpd_never_primary",
        ),
        sa.CheckConstraint(
            "(kind = 'image' AND blob_ref IS NOT NULL AND youtube_url IS NULL) "
            "OR (kind = 'youtube_link' AND youtube_url IS NOT NULL AND blob_ref IS NULL)",
            name="ck_media_kind_payload",
        ),
    )
