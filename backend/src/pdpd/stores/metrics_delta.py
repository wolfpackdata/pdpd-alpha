"""Trailing-window Δ% vs baseline and temporal version attribution (FR-7, spec 03 §6, issue #65).

This is the number the whole product exists to prove: *did this content change earn anything?*
The module joins three append-only primitives and answers it **honestly**, never inventing data.

* **Trailing window value.** The current mirror observation for a (PDP, window) — the latest
  snapshot pdpd read from the platform's own trailing 30/90/365 report (:mod:`pdpd.stores.metrics`).
* **Δ% vs the pre-edit baseline.** Per KPI, ``(current − baseline) / baseline × 100`` against the
  irreplaceable ``t₀`` snapshot (:mod:`pdpd.stores.metrics_baseline`). The arithmetic is exact
  (``Decimal``), and money compares on its amount only when the currency matches.
* **Version attribution.** *Which version earned this* resolves by a **temporal join** against the
  ``live_from`` / ``live_until`` chain (ADR 0002's second fixed property). An observation covers a
  trailing interval ``[observed_at − window, observed_at]``; that interval can span a publish (or a
  revert), so more than one version can have been live over it. pdpd cannot split the platform's
  single window aggregate across versions, so where the interval spans a publish it is marked
  **mixed** — the number is never silently credited to one version — while the temporal *segments*
  (which version was live for what fraction of the window) are reported so the honesty is legible.

**Honesty is the milestone's claim.** A window or KPI with no current value, or no baseline value,
reads as ``not_enough_data`` — never a zero-filled 0% and never an extrapolation. A KPI neither
side supplied is simply absent from the result. A baseline that is genuinely zero yields no ratio
(``baseline_zero``, ``delta_pct`` ``None``) rather than a division-by-zero or a fake ∞% — there is
a real change, but no meaningful *percentage* change, and pdpd says exactly that.

Everything here is **read-only and adapter-free**: it reaches no platform, only the store's own
append-only tables, so it is safe on the interactive path. For one SKU each lookup is index-shaped
(the mirror, the baseline, and the version chain are all anchored on ``pdp_id``); the store-wide
surface reads the precomputed :class:`~pdpd.db.models.metrics.MetricsRollup` instead
(:mod:`pdpd.stores.metrics_rollup`), so no interactive path is ever O(catalog) (spec 02 §4).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.normalized import REPORT_KPIS
from pdpd.db.models.metrics import MetricsObservation
from pdpd.db.models.versions import PdpVersion
from pdpd.stores import metrics as metrics_store
from pdpd.stores.metrics_baseline import metrics_baseline_for
from pdpd.stores.tracked_sku import WINDOW_DAYS

__all__ = [
    "DELTA_OK",
    "DELTA_NOT_ENOUGH_DATA",
    "DELTA_BASELINE_ZERO",
    "LIVE_KINDS",
    "KpiDelta",
    "AttributionSegment",
    "Attribution",
    "WindowDelta",
    "compute_delta",
    "attribute_interval",
    "attribute_observation",
    "window_delta",
    "pdp_deltas",
    "kpi_delta_payload",
    "attribution_payload",
    "window_delta_payload",
]

#: The Δ-state vocabulary. ``ok`` — a real percentage was computed. ``not_enough_data`` — the
#: current window or the baseline lacks the KPI, so no change can be stated (the honest gap, never
#: 0%). ``baseline_zero`` — the baseline value is genuinely zero, so a *percentage* change is
#: undefined (there is a change, but no ratio); ``delta_pct`` is ``None``.
DELTA_OK = "ok"
DELTA_NOT_ENOUGH_DATA = "not_enough_data"
DELTA_BASELINE_ZERO = "baseline_zero"

#: Version kinds that were ever live on a storefront and so participate in attribution. Mirrors
#: ``pdpd.stores.versions._LIVE_KINDS`` — drafts were never live, so they never earn a metric.
LIVE_KINDS = ("baseline", "published")

#: Δ% is rounded to four decimal places — enough to be exact for the integer/simple-ratio cases the
#: product shows, without implying spurious precision from the platform's own rounded figures.
_DELTA_QUANTUM = Decimal("0.0001")


def _as_utc(value: dt.datetime) -> dt.datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=dt.UTC)


def _magnitude(value: object) -> Decimal | None:
    """The numeric magnitude of a stored KPI value — money's ``amount``, or a bare number.

    Returns ``None`` for anything with no comparable magnitude (a missing value, a malformed money
    bag). Booleans are explicitly rejected: ``True``/``False`` are never a KPI figure.
    """
    if value is None:
        return None
    if isinstance(value, Mapping):  # money: {"amount": "...", "currency_code": "..."}
        amount = value.get("amount")
        if amount is None:
            return None
        try:
            return Decimal(str(amount))
        except (InvalidOperation, ValueError):
            return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return Decimal(str(value))
        except (InvalidOperation, ValueError):
            return None
    return None


def compute_delta(current: object, baseline: object) -> tuple[Decimal | None, str]:
    """Δ% of ``current`` vs ``baseline`` for one KPI, with the honest state (never 0%-for-missing).

    Returns ``(delta_pct, state)``. When either side is absent the state is
    :data:`DELTA_NOT_ENOUGH_DATA` and ``delta_pct`` is ``None`` — pdpd states no change it cannot
    compute. When both are money in **different** currencies the pair is not comparable, which is
    likewise ``not_enough_data``. A genuinely-zero baseline yields :data:`DELTA_BASELINE_ZERO` (no
    percentage is defined). Otherwise ``(current − baseline) / baseline × 100``, four-dp rounded.
    """
    if isinstance(current, Mapping) and isinstance(baseline, Mapping):
        if current.get("currency_code") != baseline.get("currency_code"):
            return None, DELTA_NOT_ENOUGH_DATA  # currencies differ — not a comparable pair
    cur = _magnitude(current)
    base = _magnitude(baseline)
    if cur is None or base is None:
        return None, DELTA_NOT_ENOUGH_DATA
    if base == 0:
        return None, DELTA_BASELINE_ZERO
    delta = (cur - base) / base * Decimal(100)
    return delta.quantize(_DELTA_QUANTUM), DELTA_OK


# --- result shapes ---------------------------------------------------------------------------
@dataclass(frozen=True)
class KpiDelta:
    """One KPI's trailing value, its pre-edit baseline, and the Δ% between them (or the honest gap).

    ``current`` and ``baseline`` are the stored values exactly as the platform reported them (a
    money bag ``{amount, currency_code}`` for revenue, a number otherwise), or ``None`` when absent.
    ``delta_pct`` is a ``Decimal`` percentage, or ``None`` when :attr:`state` is not ``ok``.
    """

    kpi: str
    current: object | None
    baseline: object | None
    delta_pct: Decimal | None
    state: str

    @property
    def has_data(self) -> bool:
        return self.state == DELTA_OK


@dataclass(frozen=True)
class AttributionSegment:
    """The sub-interval of a window during which one version was live — the "split" evidence.

    ``fraction`` is this version's share of the window's duration (0–1). It exists so a mixed
    window can be shown honestly ("version A was live 60% of the window") **without** the platform
    aggregate ever being apportioned to a version.
    """

    version_id: uuid.UUID
    kind: str
    live_from: dt.datetime
    live_until: dt.datetime | None
    overlap_start: dt.datetime
    overlap_end: dt.datetime
    fraction: float


@dataclass(frozen=True)
class Attribution:
    """Which version(s) earned a window's numbers — the temporal join over its trailing interval.

    ``version_ids`` are the versions live at any point in ``[interval_start, interval_end]``,
    oldest first. ``mixed`` is true when that is more than one — the interval spanned a publish or a
    revert,
    so the single window aggregate cannot be credited to one version. ``live_version_id`` is the
    version live at ``interval_end`` (the observed instant) — informative, but never the sole earner
    of a mixed window. An empty ``version_ids`` means pdpd had not captured the page over the
    interval (before its baseline): the honest "unknown", not a false attribution.
    """

    interval_start: dt.datetime | None
    interval_end: dt.datetime | None
    version_ids: tuple[uuid.UUID, ...]
    live_version_id: uuid.UUID | None
    mixed: bool
    segments: tuple[AttributionSegment, ...]

    @property
    def sole_version_id(self) -> uuid.UUID | None:
        """The one version that earned the window, or ``None`` when mixed or unknown."""
        return self.version_ids[0] if len(self.version_ids) == 1 else None

    @classmethod
    def unknown(cls) -> Attribution:
        """No interval to attribute (there is no observation for the window yet)."""
        return cls(
            interval_start=None,
            interval_end=None,
            version_ids=(),
            live_version_id=None,
            mixed=False,
            segments=(),
        )


@dataclass(frozen=True)
class WindowDelta:
    """A window's per-KPI Δ vs baseline plus the version attribution over its trailing interval.

    ``supplied_kpis`` / ``baseline_supplied_kpis`` are the **honesty record**: which KPIs the
    platform declared it could supply for this window, now and at ``t₀``. They are what keeps
    *"your platform does not report visitors"* distinct from *"visitors were zero"* — a surface
    that only saw the value bag could not tell those apart, and would be tempted to draw a 0%.
    """

    window: str
    kpis: tuple[KpiDelta, ...]
    attribution: Attribution
    observed_at: dt.datetime | None
    source_report_id: str | None
    supplied_kpis: tuple[str, ...] = ()
    baseline_supplied_kpis: tuple[str, ...] = ()

    @property
    def has_observation(self) -> bool:
        return self.observed_at is not None

    def kpi(self, name: str) -> KpiDelta | None:
        return next((k for k in self.kpis if k.kpi == name), None)


# --- version attribution (the temporal join) -------------------------------------------------
def attribute_interval(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID, start: dt.datetime, end: dt.datetime
) -> Attribution:
    """Which version(s) were live on this page over ``[start, end]`` — the temporal attribution.

    Validity is half-open ``[live_from, live_until)``: a version participates when
    ``live_from < end`` and ``(live_until IS NULL OR live_until > start)``, so a version that opened
    exactly at ``end`` or closed exactly at ``start`` contributes no overlap and is excluded. The
    query is anchored on the indexed ``(store_id, pdp_id)`` and is never a store-wide scan.
    """
    start = _as_utc(start)
    end = _as_utc(end)
    versions = list(
        db.scalars(
            select(PdpVersion)
            .where(
                PdpVersion.store_id == store_id,
                PdpVersion.pdp_id == pdp_id,
                PdpVersion.kind.in_(LIVE_KINDS),
                PdpVersion.live_from < end,
                (PdpVersion.live_until.is_(None)) | (PdpVersion.live_until > start),
            )
            .order_by(PdpVersion.live_from.asc(), PdpVersion.created_at.asc(), PdpVersion.id.asc())
        )
    )

    span = (end - start).total_seconds()
    segments: list[AttributionSegment] = []
    live_version_id: uuid.UUID | None = None
    for v in versions:
        v_from = _as_utc(v.live_from)
        v_until = _as_utc(v.live_until) if v.live_until is not None else None
        overlap_start = max(v_from, start)
        overlap_end = min(v_until, end) if v_until is not None else end
        if overlap_end <= overlap_start:
            continue  # a defensive guard — the SQL filter already excludes zero-overlap rows
        fraction = ((overlap_end - overlap_start).total_seconds() / span) if span > 0 else 0.0
        segments.append(
            AttributionSegment(
                version_id=v.id,
                kind=v.kind,
                live_from=v_from,
                live_until=v_until,
                overlap_start=overlap_start,
                overlap_end=overlap_end,
                fraction=fraction,
            )
        )
        # The version live at the observed instant (``end``): the last (highest live_from) whose
        # half-open validity covers it. Ordering is ascending, so the final match wins.
        if v_from <= end and (v_until is None or v_until > end):
            live_version_id = v.id

    version_ids = tuple(s.version_id for s in segments)
    return Attribution(
        interval_start=start,
        interval_end=end,
        version_ids=version_ids,
        live_version_id=live_version_id,
        mixed=len(version_ids) > 1,
        segments=tuple(segments),
    )


def attribute_observation(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID, observation: MetricsObservation
) -> Attribution:
    """Attribute one observation to its version(s) — its window fixes the trailing interval."""
    end = _as_utc(observation.observed_at)
    days = WINDOW_DAYS.get(observation.window)
    if days is None:  # an unknown window has no interval to attribute — honest unknown
        return Attribution.unknown()
    start = end - dt.timedelta(days=days)
    return attribute_interval(db, store_id=store_id, pdp_id=pdp_id, start=start, end=end)


# --- the per-SKU answer (live, index-shaped) -------------------------------------------------
def window_delta(
    db: DbSession, *, store_id: uuid.UUID, pdp_id: uuid.UUID, window: str
) -> WindowDelta:
    """One (PDP, window)'s Δ vs baseline and version attribution — computed live off the mirror.

    Index-shaped for a single SKU: the current mirror lookup, the baseline lookup, and the version
    attribution are each anchored on ``pdp_id``. A KPI present on neither the current window nor the
    baseline is absent from the result (absent means absent); one present on only one side reads as
    ``not_enough_data`` (a partial signal, never a fabricated 0%).
    """
    obs = metrics_store.current_observation(db, store_id=store_id, pdp_id=pdp_id, window=window)
    baseline = metrics_baseline_for(db, store_id=store_id, pdp_id=pdp_id)

    current_kpis: dict = dict(obs.kpis) if obs is not None and obs.kpis else {}
    baseline_kpis: dict = {}
    if baseline is not None and baseline.snapshot:
        raw = baseline.snapshot.get(window)
        if isinstance(raw, Mapping):
            baseline_kpis = dict(raw)

    # The declared-capability record, both sides. Sorted and narrowed to the fixed vocabulary so
    # the surface can say *why* a KPI is missing without inventing a value for it.
    supplied = sorted(set(obs.supplied_kpis or ()) & REPORT_KPIS) if obs is not None else []
    baseline_supplied: list[str] = []
    if baseline is not None and baseline.supplied_kpis:
        raw_supplied = baseline.supplied_kpis.get(window)
        if isinstance(raw_supplied, (list, tuple)):
            baseline_supplied = sorted(set(raw_supplied) & REPORT_KPIS)

    names = sorted((set(current_kpis) | set(baseline_kpis)) & REPORT_KPIS)
    kpis: list[KpiDelta] = []
    for name in names:
        cur = current_kpis.get(name)
        base = baseline_kpis.get(name)
        delta_pct, state = compute_delta(cur, base)
        kpis.append(
            KpiDelta(kpi=name, current=cur, baseline=base, delta_pct=delta_pct, state=state)
        )

    attribution = (
        attribute_observation(db, store_id=store_id, pdp_id=pdp_id, observation=obs)
        if obs is not None
        else Attribution.unknown()
    )
    return WindowDelta(
        window=window,
        kpis=tuple(kpis),
        attribution=attribution,
        observed_at=_as_utc(obs.observed_at) if obs is not None else None,
        source_report_id=obs.source_report_id if obs is not None else None,
        supplied_kpis=tuple(supplied),
        baseline_supplied_kpis=tuple(baseline_supplied),
    )


def pdp_deltas(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    windows: tuple[str, ...] = ("30d", "90d", "365d"),
) -> list[WindowDelta]:
    """Every requested window's Δ vs baseline for one PDP — the per-SKU metrics detail view."""
    return [window_delta(db, store_id=store_id, pdp_id=pdp_id, window=window) for window in windows]


# --- JSON payloads (shared by the rollup cache and the API surface) ---------------------------
# Pure transforms of the dataclasses above, so the precomputed rollup and the live per-SKU route
# render byte-for-byte the same shape. ``delta_pct`` becomes a JSON number (or ``null``); the
# precise ``Decimal`` stays available on the dataclass for callers that need exactness.
def kpi_delta_payload(kpi: KpiDelta) -> dict:
    return {
        "kpi": kpi.kpi,
        "current": kpi.current,
        "baseline": kpi.baseline,
        "delta_pct": float(kpi.delta_pct) if kpi.delta_pct is not None else None,
        "state": kpi.state,
    }


def attribution_payload(attribution: Attribution) -> dict:
    return {
        "mixed": attribution.mixed,
        "version_ids": [str(v) for v in attribution.version_ids],
        "live_version_id": (
            str(attribution.live_version_id) if attribution.live_version_id is not None else None
        ),
        "sole_version_id": (
            str(attribution.sole_version_id) if attribution.sole_version_id is not None else None
        ),
        "interval_start": (
            attribution.interval_start.isoformat()
            if attribution.interval_start is not None
            else None
        ),
        "interval_end": (
            attribution.interval_end.isoformat() if attribution.interval_end is not None else None
        ),
        "segments": [
            {
                "version_id": str(s.version_id),
                "kind": s.kind,
                "live_from": s.live_from.isoformat(),
                "live_until": s.live_until.isoformat() if s.live_until is not None else None,
                "overlap_start": s.overlap_start.isoformat(),
                "overlap_end": s.overlap_end.isoformat(),
                "fraction": s.fraction,
            }
            for s in attribution.segments
        ],
    }


def window_delta_payload(wd: WindowDelta) -> dict:
    return {
        "window": wd.window,
        "observed_at": wd.observed_at.isoformat() if wd.observed_at is not None else None,
        "source_report_id": wd.source_report_id,
        "has_observation": wd.has_observation,
        "supplied_kpis": list(wd.supplied_kpis),
        "baseline_supplied_kpis": list(wd.baseline_supplied_kpis),
        "kpis": [kpi_delta_payload(k) for k in wd.kpis],
        "attribution": attribution_payload(wd.attribution),
    }
