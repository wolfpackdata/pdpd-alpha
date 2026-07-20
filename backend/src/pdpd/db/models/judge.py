"""The persisted preservation-judge result (spec 03 §3, migration ``0009_judge_report``).

``judge_report`` is the Preservation Report's data: the outcome the deterministic judge reached
for a version, the manifest delta that produced it (grouped by cause), the tier it reached, and
the typed, per-product, logged overrides ("publish anyway") — never bulk, never a default.

A row is written per judged version and is store-scoped like every row in the model (ADR 0002's
store-tenancy invariant). It is a *record*, not the gate — the gate is the deterministic code in
:mod:`pdpd.judge.tier1`; this table is what the merchant's report and the audit trail read.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk

JUDGE_OUTCOME = sa.Enum("pass", "soft_fail", "hard_fail", name="judge_outcome")


class JudgeReport(Base):
    """One preservation-judge result for a PDP version (spec 03 §3)."""

    __tablename__ = "judge_report"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    version_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("pdp_version.id"), nullable=False)

    # The deepest tier that ran (1 = deterministic only; 2 = a model classification folded in,
    # which can only protect more — never upgrade the outcome).
    tier_reached: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("1")
    )
    outcome: Mapped[str] = mapped_column(JUDGE_OUTCOME, nullable=False)

    # The lost/gained entities grouped by cause — the Preservation Report's body (research §7).
    manifest_delta: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    # Typed, per-product, logged "publish anyway" overrides — {by, at, reason, typed_confirmation}.
    overrides: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
    )

    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (sa.Index("ix_judge_report_version", "version_id"),)
