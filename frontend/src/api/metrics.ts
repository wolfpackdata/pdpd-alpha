// The metrics tracker's API layer (FR-7, spec 03 §6, spec 08 §6; issue #66) — the single place
// the ROI surfaces name their backend routes.
//
// Two things about this module are load-bearing, and both are the milestone's own claim:
//
// 1. **pdpd mirrors, it never computes a number the platform did not report.** Every value that
//    crosses this boundary is either something the platform said, or an explicit *absence*. There
//    is deliberately no default, no `?? 0`, and no coercion of `null` to a number anywhere below —
//    a missing figure stays `null` all the way to the cell that has to explain itself.
// 2. **Visibility is server-enforced.** A 403 here is a real permission answer, not a rendering
//    hint. {@link MetricsForbiddenError} exists so the surface can say *"an admin has to grant
//    you access"* rather than *"something went wrong"* — but hiding the tab is never the control.

import { ApiError } from "./editor";
import {
  pdpMetricsPath,
  storeMetricsPath,
  teamMetricsVisibilityPath,
  teamPath,
} from "./routes";

/** The trailing windows the platform's own reports cover (spec 03 §6). */
export const WINDOWS = ["30d", "90d", "365d"] as const;
export type MetricWindow = (typeof WINDOWS)[number];

/**
 * The KPI vocabulary pdpd has column semantics for. `conversion_rate` is read and shown in the
 * per-SKU detail; the tracker's fixed metric columns are the ruled three (revenue · units ·
 * visitors — the sketch's `traffic`).
 */
export const TRACKER_KPIS = ["revenue", "units", "traffic"] as const;
export type TrackerKpi = (typeof TRACKER_KPIS)[number];

/**
 * The honest Δ vocabulary, straight from `pdpd.stores.metrics_delta`:
 *
 * * `ok` — a real percentage against a real baseline.
 * * `not_enough_data` — one side is missing. **Never rendered as 0%.**
 * * `baseline_zero` — the baseline was genuinely zero, so a *percentage* is undefined. There is a
 *   change; there is no ratio. Saying "+∞%" or "0%" would both be lies.
 */
export type DeltaState = "ok" | "not_enough_data" | "baseline_zero";

/** Revenue crosses the wire as a money bag, never a float — the platform's currency is kept. */
export interface Money {
  amount: string;
  currency_code: string;
}

export type KpiValue = Money | number | null;

export interface KpiDelta {
  kpi: string;
  current: KpiValue;
  baseline: KpiValue;
  /** `null` whenever `state !== "ok"`. There is no other honest value. */
  delta_pct: number | null;
  state: DeltaState;
}

export interface AttributionSegment {
  version_id: string;
  kind: string;
  live_from: string;
  live_until: string | null;
  overlap_start: string;
  overlap_end: string;
  /** This version's share of the window's duration, 0–1 — evidence, never an apportioned number. */
  fraction: number;
}

export interface Attribution {
  /** True when the window's trailing interval spanned a publish or a revert. */
  mixed: boolean;
  version_ids: string[];
  live_version_id: string | null;
  /** The one version that earned the window — `null` when mixed or unknown. */
  sole_version_id: string | null;
  interval_start: string | null;
  interval_end: string | null;
  segments: AttributionSegment[];
}

export interface WindowDelta {
  window: string;
  observed_at: string | null;
  source_report_id: string | null;
  has_observation: boolean;
  /** KPIs the platform declared it could supply now / at t₀ — the *reason* a cell is blank. */
  supplied_kpis: string[];
  baseline_supplied_kpis: string[];
  kpis: KpiDelta[];
  attribution: Attribution;
}

export interface BaselineIdentity {
  captured: boolean;
  captured_at: string | null;
  sku: string | null;
  windows: string[];
}

export interface PdpMetrics {
  store_id: string;
  pdp_id: string;
  sku: string | null;
  title: string | null;
  url: string | null;
  tracked: boolean;
  /** `sold_window` | `pdpd_published` — why this SKU is in the measured population (R8). */
  tracked_reason: string | null;
  tracked_since: string | null;
  baseline: BaselineIdentity;
  windows: WindowDelta[];
}

export interface StoreMetricsRow {
  pdp_id: string;
  sku: string | null;
  title: string | null;
  url: string | null;
  tracked_reason: string | null;
  window: string;
  /** Keyed by KPI name. A KPI absent from this map is one nothing was reported for. */
  deltas: Record<string, KpiDelta>;
  attribution: Attribution;
  current_source_report_id: string | null;
  current_observed_at: string | null;
  computed_at: string;
}

export interface StoreMetricsPage {
  store_id: string;
  window: string;
  limit: number;
  offset: number;
  /**
   * The **measured** size of the tracked population for this window — the server's own `count(*)`,
   * not the length of `rows`. It exists because a surface that says "showing N of M" needs an M it
   * actually counted: for any store bigger than `limit`, `rows.length` is one page and reporting it
   * as the catalog size is a fabricated number, exactly like a fabricated `0%` (issue #71).
   */
  total: number;
  /** True when rows exist beyond this page. Derived from `total`, never inferred from `rows`. */
  has_more: boolean;
  rows: StoreMetricsRow[];
}

/**
 * The caller holds a seat but not the metrics grant (or no seat at all). A distinct type because
 * the surface owes a *specific* sentence here — "ask an admin" — and because conflating it with a
 * transport failure would invite a retry loop against a permission answer.
 */
export class MetricsForbiddenError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "MetricsForbiddenError";
  }
}

async function getJson<T>(path: string, fallback: string): Promise<T> {
  const res = await fetch(path, { headers: { Accept: "application/json" } });
  if (res.status === 403) {
    throw new MetricsForbiddenError(
      "Metrics are an admin surface. Ask an admin on this store to grant you access.",
    );
  }
  if (!res.ok) throw new ApiError(res.status, fallback);
  return (await res.json()) as T;
}

export async function fetchStoreMetrics(
  storeId: string,
  opts: { window?: string; limit?: number; offset?: number } = {},
): Promise<StoreMetricsPage> {
  return getJson<StoreMetricsPage>(
    storeMetricsPath(storeId, opts),
    "Couldn't load your metrics just now.",
  );
}

export async function fetchPdpMetrics(
  storeId: string,
  pdpId: string,
  windows?: string[],
): Promise<PdpMetrics> {
  return getJson<PdpMetrics>(
    pdpMetricsPath(storeId, pdpId, windows),
    "Couldn't load this SKU's metrics just now.",
  );
}

// --- the team grant --------------------------------------------------------------------------
export interface Seat {
  user_id: string;
  email: string | null;
  role: string;
  /** The server-enforced grant. For an admin this is moot — role already opens the surface. */
  metrics_visibility: boolean;
}

export interface TeamView {
  store_id: string;
  seats: Seat[];
  seat_count: number;
  band: string | null;
}

export async function fetchTeam(storeId: string): Promise<TeamView> {
  return getJson<TeamView>(teamPath(storeId), "Couldn't load your team just now.");
}

/**
 * Grant or revoke a member's metrics access. Admin-only and CSRF-gated on the server; this call
 * writes the very flag `require_metrics_visibility` reads, so it is a real permission change.
 */
export async function setMetricsVisibility(
  storeId: string,
  userId: string,
  visible: boolean,
  csrfToken: string,
): Promise<Seat> {
  const res = await fetch(teamMetricsVisibilityPath(storeId, userId), {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
      "X-CSRF-Token": csrfToken,
    },
    body: JSON.stringify({ metrics_visibility: visible }),
  });
  if (!res.ok) {
    const detail = await res
      .json()
      .then((b: { detail?: string }) => b.detail)
      .catch(() => null);
    throw new ApiError(res.status, detail ?? "Couldn't change that person's metrics access.");
  }
  return (await res.json()) as Seat;
}
