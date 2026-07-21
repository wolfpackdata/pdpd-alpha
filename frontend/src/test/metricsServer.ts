import { vi } from "vitest";

// An in-memory pdpd **metrics mirror** for the tracker tests.
//
// Like the version-store mock, this is deliberately more than a canned-response table: it enforces
// the property the surface is built on, so a component that violates it fails here rather than in
// production. That property is **fidelity** — every KPI in this file is either a figure a platform
// "reported" or an explicit absence. There is no code path below that fabricates a value, and
// `blankKpis()` exists precisely so tests can assert the surface says *why* a cell is empty rather
// than drawing a zero.

import type {
  Attribution,
  KpiDelta,
  PdpMetrics,
  Seat,
  StoreMetricsPage,
  StoreMetricsRow,
} from "../api/metrics";

export const STORE_ID = "store-1";

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

export function okDelta(kpi: string, current: number, baseline: number): KpiDelta {
  return {
    kpi,
    current,
    baseline,
    delta_pct: Number((((current - baseline) / baseline) * 100).toFixed(4)),
    state: "ok",
  };
}

export function moneyDelta(kpi: string, current: string, baseline: string): KpiDelta {
  const c = Number(current);
  const b = Number(baseline);
  return {
    kpi,
    current: { amount: current, currency_code: "USD" },
    baseline: { amount: baseline, currency_code: "USD" },
    delta_pct: Number((((c - b) / b) * 100).toFixed(4)),
    state: "ok",
  };
}

/** A KPI pdpd has a current figure for but no baseline — the honest partial signal. */
export function noBaselineDelta(kpi: string, current: number): KpiDelta {
  return { kpi, current, baseline: null, delta_pct: null, state: "not_enough_data" };
}

export const NO_ATTRIBUTION: Attribution = {
  mixed: false,
  version_ids: [],
  live_version_id: null,
  sole_version_id: null,
  interval_start: null,
  interval_end: null,
  segments: [],
};

export function attributedTo(versionId: string): Attribution {
  return {
    mixed: false,
    version_ids: [versionId],
    live_version_id: versionId,
    sole_version_id: versionId,
    interval_start: "2026-06-20T00:00:00+00:00",
    interval_end: "2026-07-20T00:00:00+00:00",
    segments: [
      {
        version_id: versionId,
        kind: "published",
        live_from: "2026-06-01T00:00:00+00:00",
        live_until: null,
        overlap_start: "2026-06-20T00:00:00+00:00",
        overlap_end: "2026-07-20T00:00:00+00:00",
        fraction: 1,
      },
    ],
  };
}

export function row(
  overrides: Partial<StoreMetricsRow> & Pick<StoreMetricsRow, "pdp_id" | "sku">,
): StoreMetricsRow {
  return {
    title: `Title for ${overrides.sku}`,
    url: `https://shop.example/products/${overrides.sku}`,
    tracked_reason: "sold_window",
    window: "30d",
    deltas: {},
    attribution: NO_ATTRIBUTION,
    current_source_report_id: "rpt-1",
    current_observed_at: "2026-07-20T00:00:00+00:00",
    computed_at: "2026-07-20T01:00:00+00:00",
    ...overrides,
  };
}

/** A tracked SKU nothing has been mirrored for yet — the "not enough data yet" row. */
export function untouchedRow(pdpId: string, sku: string): StoreMetricsRow {
  return row({
    pdp_id: pdpId,
    sku,
    deltas: {},
    current_source_report_id: null,
    current_observed_at: null,
    tracked_reason: "pdpd_published",
  });
}

export interface MetricsServer {
  /** Rows served per window. A window absent from this map serves an empty page. */
  byWindow: Record<string, StoreMetricsRow[]>;
  pdpMetrics: Record<string, PdpMetrics>;
  seats: Seat[];
  /** Flip to make every metrics read answer 403, exactly as the server-side gate does. */
  forbidden: boolean;
  /** Windows the surface actually asked the API for, in order. */
  requestedWindows: string[];
  /** Every store-metrics read, with the paging the surface actually asked for. */
  requestedPages: { window: string; limit: number; offset: number }[];
  visibilityCalls: { userId: string; visible: boolean }[];
}

export function installMetricsServer(init: Partial<MetricsServer> = {}): MetricsServer {
  const server: MetricsServer = {
    byWindow: {},
    pdpMetrics: {},
    seats: [],
    forbidden: false,
    requestedWindows: [],
    requestedPages: [],
    visibilityCalls: [],
    ...init,
  };

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const raw = typeof input === "string" ? input : input.toString();
    const url = new URL(raw, "http://localhost");
    const path = url.pathname;
    const method = (init?.method ?? "GET").toUpperCase();

    if (path === "/auth/session") {
      return json({ user_id: "u-1", email: "admin@example.com", csrf_token: "csrf-token" });
    }

    if (method === "GET" && /\/stores\/[^/]+\/pdps\/[^/]+\/metrics$/.test(path)) {
      if (server.forbidden) return json({ detail: "metrics access not granted" }, 403);
      const pdpId = path.split("/")[4];
      const detail = server.pdpMetrics[pdpId];
      if (!detail) return json({ detail: "PDP not found" }, 404);
      return json(detail);
    }

    if (method === "GET" && /\/stores\/[^/]+\/metrics$/.test(path)) {
      if (server.forbidden) return json({ detail: "metrics access not granted" }, 403);
      const window = url.searchParams.get("window") ?? "30d";
      server.requestedWindows.push(window);
      // Page like the real endpoint does. This mock used to hand back every row it held whatever
      // `limit` said, which made a >1-page store unrepresentable in tests — the exact blind spot
      // that let "Showing 200 of 200" ship over a 5,000-SKU catalog (issue #71). `total` is the
      // population; `rows` is a page of it; the two are never the same object.
      const all = server.byWindow[window] ?? [];
      const limit = Number(url.searchParams.get("limit") ?? 50);
      const offset = Number(url.searchParams.get("offset") ?? 0);
      server.requestedPages.push({ window, limit, offset });
      const rows = all.slice(offset, offset + limit);
      const page: StoreMetricsPage = {
        store_id: STORE_ID,
        window,
        limit,
        offset,
        total: all.length,
        has_more: offset + rows.length < all.length,
        rows,
      };
      return json(page);
    }

    if (method === "GET" && /\/stores\/[^/]+\/pdps\/[^/]+\/versions$/.test(path)) {
      return json([]);
    }

    if (method === "GET" && /\/stores\/[^/]+\/team$/.test(path)) {
      return json({
        store_id: STORE_ID,
        seats: server.seats,
        seat_count: server.seats.length,
        band: null,
      });
    }

    if (method === "POST" && /\/team\/[^/]+\/metrics-visibility$/.test(path)) {
      const userId = path.split("/")[4];
      const body = JSON.parse(String(init?.body ?? "{}")) as { metrics_visibility: boolean };
      server.visibilityCalls.push({ userId, visible: body.metrics_visibility });
      const seat = server.seats.find((s) => s.user_id === userId);
      if (!seat) return json({ detail: "no such seat" }, 404);
      seat.metrics_visibility = body.metrics_visibility;
      return json(seat);
    }

    return json({ detail: `unrouted ${method} ${path}` }, 404);
  });

  vi.stubGlobal("fetch", fetchMock);
  return server;
}
