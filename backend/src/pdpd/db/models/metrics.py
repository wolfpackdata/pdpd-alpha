"""Metrics observations — the append-only mirror of the platform's own reports (spec 03 §6).

``metrics_observation`` is the M5 unit-1 landing of the metrics substrate. pdpd is **never the
system of record for metrics** (FR-7): every row is a snapshot *read from the platform's own
reports*, never a number pdpd computed or tracked. The table is therefore an **append-only
event/snapshot model** — one row per (PDP, window, source report), with the KPI values as a
JSONB key-value bag so the paid KPI list stays cheap to change (R2, spec 03 §6).

Two properties this shape gives, both load-bearing for the milestone's fidelity claim:

* **Idempotent per (SKU, window, source report).** A unique constraint on
  ``(pdp_id, window, source_report_id)`` makes re-reading a window a structural no-op: the same
  report ingested twice cannot double-count. (A SKU is one PDP row here — each variant is its own
  ``pdp`` — so ``pdp_id`` uniqueness *is* SKU uniqueness.)
* **Restatement without mutating history.** A platform that restates a window issues a *new*
  ``source_report_id``; that lands a **new** snapshot row beside the old one. The current mirror
  is the latest ``observed_at``; the prior snapshot is never updated or deleted. History is the
  full row set; the mirror is a read over it.

Fidelity over completeness is enforced at write time, not here: ``kpis`` holds **only** the KPIs
the platform both *declared* (``supplied_kpis``) and *returned* for the SKU. A KPI the platform
cannot supply is simply absent from the bag — never interpolated, estimated, or zero-filled. An
absent window or an absent SKU produces no row at all ("not enough data yet" is a real state).

Store-scoped like every mutable table (ADR 0002 tenancy). Append-only by construction — the
ingestion path only ever ``INSERT … ON CONFLICT DO NOTHING``, never ``UPDATE``.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk

#: The report window an observation covers — the trailing 30/90/365 of spec 03 §6.
METRICS_WINDOW = sa.Enum("30d", "90d", "365d", name="metrics_window")


class MetricsObservation(Base):
    """One platform-report snapshot for a PDP in a window (spec 03 §6), store-scoped.

    A row is a mirror of what the platform's own report said at ``observed_at`` — never pdpd's
    own measurement. It is never mutated: a restatement appends a new row keyed on a new
    ``source_report_id``.
    """

    __tablename__ = "metrics_observation"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    pdp_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("pdp.id"), nullable=False, index=True)
    # The SKU the report row was keyed on — the platform's own report key, recorded for
    # provenance and to make the (SKU, window, source report) idempotency legible in the data.
    sku: Mapped[str] = mapped_column(sa.String(255), nullable=False)

    window: Mapped[str] = mapped_column(METRICS_WINDOW, nullable=False)
    # The platform report this snapshot came from — the provenance the milestone requires on
    # every row, and the third leg of the idempotency key. A restatement carries a new value.
    source_report_id: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    # When pdpd read the report (not when the platform computed it). The mirror = latest of these.
    observed_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )

    # The KPI values, as a key-value bag so the paid KPI list stays cheap to change (R2). Only
    # KPIs the platform declared *and* returned appear — absence is absence, never a zero.
    kpis: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=sa.text("'{}'::jsonb"))
    # Which KPIs the platform declared it could supply for this read — the honesty record that
    # distinguishes "the platform doesn't report traffic" from "traffic was zero this window".
    supplied_kpis: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
    )

    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        # Idempotency per (SKU, window, source report): re-reading the same report never
        # double-counts, and a restatement (new source_report_id) appends rather than clobbers.
        sa.UniqueConstraint(
            "pdp_id", "window", "source_report_id", name="uq_metrics_observation_dedup"
        ),
        # The mirror lookup — the latest observation for a PDP in a window, store-scoped — is an
        # index scan, never a per-store sweep (spec 02 §4 scale posture).
        sa.Index("ix_metrics_observation_mirror", "store_id", "pdp_id", "window", "observed_at"),
    )
