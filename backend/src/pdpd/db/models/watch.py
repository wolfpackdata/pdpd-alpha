"""Source → PDP attachment, scheduled watches, and watch runs (spec 01 §16.5, spec 03 §7, #98).

The recurring half of the external-source add-on. Three tables:

* :class:`SourcePdpLink` — *which PDPs a source speaks for*. Unit 2's binding says which **field** a
  source fact feeds; nothing yet said which **page**. A watch has to know, because a detected change
  drafts on a page. The link is an explicit user act, store-scoped, and many-to-many (a source may
  cover a whole line; a PDP may carry the ADR-0004 limit of 1–2 sources — enforced in the service,
  where the count is knowable, not by a schema constraint that would also forbid re-linking).
* :class:`SourceWatch` — one watch per source: a fixed preset (monthly / 3-mo / 6-mo) with a
  day-of-month and a month-set anchor, plus the **content hash last seen**. That hash is the whole
  of change detection: a tick whose re-read hashes to ``last_content_hash`` drafts nothing.
* :class:`WatchRun` — one row per *run*, scheduled or on-demand, carrying the id of the **single**
  digest notification it produced (spec 01 §13: one digest per watch-run, never one per page).

Nothing here can publish. A watch produces drafts and a digest; the live store is untouched until a
person approves, which is the product's spine and is asserted by test, not just written down.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk

#: The three fixed presets (spec 01 §16.5). Fixed on purpose — no arbitrary cron expression.
WATCH_PRESET = sa.Enum("monthly", "quarterly", "semiannual", name="watch_preset")
#: What started a run: the clock, or a person pressing "look for changes now".
WATCH_TRIGGER = sa.Enum("scheduled", "on_demand", name="watch_trigger")


class SourcePdpLink(Base):
    """A user-made attachment of one external source to one PDP."""

    __tablename__ = "source_pdp_link"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("external_source.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pdp_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("pdp.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: Who attached it (authorship of the act, not a completion marker).
    linked_by: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("user.id"), nullable=False)
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.UniqueConstraint("store_id", "source_id", "pdp_id", name="uq_source_pdp_link"),
    )


class SourceWatch(Base):
    """A scheduled watch over one source: preset placement plus the content hash last seen."""

    __tablename__ = "source_watch"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("external_source.id", ondelete="CASCADE"), nullable=False, index=True
    )
    preset: Mapped[str] = mapped_column(WATCH_PRESET, nullable=False)
    #: Day placement, 1–28 at the boundary; a longer month is clamped by the schedule math.
    day_of_month: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("1")
    )
    #: Month-set placement, 1–12: the anchor month of the 3-/6-month set. Ignored by ``monthly``.
    anchor_month: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("1")
    )
    enabled: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.true())
    #: The source content hash the last completed check observed — change detection's whole state.
    #: Seeded from the source's ingested hash, so the first tick on an unchanged source is a no-op.
    last_content_hash: Mapped[str | None] = mapped_column(sa.Text)
    #: When a check last *completed* (not when a change was last found). Drives the next due date.
    last_checked_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))
    #: The clock instant the schedule is measured from — the watch's creation time, injectable so a
    #: test can place a watch in the past without waiting.
    anchored_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    created_by: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("user.id"), nullable=False)
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.UniqueConstraint("store_id", "source_id", name="uq_source_watch_store_source"),
        sa.CheckConstraint("day_of_month BETWEEN 1 AND 28", name="ck_source_watch_day"),
        sa.CheckConstraint("anchor_month BETWEEN 1 AND 12", name="ck_source_watch_anchor_month"),
    )


class WatchRun(Base):
    """One execution of the watch path over one or more watches, and the one digest it produced."""

    __tablename__ = "watch_run"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    #: Set when the run covered exactly one watch (the single-source "check now" and every
    #: scheduled tick); ``NULL`` for a bulk sweep, whose coverage is in ``payload``.
    watch_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("source_watch.id", ondelete="SET NULL"), index=True
    )
    trigger: Mapped[str] = mapped_column(WATCH_TRIGGER, nullable=False)
    ran_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    #: How many watches this run re-read, and how many of those had actually changed.
    checked: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default=sa.text("0"))
    detections: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default=sa.text("0"))
    #: The **one** digest this run raised — ``NULL`` when nothing was detected (no detection, no
    #: notification: an unchanged source must not generate noise).
    notification_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("notification.id", ondelete="SET NULL")
    )
    #: Machine-readable run detail (watch ids covered, per-watch outcome codes) — never prose.
    payload: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    created_at: Mapped[dt.datetime] = created_at()


__all__ = ["WATCH_PRESET", "WATCH_TRIGGER", "SourcePdpLink", "SourceWatch", "WatchRun"]
