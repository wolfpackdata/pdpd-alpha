// The mobile client's copy — authored here from the server's machine-readable codes (D-023). The
// server never sends a merchant a sentence; it sends a `reason` code and the numbers, and this
// module turns a code into the words a person reads. A vocabulary sweep runs over the *rendered*
// DOM of the mobile screens (see vocabulary-sweep.test.tsx) and fails if a raw server code
// (a version `kind`, a job `state`, a provenance) reaches the merchant — so these strings are the
// ones under test, not server text.

/** The coded refusal the server-side mobile scope returns for an out-of-scope request. */
export const MOBILE_SCOPE_FORBIDDEN = "mobile_scope_forbidden";

/** The sentence for the mobile-scope refusal — "this isn't a phone job; do it on desktop". */
export function scopeRefusalCopy(): string {
  return "That isn't something the phone view can do — open pdpd on a desktop to make catalog edits.";
}

/** Turn a revert outcome status code (shared with publish) into the merchant's sentence. */
export function revertOutcomeCopy(status: string): string {
  switch (status) {
    case "published":
      return "Reverted. The live page is back to the version you chose.";
    case "already_reverted":
      return "Already on that version — nothing to change.";
    case "judge_blocked":
      return "Held for your review: reverting would change protected content on the live page.";
    case "your_page_changed":
      return "The live page changed since pdpd last saw it — reverting was paused so nothing is lost.";
    case "auto_reverted":
      return "The write didn't verify, so pdpd rolled it back. The live page is unchanged.";
    case "push_failed":
      return "The store didn't accept the write. Nothing changed on the live page.";
    default:
      return "The revert couldn't be completed. Nothing on the live page was changed.";
  }
}

/** Why a SKU is in the tracked population (R8) — from the server's `tracked_reason` code. */
export function trackedReasonCopy(reason: string | null): string {
  switch (reason) {
    case "sold_window":
      return "Has recent sales";
    case "pdpd_published":
      return "Published through pdpd";
    default:
      return "Tracked";
  }
}

/** A background job's state code → a short human label for the jobs view. */
export function jobStateCopy(state: string): string {
  switch (state) {
    case "pending":
      return "Queued";
    case "running":
      return "Running";
    case "paused":
      return "Paused";
    case "succeeded":
      return "Done";
    case "failed":
      return "Failed";
    default:
      return state;
  }
}

/**
 * A version's `kind` + `provenance` code → the merchant's label for a history card. The mobile
 * history renders this, never the raw code (D-023) — it mirrors the desktop version manager's
 * `versionLabel`: the client owns the words the merchant reads.
 */
export function versionKindCopy(kind: string, provenance: string): string {
  if (kind === "baseline") return "Original (before pdpd)";
  if (kind === "draft") return "Saved draft";
  if (provenance === "revert_of") return "Put back an earlier version";
  if (provenance === "verified_paste") return "You pasted this";
  return "Published by pdpd";
}

/** A job kind code → a human label. */
export function jobKindCopy(kind: string): string {
  switch (kind) {
    case "ingest":
      return "Catalog import";
    case "bulk":
      return "Bulk run";
    case "watch":
      return "Source watch";
    case "metrics":
      return "Metrics sweep";
    case "digest":
      return "Digest";
    case "lifetime":
      return "Maintenance";
    default:
      return kind;
  }
}
