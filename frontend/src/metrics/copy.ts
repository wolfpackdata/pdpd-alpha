// Every sentence the metrics tracker says, in one file — because on this surface the *wording* is
// the feature. FR-7's claim is that pdpd mirrors the platform's own reports and is never the
// system of record, so the hardest thing this screen does is decline to state a number.
//
// The rule these strings encode: **a gap is a sentence, never a zero.** "Not enough data yet",
// "your platform doesn't report this", and "the baseline was zero" are three *different* facts,
// and collapsing any of them into `0%` would be pdpd asserting something it does not know.

export const PAGE_TITLE = "Metrics";
export const PAGE_SUBTITLE = "catalog-wide tracker";

export const DELTA_NOTE = (windowLabel: string): string =>
  `Δ% = change vs the pre-edit baseline, over the ${windowLabel}`;

export const LOADING = "Loading your metrics…";
export const LOAD_ERROR = "Couldn't load your metrics just now. Your numbers are safe — try again.";

/** The 403 answer. The server decided this; the UI is only relaying it. */
export const FORBIDDEN_TITLE = "Metrics are an admin surface";
export const FORBIDDEN_BODY =
  "An admin on this store has to grant you access before you can see ROI numbers. " +
  "Hiding this screen isn't the control — the server refuses the data too.";

/** Nothing is tracked yet — not an error, and emphatically not a table of zeros. */
export const EMPTY_POPULATION_TITLE = "Nothing to measure yet";
export const EMPTY_POPULATION_BODY =
  "pdpd measures SKUs that sold in your tier's window, plus everything you've published through " +
  "pdpd. Once a report comes in — or you publish a page — this fills in.";

export const EMPTY_FILTERED = "No SKUs match the current filters.";

// --- the footer count ----------------------------------------------------------------------------
// The footer states a *population*, so it is held to the same rule as a KPI cell: pdpd may only say
// a number it measured. `total` is the server's own count over the tracked population; the number
// of rows on screen is a different fact and is named as one. When the store is bigger than one page
// the footer stops pretending the two are the same and says which of them the tools are acting on
// (issue #71 — a fabricated COUNT is the same defect class as a fabricated 0%).
const count = new Intl.NumberFormat("en-US");

/** Everything pdpd measures for this window is on screen — one honest number covers both. */
export const FOOTER_ALL_LOADED = (visible: number, total: number): string =>
  `Showing ${count.format(visible)} of ${count.format(total)} tracked SKUs`;

/** The store is larger than one page: three distinct numbers, none of them standing in for another. */
export const FOOTER_PARTIAL = (visible: number, loaded: number, total: number): string =>
  `Showing ${count.format(visible)} of ${count.format(loaded)} loaded rows — ` +
  `${count.format(total)} tracked SKUs in this store`;

export const PARTIAL_LOAD_NOTE = (loaded: number, total: number): string =>
  `pdpd has loaded the first ${count.format(loaded)} of ${count.format(total)} tracked SKUs. ` +
  "Sorting, filtering and search below apply to those rows only — they are not yet an answer " +
  "about the whole catalog, and pdpd won't present them as one.";

// --- the honest gaps ---------------------------------------------------------------------------
export const NOT_ENOUGH_DATA = "Not enough data yet";
export const UNAVAILABLE = "Unavailable";

export const NO_OBSERVATION_REASON =
  "pdpd hasn't mirrored a report for this SKU in this window yet.";
export const NOT_REPORTED_REASON = (label: string): string =>
  `Your platform didn't report ${label} for this SKU — pdpd won't guess at it.`;
export const NOT_SUPPLIED_REASON = (label: string): string =>
  `Your platform doesn't report ${label}. That's a gap in the source, not a zero.`;
export const NO_BASELINE_REASON = (label: string): string =>
  `There's no pre-edit ${label} to compare against, so there's no % change to state.`;
export const BASELINE_ZERO_REASON = (label: string): string =>
  `The pre-edit ${label} was zero, so a percentage change is undefined. The change is real; ` +
  "the ratio isn't.";

export const NO_BASELINE_TITLE = "No baseline captured";
export const NO_BASELINE_BODY =
  "pdpd captures the pre-edit numbers the first time a page is edited — on the free tier, at the " +
  "moment a paste is verified. Without that snapshot there is nothing to measure against.";

// --- attribution -------------------------------------------------------------------------------
export const MIXED_WINDOW =
  "This window spans more than one version, so the platform's single total can't be credited to " +
  "one of them. pdpd shows which version was live for how long instead of splitting the number.";
export const UNKNOWN_ATTRIBUTION =
  "pdpd hadn't captured this page over the window, so it can't say which version earned this.";

// --- the mirror --------------------------------------------------------------------------------
export const MIRROR_NOTE =
  "These figures are your platform's own report, mirrored exactly. pdpd is not the system of " +
  "record for them.";
export const SOURCE_REPORT = (reportId: string, observedAt: string): string =>
  `Mirrored from report ${reportId}, read ${observedAt}`;

// --- windows -----------------------------------------------------------------------------------
export const WINDOW_2Y_LABEL = "Past 2 years";
export const WINDOW_2Y_UNAVAILABLE =
  "Your platform's reports top out at a 365-day trailing window, so pdpd has no 2-year figure to " +
  "mirror. It won't extrapolate one.";
