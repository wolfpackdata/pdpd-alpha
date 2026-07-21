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


#: Why a SKU is in the tracked population (spec 03 §6, R8). ``sold_window`` = it had a sale in the
#: tier's trailing sale window; ``pdpd_published`` = it was published through pdpd (the exception
#: that tracks a SKU on *any* tier regardless of sales, and never leaves the population).
TRACKED_SKU_REASON = sa.Enum("sold_window", "pdpd_published", name="tracked_sku_reason")


class TrackedSku(Base):
    """A membership interval of the tracked-SKU population (spec 03 §6, R8), store-scoped.

    The population is the set of SKUs pdpd measures (FR-7). R8 fixes it on both tiers:

    * **free** — every SKU with at least one sale in the trailing 30 days;
    * **paid** — every SKU with at least one sale in the trailing 2 years (the *living* catalog,
      not the graveyard);
    * **every tier** — every SKU published through pdpd, sold or not (the standing-test-SKU case).

    **Membership is temporal, not a flag.** A SKU entering the population opens a row
    (``until`` NULL); a SKU leaving as its sale window rolls **closes** the row (``until`` set) —
    it is never deleted and its ``reason``/``since`` are never rewritten, so entry and exit are
    both a matter of record (the issue's "recorded, never silently rewritten"). A re-entry opens a
    fresh interval; a reason change (a ``sold_window`` SKU that later gets published) closes the
    old interval and opens a ``pdpd_published`` one. The current population is the open intervals.

    A ``pdpd_published`` interval never closes on a window roll — that is the R8 exception, and it
    is why the *reason* is load-bearing: it decides exit eligibility. The append-only/only-close
    discipline is enforced at the database layer (a trigger), like ``pdp_version``.
    """

    __tablename__ = "tracked_sku"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    pdp_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("pdp.id"), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(TRACKED_SKU_REASON, nullable=False)
    # When this membership interval opened. Half-open like the version chain: [since, until).
    since: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    # NULL while the SKU is in the population; set exactly once when it leaves (the only permitted
    # mutation, enforced by trigger). A closed interval is history, never deleted.
    until: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        # At most one open interval per PDP, ever — idempotent refreshes and racing publishes
        # cannot both open a second membership. The current-population lookup rides this too.
        sa.Index(
            "uq_tracked_sku_one_open",
            "store_id",
            "pdp_id",
            unique=True,
            postgresql_where=sa.text("until IS NULL"),
        ),
        # Per-PDP membership history (every interval, oldest first) — the entry/exit record.
        sa.Index("ix_tracked_sku_pdp_since", "store_id", "pdp_id", "since"),
    )


class MetricsBaseline(Base):
    """The pre-edit KPI snapshot captured at first edit — the ROI ``t₀`` (spec 03 §6, FR-7).

    **Irreplaceable and captured once, ever.** ``% change vs the pre-edit baseline`` (FR-7) is only
    meaningful against a snapshot of the platform's KPIs from *before* the edit went live, and once
    the edit publishes that pre-edit state is gone. So the baseline is captured before anything
    publishes (paid: at the publish pre-read; free: at the verified paste — the only free event
    pdpd can attribute, per the free-tier honesty rule), and it is **never recomputed** — a second
    capture is a single indexed lookup that returns the existing row.

    This is the metrics-side companion to M4's version-side baseline (the pristine *content*,
    ``pdp_version kind=baseline``): that one preserves the original page, this one preserves the
    original numbers. Both hang off the same first-edit moment.

    ``snapshot`` is the KPIs the platform reported at ``t₀``, keyed by window (``30d``/``90d``/
    ``365d``) then KPI — **only** the KPIs the platform declared *and* returned. A window or KPI the
    platform did not supply is simply absent (absent means absent — never zero-filled); an empty
    snapshot is a legitimate "not enough data at t₀" baseline. ``supplied_kpis`` records, per
    window, which KPIs the platform said it could supply — the honesty record that keeps "the
    platform doesn't report traffic" distinct from "traffic was zero at t₀".

    Immutable at the database layer (a trigger blocks UPDATE and DELETE), so the irreplaceable
    snapshot cannot be silently recomputed or dropped.
    """

    __tablename__ = "metrics_baseline"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    # One baseline per PDP, ever (the unique constraint) — the irreplaceable ``t₀``.
    pdp_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("pdp.id"), nullable=False)
    # The SKU the snapshot was read for, recorded for provenance. NULL when the PDP carries no SKU
    # (no reportable key) — the baseline is still captured, honestly empty.
    sku: Mapped[str | None] = mapped_column(sa.String(255))
    captured_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    # {window: {kpi: value}} — only declared-and-returned KPIs; absence is absence.
    snapshot: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    # {window: [kpi, ...]} — which KPIs the platform declared it could supply, per window.
    supplied_kpis: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        # One baseline per PDP, ever — the irreplaceable-t₀ guarantee, enforced by the database so
        # two racing first-edits cannot both capture a snapshot.
        sa.UniqueConstraint("pdp_id", name="uq_metrics_baseline_one_per_pdp"),
    )


class MetricsRollup(Base):
    """The precomputed trailing-window ROI answer per (PDP, window) — the interactive cache (FR-7).

    FR-7's store-level surface — *did the content changes earn anything, across the tracked
    population?* — must not recompute the mirror → baseline → Δ% → version-attribution chain for
    every SKU on an interactive request: that would be O(catalog) on a page load (spec 02 §4). This
    table is where a **rollup job** parks that answer so the interactive read is a single indexed
    scan keyed on ``(store_id, window)``, paged, never a sweep.

    Unlike every other metrics table this one is a **derived cache, not a record** — it is
    recomputed (upserted) each rollup pass from the append-only sources (``metrics_observation``,
    ``metrics_baseline``, ``pdp_version``), and it is deliberately *not* append-only: it carries no
    immutability trigger, and a stale row is simply overwritten. It is never a source of truth and
    never the thing pdpd attributes from — the per-SKU detail view recomputes live off the same
    indexed primitives (which are themselves cheap for one SKU), so the cache can be rebuilt or
    dropped without losing any fact.

    **Honesty survives the cache.** ``deltas`` is ``{kpi: {current, baseline, delta_pct, state}}``
    where ``delta_pct`` is ``null`` and ``state`` is ``not_enough_data`` whenever the current window
    or the baseline lacks the KPI — never a zero-filled 0%. A KPI the platform never supplied is
    simply absent from the bag. ``attribution`` records which version(s) were live over the window's
    trailing interval and whether it is ``mixed`` (spanned a publish) — the aggregate is never
    silently credited to one version.
    """

    __tablename__ = "metrics_rollup"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    pdp_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("pdp.id"), nullable=False, index=True)
    # The SKU the rollup is keyed on, recorded for the surface and for provenance legibility.
    sku: Mapped[str | None] = mapped_column(sa.String(255))
    window: Mapped[str] = mapped_column(METRICS_WINDOW, nullable=False)

    # {kpi: {current, baseline, delta_pct (nullable), state}} — the per-KPI trailing value and its
    # Δ% vs the pre-edit baseline. ``state`` is one of ok / not_enough_data / baseline_zero.
    deltas: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    # {mixed, version_ids, live_version_id, interval_start, interval_end, segments} — the temporal
    # version attribution over the window's trailing interval.
    attribution: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    # Provenance of the current snapshot this rollup summarizes (NULL when there is no observation
    # for the window yet — the honest "not enough data" state).
    current_source_report_id: Mapped[str | None] = mapped_column(sa.String(255))
    current_observed_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))

    # When this rollup row was last recomputed — the cache's freshness stamp.
    computed_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        # One rollup row per (PDP, window) — the upsert target for a rollup pass.
        sa.UniqueConstraint("pdp_id", "window", name="uq_metrics_rollup_pdp_window"),
        # The store-level surface: every tracked SKU's rollup for a window, paged by pdp_id — an
        # index range scan on (store_id, window), never an O(catalog) recompute (spec 02 §4).
        sa.Index("ix_metrics_rollup_store_window", "store_id", "window", "pdp_id"),
    )
