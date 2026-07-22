"""The tracked-SKU population — who pdpd measures, per R8 (spec 03 §6, summary 01 R8, FR-7).

The population is the set of SKUs pdpd shows ROI for. R8 fixes it on both tiers, and this module
is the rule and the record:

* **free** — every SKU with at least one sale in the trailing **30 days**;
* **paid** — every SKU with at least one sale in the trailing **2 years** (the living catalog);
* **every tier** — every SKU **published through pdpd**, sold or not (``pdpd_published``): the
  standing-test-SKU case, whose baseline and metrics must exist even with zero sales.

Two halves live here, deliberately separable:

* :func:`resolve_population` — the **pure rule**. Given a sale-window lookback, a per-SKU most-
  recent-sale instant, and the pdpd-published set, it returns the desired population with each
  SKU's ``reason``. ``pdpd_published`` takes precedence over ``sold_window`` when both hold,
  because the reason decides **exit eligibility**: a ``pdpd_published`` SKU must never leave the
  population when its sale window rolls, so it must carry that reason, not ``sold_window``.
* :func:`reconcile_population` / :func:`track_pdpd_published` — the **record**. Membership is
  temporal intervals (``tracked_sku``): entering opens an interval, leaving **closes** it
  (``until`` set, never a delete or a rewrite), re-entering opens a fresh one, and a reason change
  closes the old interval and opens the new — so entry and exit are always a matter of record
  (issue #64: "recorded, never silently rewritten"). The reconcile is idempotent: a re-run with an
  unchanged desired population writes nothing.

**Where the sale signal comes from.** :func:`sold_signal_from_observations` derives "sold in the
trailing W" from the ingested ``metrics_observation`` mirror — a SKU counts as sold when its
current report in a window no longer than the lookback shows a positive sale (units or revenue).
This is honest to what pdpd can actually see: the platform's own trailing-window report *is* the
sale-recency signal (a SKU that stopped selling drops out of the current window on its own). Note
the report windows top out at 365 d (spec 03 §6), so the paid 2-year rule is, at present, sourced
from the 365-day window — the widest sale evidence pdpd ingests; the pure rule already encodes the
full 730-day lookback, so extending the ingested window later needs no change here (see the build
report's decision log). The population never invents a sale: absent means absent.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.metrics import MetricsObservation, TrackedSku
from pdpd.db.models.versions import PdpVersion
from pdpd.entitlements import catalog as entitlements

__all__ = [
    "SOLD_WINDOW",
    "PDPD_PUBLISHED",
    "FREE_SALE_WINDOW",
    "PAID_SALE_WINDOW",
    "WINDOW_DAYS",
    "is_paid_tier",
    "tier_sale_window",
    "resolve_population",
    "PopulationChange",
    "reconcile_population",
    "track_pdpd_published",
    "current_population",
    "tracked_reason",
    "is_tracked",
    "population_history",
    "pdpd_published_pdp_ids",
    "sold_signal_from_observations",
]

#: The two ``tracked_sku.reason`` values (spec 03 §6).
SOLD_WINDOW = "sold_window"
PDPD_PUBLISHED = "pdpd_published"

#: The tier sale-window lookbacks (R8). Free measures the last 30 days; paid the last 2 years.
FREE_SALE_WINDOW = dt.timedelta(days=30)
PAID_SALE_WINDOW = dt.timedelta(days=730)

#: The duration each report window covers — the bridge from an observation's window to "sold in
#: the trailing N" (spec 03 §6: the trailing 30/90/365).
WINDOW_DAYS: dict[str, int] = {"30d": 30, "90d": 90, "365d": 365}


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _as_utc(value: dt.datetime) -> dt.datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=dt.UTC)


# --- tier → lookback -------------------------------------------------------------------------
def is_paid_tier(tier: str | None) -> bool:
    """Whether a store's ``tier`` string is a paid tier (R8's paid population lookback).

    M5 answered this here with a conservative local rule and a note that M7 owned the boundary.
    M7 owns it now, so this is a **delegation, not a second opinion**:
    :func:`pdpd.entitlements.catalog.is_paid_tier` is the definition, and the name survives only so
    the metrics code reads in its own vocabulary. An unrecognised tier still resolves to free —
    the narrower population — so this direction has not changed.
    """
    return entitlements.is_paid_tier(tier)


def tier_sale_window(tier: str | None) -> dt.timedelta:
    """The sale-window lookback for a store's tier — 2 years on paid, 30 days otherwise (R8)."""
    return PAID_SALE_WINDOW if is_paid_tier(tier) else FREE_SALE_WINDOW


# --- the pure rule ---------------------------------------------------------------------------
def resolve_population(
    *,
    now: dt.datetime,
    sale_window: dt.timedelta,
    sold_at: Mapping[uuid.UUID, dt.datetime | None],
    pdpd_published: Iterable[uuid.UUID],
) -> dict[uuid.UUID, str]:
    """The desired tracked population and each SKU's reason (R8) — no I/O, fully deterministic.

    A SKU qualifies by ``sold_window`` when its most-recent sale is within ``sale_window`` of
    ``now`` (half-open at the far edge: a sale exactly at the cutoff still counts, one instant
    earlier does not). Every ``pdpd_published`` SKU qualifies unconditionally, and that reason
    **wins** over ``sold_window`` when both hold — the reason is what tells
    :func:`reconcile_population` a SKU must not leave the population on a window roll.
    """
    cutoff = _as_utc(now) - sale_window
    resolved: dict[uuid.UUID, str] = {}
    for pdp_id, ts in sold_at.items():
        if ts is not None and _as_utc(ts) >= cutoff:
            resolved[pdp_id] = SOLD_WINDOW
    for pdp_id in pdpd_published:
        resolved[pdp_id] = PDPD_PUBLISHED  # precedence: always-tracked outranks sold_window
    return resolved


# --- the record: membership intervals --------------------------------------------------------
@dataclass(frozen=True)
class PopulationChange:
    """What a reconcile did to the population — the entry/exit record, for logging and tests."""

    entered: tuple[uuid.UUID, ...] = ()
    exited: tuple[uuid.UUID, ...] = ()
    reason_changed: tuple[uuid.UUID, ...] = ()

    @property
    def touched(self) -> bool:
        return bool(self.entered or self.exited or self.reason_changed)


def _open_intervals(db: DbSession, store_id: uuid.UUID) -> dict[uuid.UUID, TrackedSku]:
    """The store's current population: the open (``until IS NULL``) interval per PDP."""
    rows = db.scalars(
        select(TrackedSku).where(TrackedSku.store_id == store_id, TrackedSku.until.is_(None))
    )
    return {row.pdp_id: row for row in rows}


def _open_interval(db: DbSession, store_id: uuid.UUID, pdp_id: uuid.UUID) -> TrackedSku | None:
    return db.scalar(
        select(TrackedSku).where(
            TrackedSku.store_id == store_id,
            TrackedSku.pdp_id == pdp_id,
            TrackedSku.until.is_(None),
        )
    )


def _open_membership(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID, reason: str, at: dt.datetime
) -> TrackedSku:
    """Open a fresh membership interval. Guarded against a racing open by the partial unique."""
    row = TrackedSku(store_id=store_id, pdp_id=pdp_id, reason=reason, since=at)
    try:
        with db.begin_nested():  # a losing race on uq_tracked_sku_one_open must not poison the txn
            db.add(row)
            db.flush()
    except IntegrityError:
        existing = _open_interval(db, store_id, pdp_id)
        if existing is None:  # a different constraint failed — not ours to swallow
            raise
        return existing
    return row


def reconcile_population(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    resolved: Mapping[uuid.UUID, str],
    at: dt.datetime | None = None,
) -> PopulationChange:
    """Bring the recorded population in line with ``resolved`` — recording entry, exit, and reason.

    Idempotent: a PDP already open with the desired reason is left untouched, so re-running a
    refresh over an unchanged catalog writes nothing. A PDP in ``resolved`` but not open **enters**
    (a new interval); one open but absent from ``resolved`` **exits** (its interval closes); one
    open with a *different* reason has its interval closed and a new one opened — never a silent
    rewrite. Does not commit; the caller owns the transaction boundary.
    """
    now = _as_utc(at) if at is not None else _now()
    current = _open_intervals(db, store_id)

    entered: list[uuid.UUID] = []
    exited: list[uuid.UUID] = []
    changed: list[uuid.UUID] = []

    for pdp_id, reason in resolved.items():
        existing = current.get(pdp_id)
        if existing is None:
            _open_membership(db, store_id=store_id, pdp_id=pdp_id, reason=reason, at=now)
            entered.append(pdp_id)
        elif existing.reason != reason:
            existing.until = now
            db.flush()
            _open_membership(db, store_id=store_id, pdp_id=pdp_id, reason=reason, at=now)
            changed.append(pdp_id)
        # else: already open with this reason — idempotent no-op.

    for pdp_id, existing in current.items():
        if pdp_id not in resolved:
            existing.until = now
            exited.append(pdp_id)
    if exited:
        db.flush()

    return PopulationChange(
        entered=tuple(entered), exited=tuple(exited), reason_changed=tuple(changed)
    )


def track_pdpd_published(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID, at: dt.datetime | None = None
) -> TrackedSku:
    """Ensure this PDP is in the population as ``pdpd_published`` (R8's always-tracked exception).

    Called at the moment a publish through pdpd commits — paid publish and free verified paste
    alike. If the PDP is not tracked it enters; if it is tracked only by ``sold_window`` its
    interval is closed and a ``pdpd_published`` one opened (the upgrade that makes it never leave
    the population); if it is already ``pdpd_published`` this is a no-op. Idempotent and safe to
    call on every publish. Does not commit.
    """
    now = _as_utc(at) if at is not None else _now()
    existing = _open_interval(db, store_id, pdp_id)
    if existing is None:
        return _open_membership(db, store_id=store_id, pdp_id=pdp_id, reason=PDPD_PUBLISHED, at=now)
    if existing.reason != PDPD_PUBLISHED:
        existing.until = now
        db.flush()
        return _open_membership(db, store_id=store_id, pdp_id=pdp_id, reason=PDPD_PUBLISHED, at=now)
    return existing


# --- queries ---------------------------------------------------------------------------------
def current_population(db: DbSession, *, store_id: uuid.UUID) -> list[TrackedSku]:
    """The store's current tracked population — the open membership intervals."""
    return list(
        db.scalars(
            select(TrackedSku)
            .where(TrackedSku.store_id == store_id, TrackedSku.until.is_(None))
            .order_by(TrackedSku.since.asc(), TrackedSku.id.asc())
        )
    )


def tracked_reason(db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID) -> str | None:
    """This PDP's current tracking reason, or ``None`` if it is not in the population now."""
    row = _open_interval(db, store_id, pdp_id)
    return row.reason if row is not None else None


def is_tracked(db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID) -> bool:
    """Whether this PDP is in the tracked population right now."""
    return _open_interval(db, store_id, pdp_id) is not None


def population_history(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID
) -> list[TrackedSku]:
    """Every membership interval for a PDP, oldest first — the full entry/exit record."""
    return list(
        db.scalars(
            select(TrackedSku)
            .where(TrackedSku.store_id == store_id, TrackedSku.pdp_id == pdp_id)
            .order_by(TrackedSku.since.asc(), TrackedSku.id.asc())
        )
    )


# --- signal sources --------------------------------------------------------------------------
def pdpd_published_pdp_ids(db: DbSession, *, store_id: uuid.UUID) -> set[uuid.UUID]:
    """The PDPs published through pdpd — those with any ``kind=published`` version.

    A ``published`` version is the only thing that reaches history via a publish (paid
    ``pdpd_push``, free ``verified_paste``, or a ``revert_of`` re-push) — a ``baseline`` or
    ``draft`` is not a publish. So this is exactly R8's "published through pdpd" set.
    """
    rows = db.scalars(
        select(PdpVersion.pdp_id)
        .where(PdpVersion.store_id == store_id, PdpVersion.kind == "published")
        .distinct()
    )
    return set(rows)


def _has_sale(kpis: Mapping[str, object]) -> bool:
    """Whether a KPI bag evidences at least one sale — a positive ``units`` or ``revenue``.

    Only a *positive* figure is a sale; a KPI the platform did not supply is simply absent from the
    bag (never a zero pdpd invented), so its absence never counts as a sale.
    """
    units = kpis.get("units")
    if isinstance(units, int) and not isinstance(units, bool) and units > 0:
        return True
    revenue = kpis.get("revenue")
    if isinstance(revenue, Mapping):
        try:
            if Decimal(str(revenue.get("amount", "0"))) > 0:
                return True
        except (InvalidOperation, ValueError):
            return False
    return False


def sold_signal_from_observations(
    db: DbSession, *, store_id: uuid.UUID, now: dt.datetime, sale_window: dt.timedelta
) -> dict[uuid.UUID, dt.datetime]:
    """Per-PDP most-recent sale instant, derived from the ingested report mirror (spec 03 §6).

    A window's report evidences a sale within the trailing ``WINDOW_DAYS`` as of ``observed_at``,
    so only windows **no longer than** ``sale_window`` contribute — a 90-day report cannot prove a
    sale in the trailing 30. For each qualifying window pdpd takes the SKU's latest observation and,
    if it shows a positive sale, records ``observed_at`` as sale evidence; the returned instant is
    the most recent such evidence across windows. A SKU with no positive-sale observation in any
    qualifying window is absent from the result (absent means absent — never a zero sale).
    """
    max_days = int(sale_window.total_seconds() // 86400)
    windows = [w for w, days in WINDOW_DAYS.items() if days <= max_days]
    if not windows:
        return {}

    rows = db.scalars(
        select(MetricsObservation)
        .where(
            MetricsObservation.store_id == store_id,
            MetricsObservation.window.in_(windows),
        )
        .order_by(MetricsObservation.observed_at.desc(), MetricsObservation.id.desc())
    )

    # Latest observation per (pdp, window); rows arrive newest-first so the first seen wins.
    seen: set[tuple[uuid.UUID, str]] = set()
    sold_at: dict[uuid.UUID, dt.datetime] = {}
    for row in rows:
        key = (row.pdp_id, row.window)
        if key in seen:
            continue
        seen.add(key)
        if not _has_sale(row.kpis or {}):
            continue
        observed = _as_utc(row.observed_at)
        current = sold_at.get(row.pdp_id)
        if current is None or observed > current:
            sold_at[row.pdp_id] = observed
    return sold_at
