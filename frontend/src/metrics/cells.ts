// Cell resolution and formatting for the metrics tracker — pure, so the honesty rules are
// testable without a DOM.
//
// This module is where "never interpolate, estimate, extrapolate, or zero-fill" is actually
// enforced. Every path that could plausibly produce a number out of nothing returns a *state with
// a reason* instead. There is no branch below that turns an absence into a figure.

import type { KpiDelta, KpiValue, Money, StoreMetricsRow, WindowDelta } from "../api/metrics";
import * as copy from "./copy";
import { deltaDirection, type DeltaDirection } from "./delta";

/** How a KPI cell resolved. Four of these five are gaps — each with its own true reason. */
export type CellState =
  /** A real mirrored figure, and (for the Δ cell) a real percentage. */
  | "ok"
  /** pdpd has the KPI but no comparable pair — a partial signal, never a fabricated 0%. */
  | "not_enough_data"
  /** The baseline was genuinely zero: a change happened, a *ratio* does not exist. */
  | "baseline_zero"
  /** The platform never reported this KPI. A gap in the source. */
  | "unavailable"
  /** Nothing has been mirrored for this SKU/window at all. */
  | "no_observation";

export interface KpiCell {
  kpi: string;
  label: string;
  /** Exactly what the platform reported, or `null`. Never a substitute. */
  current: KpiValue;
  baseline: KpiValue;
  /** `null` unless `state === "ok"`. */
  deltaPct: number | null;
  state: CellState;
  /** A sentence the surface can show. `null` only when `state === "ok"`. */
  reason: string | null;
}

export const KPI_LABELS: Record<string, string> = {
  revenue: "Revenue",
  units: "Units",
  traffic: "Visitors",
  conversion_rate: "Conversion rate",
};

export function kpiLabel(kpi: string): string {
  return KPI_LABELS[kpi] ?? kpi;
}

export const WINDOW_LABELS: Record<string, string> = {
  "30d": "past 30 days",
  "90d": "past 90 days",
  "365d": "past 1 year",
};

export function windowLabel(window: string): string {
  return WINDOW_LABELS[window] ?? window;
}

export const WINDOW_BUTTONS: Record<string, string> = {
  "30d": "Past 30 days",
  "90d": "Past 90 days",
  "365d": "Past 1 year",
};

function isMoney(value: KpiValue): value is Money {
  return typeof value === "object" && value !== null && "amount" in value;
}

/**
 * Resolve one KPI cell from a delta bag.
 *
 * `hasObservation` and `suppliedKpis` are what let the three gaps stay distinct:
 *
 * * no observation at all → *not enough data yet* (nothing mirrored for this window);
 * * the KPI is absent from the bag → *unavailable* (the platform did not report it). When the
 *   platform's declared-capability list is known and excludes the KPI, the reason says so
 *   outright; otherwise it says it wasn't reported for this SKU. Both are gaps, never zeros.
 * * present but not comparable → the server's own `not_enough_data` / `baseline_zero`.
 */
export function resolveCell(
  kpi: string,
  deltas: Record<string, KpiDelta> | undefined,
  opts: { hasObservation: boolean; suppliedKpis?: string[] | null },
): KpiCell {
  const label = kpiLabel(kpi);
  const base: Omit<KpiCell, "state" | "reason"> = {
    kpi,
    label,
    current: null,
    baseline: null,
    deltaPct: null,
  };

  const delta = deltas?.[kpi];
  if (!delta) {
    if (!opts.hasObservation) {
      return { ...base, state: "no_observation", reason: copy.NO_OBSERVATION_REASON };
    }
    // The platform declared its capabilities and this KPI was not among them — the strongest,
    // most specific reason available. Otherwise: reported nothing for this SKU.
    const declared = opts.suppliedKpis;
    const reason =
      declared && !declared.includes(kpi)
        ? copy.NOT_SUPPLIED_REASON(label)
        : copy.NOT_REPORTED_REASON(label);
    return { ...base, state: "unavailable", reason };
  }

  const cell: Omit<KpiCell, "state" | "reason"> = {
    kpi,
    label,
    current: delta.current,
    baseline: delta.baseline,
    deltaPct: delta.state === "ok" ? delta.delta_pct : null,
  };
  if (delta.state === "ok") return { ...cell, state: "ok", reason: null };
  if (delta.state === "baseline_zero") {
    return { ...cell, state: "baseline_zero", reason: copy.BASELINE_ZERO_REASON(label) };
  }
  // not_enough_data: distinguish "no current figure" from "no baseline to compare against".
  const reason =
    cell.current == null ? copy.NO_OBSERVATION_REASON : copy.NO_BASELINE_REASON(label);
  return { ...cell, state: "not_enough_data", reason };
}

/** Resolve every tracker KPI for one store-level row. */
export function resolveRowCells(row: StoreMetricsRow, kpis: readonly string[]): KpiCell[] {
  const hasObservation = row.current_observed_at != null;
  return kpis.map((k) => resolveCell(k, row.deltas, { hasObservation }));
}

/** Resolve every KPI for one window of the per-SKU detail (where the capability list is known). */
export function resolveWindowCells(wd: WindowDelta, kpis: readonly string[]): KpiCell[] {
  const byKpi: Record<string, KpiDelta> = {};
  for (const k of wd.kpis) byKpi[k.kpi] = k;
  const declared = Array.from(new Set([...wd.supplied_kpis, ...wd.baseline_supplied_kpis]));
  return kpis.map((k) =>
    resolveCell(k, byKpi, {
      hasObservation: wd.has_observation,
      suppliedKpis: declared.length > 0 ? declared : null,
    }),
  );
}

// --- formatting --------------------------------------------------------------------------------
const decimal = new Intl.NumberFormat("en-US");

/**
 * A mirrored value, formatted. Returns `null` for an absent value — the caller must render a
 * reason, and there is deliberately no "—" fallback baked in here that could read as a figure.
 */
export function formatValue(value: KpiValue, kpi?: string): string | null {
  if (value == null) return null;
  if (isMoney(value)) {
    const amount = Number(value.amount);
    if (!Number.isFinite(amount)) return `${value.amount} ${value.currency_code}`;
    try {
      return new Intl.NumberFormat("en-US", {
        style: "currency",
        currency: value.currency_code,
        maximumFractionDigits: 2,
      }).format(amount);
    } catch {
      return `${value.amount} ${value.currency_code}`;
    }
  }
  if (typeof value === "number") {
    if (kpi === "conversion_rate") return `${(value * 100).toFixed(2)}%`;
    return decimal.format(value);
  }
  return String(value);
}

// The flat/up/down convention lives in `./delta` so the Δ *display* below and the Δ *predicates*
// in `./rules` cannot disagree about the same number (issue #71). Re-exported for callers that
// already reach for it here.
export { FLAT_EPSILON, deltaDirection, type DeltaDirection } from "./delta";

/** `+12.5%` / `−3.0%` / `0.0%`. The minus is U+2212, matching the sketch. */
export function formatDelta(pct: number): string {
  const dir = deltaDirection(pct);
  if (dir === "flat") return "0.0%";
  const sign = dir === "up" ? "+" : "−";
  return `${sign}${Math.abs(pct).toFixed(1)}%`;
}

export function deltaArrow(dir: DeltaDirection): string {
  if (dir === "flat") return "–";
  return dir === "up" ? "▲" : "▼";
}

// --- sorting -----------------------------------------------------------------------------------
/**
 * The magnitude a numeric sort compares, or `null` when there isn't one.
 *
 * `null` is not a small number — it is the absence of a number, so it must not sort *below* a
 * real −80%. {@link compareNullable} keeps every gap at the bottom in **both** directions, which
 * is the sorting-shaped version of the same honesty rule the cells enforce.
 */
export function sortValue(cell: KpiCell | undefined, of: "value" | "delta"): number | null {
  if (!cell) return null;
  if (of === "delta") return cell.deltaPct;
  const v = cell.current;
  if (v == null) return null;
  if (isMoney(v)) {
    const n = Number(v.amount);
    return Number.isFinite(n) ? n : null;
  }
  return typeof v === "number" ? v : null;
}

/** Sort comparator over possibly-absent numbers: gaps last, whichever way the column points. */
export function compareNullable(a: number | null, b: number | null, desc: boolean): number {
  if (a == null && b == null) return 0;
  if (a == null) return 1;
  if (b == null) return -1;
  const c = a - b;
  return desc ? -c : c;
}
