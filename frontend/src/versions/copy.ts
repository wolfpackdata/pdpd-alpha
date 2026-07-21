// Merchant-native copy for the Version Manager (design 01 §4/§5/§6, design 04 §D).
//
// This surface is where the version store meets a merchant, and the version store's vocabulary is
// the wrong vocabulary. Nothing here says "commit", "deploy", "judge", or "agent" — a version is a
// **version**, publishing is **publishing**, and the safety checks are **checks**. `copy.test.ts`
// asserts that against `BANNED_TERMS`, so a slip is a failing test rather than a style note.
//
// Two rules shape the wording of everything below:
//
// * **Two-register bad news** (design 01 §6): say what is true about the store *first* ("your
//   live site is untouched"), then what happened. A merchant looking at a failed revert wants to
//   know whether their storefront is broken right now, not what pdpd attempted.
// * **A revert is an addition, not an erasure.** History never rewinds, so the copy never implies
//   it does. "Put this version back" — not "roll back", not "undo", and never "restore your
//   history", which would suggest the intervening versions went somewhere.

import { BANNED_TERMS, findJargon } from "../publish/copy";

export { BANNED_TERMS, findJargon };

// --- the surface -----------------------------------------------------------------------------
export const PAGE_TITLE = "Version history";
export const PAGE_SUBTITLE =
  "Every product pdpd has changed on your store, and every version of it. Nothing here is ever " +
  "deleted — putting an older version back adds it to the top of the list.";

export const SEARCH_LABEL = "Search these products";
export const SEARCH_PLACEHOLDER = "SKU, title, or URL";

export const COL_PRODUCT = "Product";
export const COL_SKU = "SKU";
export const COL_LAST_CHANGED = "Last changed";
export const COL_CHANGES = "Changes";
export const COL_VERSIONS = "Versions";

export const VIEW_LIVE = "View live page";
export const LOADING_LIST = "Loading your changed products…";
export const LOADING_HISTORY = "Loading this page's versions…";

/** The empty state (design 04 §D) — an invitation, not a dead end. */
export const EMPTY_TITLE = "pdpd hasn't changed anything on this store yet";
export const EMPTY_BODY =
  "Once you publish a change to a product page, it shows up here with every version pdpd has " +
  "of it — including how the page looked before pdpd touched it.";
export const EMPTY_CTA = "Open the editor";

export const SEARCH_EMPTY = "No changed products match that search.";
// Why a row is sitting above the list out of date order: the merchant followed a link to it, and
// it is further down a list this screen shows one page of. Saying so beats an unexplained row.
export const FOCUS_PINNED = "The page you opened";
export const LIST_ERROR = "Couldn't load your changed products just now. Try again in a moment.";

// --- versions ---------------------------------------------------------------------------------
export const VERSIONS_LABEL = "Versions";
export const LIVE_BADGE = "Live now";

/** The baseline always exists, so a changed product always has at least two entries to choose. */
export const BASELINE_LABEL = "Before pdpd (original)";

export function versionLabel(kind: string, provenance: string): string {
  if (kind === "baseline") return BASELINE_LABEL;
  if (kind === "draft") return "Saved draft";
  if (provenance === "revert_of") return "Put back an earlier version";
  if (provenance === "verified_paste") return "You pasted this yourself";
  return "Published by pdpd";
}

/** What the merchant sees in a batch tag. A run is one thing they did, so it reads as one thing. */
export function bulkRunLabel(bulkRunId: string): string {
  return `Part of a batch (${bulkRunId.slice(0, 8)})`;
}

export const TAGS_LABEL = "Labels";

// --- row actions --------------------------------------------------------------------------------
export const PREVIEW = "Preview";
export const PREVIEW_HINT = "Opens this version in a new tab, in your store's own styling";
export const PREVIEW_LOADING = "Opening…";
export const PREVIEW_BLOCKED =
  "Your browser blocked the new tab. Allow pop-ups for pdpd and try again — nothing on your " +
  "store was changed.";
export const PREVIEW_ERROR = "Couldn't open that version just now. Nothing on your store changed.";
export const REVERT = "Put this version back";
export const MORE_ACTIONS = "More actions";
export const GO_TO_METRICS = "See how this product is doing";
/** M5 owns the tracker; until then the entry exists and says so honestly rather than 404-ing. */
export const METRICS_PLACEHOLDER =
  "Performance tracking arrives in the next release. When it does, this opens straight to this " +
  "product's numbers.";
export const EDIT_THIS_VERSION = "Edit this version";
export const EDIT_THIS_VERSION_HINT = "Opens it in the editor as your working copy";

export const SHOW_DIFF = "Show me what changed";
export const HIDE_DIFF = "Hide what changed";
export const DIFF_LOADING = "Working out what changed…";
export const DIFF_EMPTY = "These two versions are identical — nothing changed between them.";
export const DIFF_COMPARE_TO = "Compared with";

// --- the revert confirmation ----------------------------------------------------------------------
export const REVERT_CONFIRM_TITLE = "Put this version back on your store?";

/**
 * The confirmation body. It states the three things a merchant would otherwise have to guess, and
 * every one of them is a structural guarantee rather than a promise this screen is making up:
 * the older version is re-published (never a rewind), it costs nothing, and images and video pdpd
 * added stay put — removing an asset is always its own separate act.
 */
export const REVERT_CONFIRM_BODY =
  "This puts the older wording back on your live product page and adds it to the top of this " +
  "page's history — nothing in the list is removed. It costs no credits, and any images or " +
  "video pdpd added stay where they are.";
export const REVERT_CONFIRM_CTA = "Yes, put it back";
export const REVERT_CANCEL = "Cancel";
export const REVERTING = "Putting your page back…";

export const REVERT_SUCCESS_TITLE = "Your page is back to that version";
export const REVERT_SUCCESS_BODY =
  "The older wording is live again, and it's been added to the top of this page's history. The " +
  "versions in between are still here — nothing was deleted.";
export const ALREADY_REVERTED_TITLE = "That version is already live";
export const ALREADY_REVERTED_BODY =
  "Your page already shows exactly this wording, so pdpd left it alone.";

// --- the run-scope variant ----------------------------------------------------------------------
export const REVERT_RUN = "Put this whole batch back";
export const REVERT_RUN_CONFIRM_TITLE = "Put every page in this batch back?";
export function revertRunConfirmBody(pageCount: number): string {
  const pages = pageCount === 1 ? "1 product page" : `${pageCount} product pages`;
  return (
    `This puts the earlier wording back on ${pages} — every page this batch changed. Each one ` +
    "gets a new entry at the top of its history; nothing is deleted, and it costs no credits."
  );
}
export const REVERT_RUN_CTA = "Yes, put the batch back";
export const REVERT_RUN_RUNNING = "Putting your pages back…";
export const REVERT_RUN_PROGRESS = "Batch progress";
export function revertRunProgress(job: {
  pages: number;
  reverted: number;
  already_reverted: number;
  failed: number;
}): string {
  const done = job.reverted + job.already_reverted;
  return `${done} of ${job.pages} pages put back`;
}
export const REVERT_RUN_DONE = "Batch finished";
export function revertRunDoneBody(job: { reverted: number; failed: number }): string {
  if (job.failed === 0) return "Every page in the batch is back to its earlier version.";
  const failed = job.failed === 1 ? "1 page needs" : `${job.failed} pages need`;
  return (
    `The rest of the batch is back to its earlier version. ${failed} your decision — pdpd left ` +
    "them exactly as they were."
  );
}

// --- failures -------------------------------------------------------------------------------------
/**
 * A blocked revert. The safety checks are invisible on the way in (spec 01 §10), so the only time
 * a merchant meets one here is when it found something — which makes the store-state sentence
 * matter more, not less.
 */
export const REVERT_BLOCKED_TITLE = "Your live page is untouched — pdpd stopped this";
export const REVERT_BLOCKED_BODY =
  "Putting that version back would have dropped something your page needs. Nothing was changed. " +
  "Here's what pdpd found:";

export const PAGE_CHANGED_TITLE = "Your live page changed since pdpd last read it";
export const PAGE_CHANGED_BODY =
  "Someone edited this page outside pdpd. Nothing has been changed. Take a look at what's live " +
  "now, then decide whether to put the older version back over it.";

export const REVERT_FAILED_TITLE = "Your live site is untouched — that didn't go through";
export const CONSENT_REQUIRED_TITLE = "One-time authorization to publish to your store";
export const CONSENT_REQUIRED_BODY =
  "Putting a version back writes to your store, so it needs the same one-time go-ahead " +
  "publishing does. You can grant it from the editor's publish panel.";

// --- the unsaved-working-copy warning [PROPOSED — delegated edge case] -----------------------------
export const UNSAVED_WIP_TITLE = "You have unsaved work in the editor";
export const UNSAVED_WIP_BODY =
  "Opening this version replaces what you're working on in the editor. Your published pages and " +
  "everything in this history are unaffected.";
export const UNSAVED_WIP_CTA = "Open it anyway";

// --- formatting ------------------------------------------------------------------------------------
/** Dates read the way a merchant reads them — never an ISO stamp on a merchant-facing surface. */
export function formatStamp(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

export function formatDay(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}
