import { describe, expect, it } from "vitest";

import { formatDelta, resolveCell } from "./cells";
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

  // --- the display and the predicate must agree about one number (issue #71, F3) ---------------
  it("never puts a row the table renders as 0.0% into a decliners or gainers filter", () => {
    // A −0.02% move: real, mirrored, and below the resolution at which pdpd will call a direction.
    // The cell prints `0.0%`; before this fix the `is negative` rule tested the raw value with a
    // strict `< 0` and swept the very same row into "decliners".
    const flatDown: FilterableRow = {
      sku: "SKU-FLAT-DOWN",
      title: "Basalt Belt",
      trackedReason: "sold_window",
      cells: { revenue: known("revenue", 99.98, 100), units: known("units", 10, 10) },
    };
    const flatUp: FilterableRow = {
      sku: "SKU-FLAT-UP",
      title: "Basalt Buckle",
      trackedReason: "sold_window",
      cells: { revenue: known("revenue", 100.02, 100), units: known("units", 10, 10) },
    };

    expect(formatDelta(flatDown.cells.revenue!.deltaPct!)).toBe("0.0%");
    expect(formatDelta(flatUp.cells.revenue!.deltaPct!)).toBe("0.0%");

    const decliners: Rule = { field: "d_revenue", op: "is negative", value: "" };
    const gainers: Rule = { field: "d_revenue", op: "is positive", value: "" };
    expect(evalRule(decliners, flatDown)).toBe(false);
    expect(evalRule(gainers, flatUp)).toBe(false);

    // …and a real mover is still caught, so the fix is not just "return false".
    expect(applyRules([winner, loser, flatDown, flatUp], [decliners]).map((r) => r.sku)).toEqual([
      "SKU-2",
    ]);
    expect(applyRules([winner, loser, flatDown, flatUp], [gainers]).map((r) => r.sku)).toEqual([
      "SKU-1",
    ]);
  });

  it("keeps the plain sign test for raw-value fields — a percent epsilon means nothing there", () => {
    // `is positive` is not offered for raw fields in the UI, but the evaluator must still be sane:
    // $0.02 of revenue is a real, positive $0.02, not a rounding artefact of a percentage.
    const pennies: FilterableRow = {
      sku: "SKU-PENNY",
      title: "Penny Washer",
      trackedReason: "sold_window",
      cells: { revenue: known("revenue", 0.02, 100), units: known("units", 1, 1) },
    };
    expect(evalRule({ field: "revenue", op: "is positive", value: "" }, pennies)).toBe(true);
  });

  it("searches SKU and title together", () => {
    expect(matchesSearch(winner, "sku-1")).toBe(true);
    expect(matchesSearch(winner, "granite")).toBe(false);
    expect(matchesSearch(winner, "")).toBe(true);
  });
});
