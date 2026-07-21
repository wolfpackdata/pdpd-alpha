import { describe, expect, it } from "vitest";

import { resolveCell } from "./cells";
import { applyRules, evalRule, matchesSearch, type FilterableRow, type Rule } from "./rules";

const known = (kpi: string, current: number, baseline: number) =>
  resolveCell(
    kpi,
    {
      [kpi]: {
        kpi,
        current,
        baseline,
        delta_pct: ((current - baseline) / baseline) * 100,
        state: "ok",
      },
    },
    { hasObservation: true },
  );

const unknown = (kpi: string) => resolveCell(kpi, {}, { hasObservation: true });

const winner: FilterableRow = {
  sku: "SKU-1",
  title: "Alpine Daypack 18L",
  trackedReason: "pdpd_published",
  cells: { revenue: known("revenue", 200, 100), units: known("units", 20, 10) },
};
const loser: FilterableRow = {
  sku: "SKU-2",
  title: "Granite Rain Shell",
  trackedReason: "sold_window",
  cells: { revenue: known("revenue", 50, 100), units: known("units", 5, 10) },
};
const blank: FilterableRow = {
  sku: "SKU-3",
  title: "Cinder Camp Moc",
  trackedReason: "pdpd_published",
  cells: { revenue: unknown("revenue"), units: unknown("units") },
};

describe("filter rules", () => {
  it("matches text rules on the identity columns", () => {
    const rule: Rule = { field: "title", op: "contains", value: "rain" };
    expect(evalRule(rule, loser)).toBe(true);
    expect(evalRule(rule, winner)).toBe(false);
  });

  it("filters on why a SKU is tracked", () => {
    const rule: Rule = { field: "tracked_reason", op: "is", value: "pdpd_published" };
    expect(applyRules([winner, loser, blank], [rule]).map((r) => r.sku)).toEqual([
      "SKU-1",
      "SKU-3",
    ]);
  });

  it("selects only-negative-Δ SKUs and does NOT sweep unknowns in", () => {
    const rule: Rule = { field: "d_revenue", op: "is negative", value: "" };
    const kept = applyRules([winner, loser, blank], [rule]).map((r) => r.sku);
    expect(kept).toEqual(["SKU-2"]);
    // The point: SKU-3's Δ is unknown, not negative. An unknown answers no numeric predicate.
    expect(evalRule(rule, blank)).toBe(false);
  });

  it("excludes an unknown from a ≥ rule too — in both directions", () => {
    expect(evalRule({ field: "revenue", op: "≥", value: "0" }, blank)).toBe(false);
    expect(evalRule({ field: "revenue", op: "≤", value: "0" }, blank)).toBe(false);
  });

  it("ANDs every active rule", () => {
    const rules: Rule[] = [
      { field: "d_units", op: "is positive", value: "" },
      { field: "title", op: "contains", value: "daypack" },
    ];
    expect(applyRules([winner, loser, blank], rules).map((r) => r.sku)).toEqual(["SKU-1"]);
  });

  it("treats a rule with no value yet as no filter at all", () => {
    const rules: Rule[] = [{ field: "title", op: "contains", value: "  " }];
    expect(applyRules([winner, loser, blank], rules)).toHaveLength(3);
  });

  it("searches SKU and title together", () => {
    expect(matchesSearch(winner, "sku-1")).toBe(true);
    expect(matchesSearch(winner, "granite")).toBe(false);
    expect(matchesSearch(winner, "")).toBe(true);
  });
});
