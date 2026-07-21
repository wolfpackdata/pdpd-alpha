// The Δ% sign convention — **one** definition, consumed by both the cells that render a delta and
// the rules that filter on one (issue #71, F3).
//
// It used to live in two places: `cells.ts` treated |Δ| < 0.05 as flat and printed `0.0%`, while
// `rules.ts` tested the raw value with a strict `< 0`. A SKU at −0.02% therefore *displayed* as
// `0.0%` and still turned up under "is negative" — the table and the filter disagreeing about the
// same number. Neither number was fabricated, but the surface said two things about one fact, and
// on this screen the wording is the feature.
//
// So the epsilon lives here, and `deltaDirection` is the only thing anywhere that decides whether a
// delta is up, down, or flat. Display and predicate now cannot drift apart, because they are the
// same call.

/**
 * Below this magnitude a Δ reads as **flat**.
 *
 * This is not a fabrication: the platform's number is still the platform's number, and pdpd shows
 * it. It is a statement about *resolution* — a 0.02% move is not a direction, and calling it one
 * (in the table or in a filter) would be pdpd asserting a trend it cannot see.
 */
export const FLAT_EPSILON = 0.05;

export type DeltaDirection = "up" | "down" | "flat";

/** The one place a Δ% becomes a direction. Both the cell and the filter go through it. */
export function deltaDirection(pct: number): DeltaDirection {
  if (Math.abs(pct) < FLAT_EPSILON) return "flat";
  return pct > 0 ? "up" : "down";
}

/** `is positive` over a Δ% — true only for a delta the table itself renders as a rise. */
export function isDeltaPositive(pct: number): boolean {
  return deltaDirection(pct) === "up";
}

/** `is negative` over a Δ% — true only for a delta the table itself renders as a fall. */
export function isDeltaNegative(pct: number): boolean {
  return deltaDirection(pct) === "down";
}
