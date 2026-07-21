import { describe, expect, it } from "vitest";

import type { KpiDelta, WindowDelta } from "../api/metrics";
import {
  compareNullable,
  deltaDirection,
  formatDelta,
  formatValue,
  resolveCell,
  resolveWindowCells,
  sortValue,
} from "./cells";
import * as copy from "./copy";

// The honesty rules, tested where they actually live. Every case below is one the milestone's
// claim turns on: *pdpd never interpolates, estimates, extrapolates or zero-fills*, so each
// absence has to survive as an absence all the way to the cell.

describe("resolveCell — the honest gaps", () => {
  const bag = (delta: KpiDelta) => ({ [delta.kpi]: delta });

  it("passes a real Δ through as ok", () => {
    const cell = resolveCell(
      "units",
      bag({ kpi: "units", current: 150, baseline: 100, delta_pct: 50, state: "ok" }),
      { hasObservation: true },
    );
    expect(cell.state).toBe("ok");
    expect(cell.deltaPct).toBe(50);
    expect(cell.reason).toBeNull();
  });

  it("reads a KPI absent from the bag as unavailable, never zero", () => {
    const cell = resolveCell("traffic", {}, { hasObservation: true });
    expect(cell.state).toBe("unavailable");
    expect(cell.current).toBeNull();
    expect(cell.deltaPct).toBeNull();
    expect(cell.reason).toContain("Visitors");
  });

  it("names the platform's declared capability when it excludes the KPI", () => {
    const cell = resolveCell("traffic", {}, {
      hasObservation: true,
      suppliedKpis: ["revenue", "units"],
    });
    expect(cell.state).toBe("unavailable");
    expect(cell.reason).toBe(copy.NOT_SUPPLIED_REASON("Visitors"));
  });

  it("reads a SKU with nothing mirrored as no_observation, not as a zero row", () => {
    const cell = resolveCell("revenue", {}, { hasObservation: false });
    expect(cell.state).toBe("no_observation");
    expect(cell.reason).toBe(copy.NO_OBSERVATION_REASON);
  });

  it("keeps a current-without-baseline figure but states no Δ", () => {
    const cell = resolveCell(
      "units",
      bag({ kpi: "units", current: 40, baseline: null, delta_pct: null, state: "not_enough_data" }),
      { hasObservation: true },
    );
    expect(cell.state).toBe("not_enough_data");
    expect(cell.current).toBe(40); // the mirrored figure survives — only the ratio is unknown
    expect(cell.deltaPct).toBeNull();
    expect(cell.reason).toBe(copy.NO_BASELINE_REASON("Units"));
  });

  it("refuses a percentage against a zero baseline rather than inventing one", () => {
    const cell = resolveCell(
      "units",
      bag({ kpi: "units", current: 9, baseline: 0, delta_pct: null, state: "baseline_zero" }),
      { hasObservation: true },
    );
    expect(cell.state).toBe("baseline_zero");
    expect(cell.deltaPct).toBeNull();
    expect(cell.reason).toContain("undefined");
  });

  it("never lets a non-ok state carry a percentage through", () => {
    // Even if a server ever sent one, the cell drops it — `state` is the authority.
    const cell = resolveCell(
      "units",
      bag({ kpi: "units", current: 1, baseline: null, delta_pct: 999, state: "not_enough_data" }),
      { hasObservation: true },
    );
    expect(cell.deltaPct).toBeNull();
  });
});

describe("resolveWindowCells", () => {
  const wd: WindowDelta = {
    window: "30d",
    observed_at: "2026-07-20T00:00:00+00:00",
    source_report_id: "rpt-1",
    has_observation: true,
    supplied_kpis: ["revenue", "units"],
    baseline_supplied_kpis: ["revenue", "units"],
    kpis: [{ kpi: "units", current: 150, baseline: 100, delta_pct: 50, state: "ok" }],
    attribution: {
      mixed: false,
      version_ids: [],
      live_version_id: null,
      sole_version_id: null,
      interval_start: null,
      interval_end: null,
      segments: [],
    },
  };

  it("marks a platform-missing KPI unavailable with the platform's own reason", () => {
    const cells = resolveWindowCells(wd, ["revenue", "units", "traffic"]);
    const traffic = cells.find((c) => c.kpi === "traffic");
    expect(traffic?.state).toBe("unavailable");
    expect(traffic?.reason).toBe(copy.NOT_SUPPLIED_REASON("Visitors"));
    // revenue WAS declared but this SKU carried no row for it — a different, weaker reason.
    const revenue = cells.find((c) => c.kpi === "revenue");
    expect(revenue?.reason).toBe(copy.NOT_REPORTED_REASON("Revenue"));
  });
});

describe("formatting", () => {
  it("formats money from the platform's own currency, never a bare float", () => {
    expect(formatValue({ amount: "1234.50", currency_code: "USD" })).toBe("$1,234.50");
  });

  it("returns null for an absent value so the caller must state a reason", () => {
    expect(formatValue(null)).toBeNull();
  });

  it("signs a Δ and uses a true minus", () => {
    expect(formatDelta(12.34)).toBe("+12.3%");
    expect(formatDelta(-3)).toBe("−3.0%");
    expect(formatDelta(0)).toBe("0.0%");
  });

  it("calls a near-zero Δ flat rather than up or down", () => {
    expect(deltaDirection(0.01)).toBe("flat");
    expect(deltaDirection(1)).toBe("up");
    expect(deltaDirection(-1)).toBe("down");
  });
});

describe("sorting keeps absences out of the ranking", () => {
  it("yields null — not 0 — for a cell with no figure", () => {
    const cell = resolveCell("traffic", {}, { hasObservation: true });
    expect(sortValue(cell, "value")).toBeNull();
    expect(sortValue(cell, "delta")).toBeNull();
  });

  it("sorts a gap last in BOTH directions", () => {
    expect(compareNullable(null, -80, false)).toBeGreaterThan(0);
    expect(compareNullable(null, -80, true)).toBeGreaterThan(0);
    expect(compareNullable(5, null, true)).toBeLessThan(0);
  });
});
