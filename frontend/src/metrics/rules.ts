// The tracker's filter model — the rule builder behind the Filter button, and the three fixed hot
// filters. Pure, because "only negative-Δ SKUs" has to mean something exact.
//
// The one rule that carries the milestone's claim: **a gap never satisfies a numeric predicate.**
// A SKU whose Δ% pdpd could not compute is not "negative", is not "≥ 0", and is not "≤ 0" — it is
// unknown, and an unknown must not be swept into an answer about known values. Every comparison
// below short-circuits on `null` for exactly that reason.

import type { KpiCell } from "./cells";
import { sortValue } from "./cells";
import { isDeltaNegative, isDeltaPositive } from "./delta";

export type RuleField =
  | "sku"
  | "title"
  | "tracked_reason"
  | "revenue"
  | "units"
  | "traffic"
  | "d_revenue"
  | "d_units"
  | "d_traffic";

export type RuleOp = "is" | "is not" | "contains" | "≥" | "≤" | "is positive" | "is negative";

export interface Rule {
  field: RuleField;
  op: RuleOp;
  value: string;
}

export type RuleFieldType = "text" | "reason" | "num" | "delta";

export const RULE_FIELDS: { key: RuleField; label: string; type: RuleFieldType }[] = [
  { key: "sku", label: "SKU", type: "text" },
  { key: "title", label: "Item title", type: "text" },
  { key: "tracked_reason", label: "Tracked because", type: "reason" },
  { key: "revenue", label: "Revenue", type: "num" },
  { key: "units", label: "Units", type: "num" },
  { key: "traffic", label: "Visitors", type: "num" },
  { key: "d_revenue", label: "Revenue Δ%", type: "delta" },
  { key: "d_units", label: "Units Δ%", type: "delta" },
  { key: "d_traffic", label: "Visitors Δ%", type: "delta" },
];

export const OPS: Record<RuleFieldType, RuleOp[]> = {
  text: ["contains"],
  reason: ["is", "is not"],
  num: ["≥", "≤"],
  delta: ["is negative", "is positive", "≥", "≤"],
};

export const TRACKED_REASONS = ["sold_window", "pdpd_published"];

export function fieldType(field: RuleField): RuleFieldType {
  return RULE_FIELDS.find((f) => f.key === field)?.type ?? "text";
}

/** A rule with no value yet does nothing — it is a half-typed thought, not a filter. */
export function ruleActive(rule: Rule): boolean {
  if (rule.op === "is positive" || rule.op === "is negative") return true;
  return rule.value.trim() !== "";
}

/** The row shape the rules read. Kept structural so the module needs no React. */
export interface FilterableRow {
  sku: string | null;
  title: string | null;
  trackedReason: string | null;
  cells: Record<string, KpiCell | undefined>;
}

function numericFor(row: FilterableRow, field: RuleField): number | null {
  switch (field) {
    case "revenue":
    case "units":
    case "traffic":
      return sortValue(row.cells[field], "value");
    case "d_revenue":
      return sortValue(row.cells.revenue, "delta");
    case "d_units":
      return sortValue(row.cells.units, "delta");
    case "d_traffic":
      return sortValue(row.cells.traffic, "delta");
    default:
      return null;
  }
}

export function evalRule(rule: Rule, row: FilterableRow): boolean {
  if (!ruleActive(rule)) return true;
  const type = fieldType(rule.field);

  if (type === "text") {
    const haystack = (rule.field === "sku" ? row.sku : row.title) ?? "";
    return haystack.toLowerCase().includes(rule.value.trim().toLowerCase());
  }
  if (type === "reason") {
    const actual = row.trackedReason ?? "";
    return rule.op === "is not" ? actual !== rule.value : actual === rule.value;
  }

  const v = numericFor(row, rule.field);
  // The honesty short-circuit: an unknown satisfies no numeric predicate, in either direction.
  if (v == null) return false;
  switch (rule.op) {
    // A Δ the table renders as `0.0%` must not be swept into "is positive"/"is negative" — the
    // direction test is the SAME call the cell makes (`./delta`), so display and filter cannot
    // disagree about one number (issue #71). Raw-value fields keep the plain sign test: an epsilon
    // measured in percent means nothing against a revenue figure.
    case "is positive":
      return type === "delta" ? isDeltaPositive(v) : v > 0;
    case "is negative":
      return type === "delta" ? isDeltaNegative(v) : v < 0;
    case "≥": {
      const n = Number(rule.value);
      return Number.isFinite(n) ? v >= n : true;
    }
    case "≤": {
      const n = Number(rule.value);
      return Number.isFinite(n) ? v <= n : true;
    }
    default:
      return true;
  }
}

export function applyRules(rows: FilterableRow[], rules: Rule[]): FilterableRow[] {
  const active = rules.filter(ruleActive);
  if (active.length === 0) return rows;
  return rows.filter((row) => active.every((r) => evalRule(r, row)));
}

/** Free-text search across the identity columns — the toolbar's search box. */
export function matchesSearch(row: FilterableRow, q: string): boolean {
  const needle = q.trim().toLowerCase();
  if (!needle) return true;
  return `${row.sku ?? ""} ${row.title ?? ""}`.toLowerCase().includes(needle);
}

// --- the three fixed hot filters (build 1: not user-editable) ----------------------------------
export type HotFilter = "top50" | "gainers" | "decliners";

export const HOT_FILTERS: Record<HotFilter, { label: string; sort: { id: string; desc: boolean } }> =
  {
    top50: { label: "Top 50 by revenue", sort: { id: "revenue", desc: true } },
    gainers: { label: "Biggest gainers", sort: { id: "d_revenue", desc: true } },
    decliners: { label: "Biggest decliners", sort: { id: "d_revenue", desc: false } },
  };
