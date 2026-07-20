"""The append-only version store (spec 03 §3, ADR 0002) — the seam the whole model is built
around.

``pdp_version`` is append-only and content-addressed: a row is never mutated (the sole
exception, enforced by a database trigger, is closing a NULL ``live_until`` exactly once),
``baseline``/``published`` rows are never deleted, and ``draft`` rows are deletable. Those
guarantees are enforced at the **database** layer (see the M0 migration's triggers), not
merely in application code — that is what makes "a user who could delete a published version
could delete the evidence" structurally impossible.

The four fixed invariants (ADR 0002) that this table carries: content addressing
(``content_hash``), temporal validity (``live_from`` / ``live_until``), first-class bulk
grouping (``bulk_run_id``), and store tenancy (``store_id`` on every row).
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk

PDP_VERSION_KIND = sa.Enum("baseline", "published", "draft", name="pdp_version_kind")
PDP_VERSION_PROVENANCE = sa.Enum(
    "pdpd_push", "verified_paste", "revert_of", name="pdp_version_provenance"
)


class PdpVersion(Base):
    """One immutable version of a PDP (spec 03 §3).

    ``baseline`` = the pristine original (kept forever); ``published`` rows are undeletable;
    ``draft`` rows are the draft PDPs — deletable, lifetime-managed (the 30-day rule is later
    work). NL iterations are never rows. A revert appends a new row with provenance
    ``revert_of`` and ``revert_of_version_id`` set.
    """

    __tablename__ = "pdp_version"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    pdp_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("pdp.id"), nullable=False, index=True)

    # Content addressing — SHA-256 over the canonical field payloads (version_store.py).
    content_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    # Mapped fields only, inline as JSONB. A large body spills to a blob (below).
    fields: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    # ~256 KB spill: a body over the threshold lives in the blob store; this is its pointer.
    body_blob_ref: Mapped[str | None] = mapped_column(sa.String(128))

    kind: Mapped[str] = mapped_column(PDP_VERSION_KIND, nullable=False)
    provenance: Mapped[str] = mapped_column(PDP_VERSION_PROVENANCE, nullable=False)
    revert_of_version_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("pdp_version.id"))

    # Temporal validity — live_from is set on creation; live_until is NULL while live and is
    # closed exactly once (the only permitted mutation, enforced by trigger).
    live_from: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    live_until: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))

    # First-class bulk grouping — a bulk run is one revertable unit. No FK yet: bulk_run is
    # an M1 table; this stays a bare grouping key until that migration adds the reference.
    bulk_run_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, index=True)

    created_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"))

    # Placeholders for M1 artifacts (judge_report / diff blobs) — nullable, no FK yet.
    judge_report_ref: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
    diff_ref: Mapped[str | None] = mapped_column(sa.String(128))

    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.Index("ix_pdp_version_pdp_live_from", "pdp_id", "live_from"),
        sa.Index("ix_pdp_version_content_hash", "content_hash"),
        # Exactly one baseline per PDP, ever (issue #55) — idempotent capture enforced by the
        # database, so two racing first-edits cannot both insert the pristine original.
        sa.Index(
            "uq_pdp_version_one_baseline",
            "pdp_id",
            unique=True,
            postgresql_where=sa.text("kind = 'baseline'"),
        ),
        # The scale shapes (spec 02 §4): the temporal "what was live at T" probe and bulk-run
        # grouping must both be index scans, never a catalog- or store-wide sweep.
        sa.Index("ix_pdp_version_pdp_temporal", "pdp_id", "live_from", "live_until"),
        sa.Index(
            "ix_pdp_version_store_bulk_run",
            "store_id",
            "bulk_run_id",
            postgresql_where=sa.text("bulk_run_id IS NOT NULL"),
        ),
        # The Version Manager's list (issue #57): published versions grouped per page, per
        # store. Partial to published rows so it stays proportional to what pdpd changed rather
        # than to every version the store holds.
        sa.Index(
            "ix_pdp_version_store_kind_pdp",
            "store_id",
            "kind",
            "pdp_id",
            "live_from",
            postgresql_where=sa.text("kind = 'published'"),
        ),
    )
