"""Usage metering + the judge's unknown-entity triage cache (spec 03 §5, migration ``0010``).

Two tables land together because the judge's tier-2 escalation is the first thing that writes
either:

* **``usage_event``** (spec 03 §5) — the raw metering stream: one row per metered action
  (``model_call`` / ``platform_call`` / ``publish`` / ``judge``), attributed to a store (and
  optionally a user and a job), carrying the token accounting the gateway returned. It feeds the
  Usage dashboard, the cap forecast, the D2/D3 NFR measurements, and — the reason it exists this
  early — the **tier-2 escalation rate** (spec 10), the one number that silently breaks the token
  economics. The money tables it will eventually sit beside (``credit_ledger``, ``spend_cap``) are
  later milestones; this is the metering substrate they read.

* **``entity_triage``** (spec 05 §6) — the unknown-entity triage cache, keyed by structural
  **fingerprint** per store. When the judge protects an entity it cannot name, tier 2 asks a model
  *once per fingerprint* and stores the answer here; the same widget across 40,000 SKUs is then a
  cache hit, not 40,000 model calls. Unique on ``(store_id, fingerprint)``.

Both are store-scoped (ADR 0002 tenancy). Neither is a gate — ``usage_event`` is a record and
``entity_triage`` is an optimisation; the deterministic veto lives in :mod:`pdpd.judge.tier1`.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk

USAGE_EVENT_KIND = sa.Enum(
    "model_call", "platform_call", "publish", "judge", name="usage_event_kind"
)


class UsageEvent(Base):
    """One metered action — the raw data behind usage, caps, and the NFR watch-metrics."""

    __tablename__ = "usage_event"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    # Attribution is optional beyond the store: a background job has no user; a user action has no
    # job. Both nullable so every metered path can record what it knows.
    user_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"), nullable=True)
    job_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("job.id"), nullable=True)

    kind: Mapped[str] = mapped_column(USAGE_EVENT_KIND, nullable=False)
    # The finer-grained operation within the kind (e.g. ``judge_tier2_triage``) — the grouping key
    # the escalation-rate metric and the per-operation spend view read.
    operation: Mapped[str] = mapped_column(sa.Text, nullable=False)

    # The token accounting the gateway attributed (0 for non-model events). ``model`` is the actual
    # model id that ran (the stub reports its own name); the configured *tier* rides in attributes.
    model: Mapped[str | None] = mapped_column(sa.Text, nullable=True)
    input_tokens: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0")
    )
    output_tokens: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0")
    )

    # Free-form attribution the dashboards and NFR queries slice on (model_tier, cache outcome,
    # fingerprint, …) — kept flexible so the KPI list stays cheap to change (spec 03 §6 R2).
    attributes: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )

    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.Index("ix_usage_event_store_kind", "store_id", "kind"),
        sa.Index("ix_usage_event_operation", "operation"),
    )


class EntityTriage(Base):
    """A cached tier-2 classification of one protected-but-unnamed entity, keyed by fingerprint."""

    __tablename__ = "entity_triage"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    # The SKU-invariant structural fingerprint — the cache key that makes triage one call per
    # widget (not per SKU).
    fingerprint: Mapped[str] = mapped_column(sa.Text, nullable=False)
    # The normalized signature that produced the fingerprint (what the model was actually shown) —
    # kept for debuggability and cache-collision auditing, never for comparison.
    signature: Mapped[str] = mapped_column(sa.Text, nullable=False)

    # The classification payload (:meth:`pdpd.judge.tier2.Tier2Classification.to_payload`).
    classification: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    model: Mapped[str | None] = mapped_column(sa.Text, nullable=True)

    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.UniqueConstraint("store_id", "fingerprint", name="uq_entity_triage_store_fingerprint"),
    )
