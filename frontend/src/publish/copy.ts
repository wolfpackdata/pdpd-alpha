// Merchant-native copy for the publish surfaces (design 01 §4/§5/§6).
//
// UI copy speaks e-commerce operator. It never says "deploy" (publish), "commit" (version),
// "judge" (safety check), or "agent" (nobody sees the word). The voice is dead straight around
// anything that touches a live page: no jokes, no emoji, no apology padding, no system-voice
// passive ("an error has occurred").
//
// Bad news is safety-first and two-register (design 01 §6): say what is true about the store
// *first* ("your live site is untouched"), then what happened. That ordering is the point — the
// merchant's first question is always whether their storefront is broken right now.

/** Words that must never reach a merchant's screen. Asserted by `copy.test.ts`. */
export const BANNED_TERMS = ["judge", "agent", "commit", "deploy"] as const;

export function findJargon(text: string): string[] {
  const lower = text.toLowerCase();
  return BANNED_TERMS.filter((term) => lower.includes(term));
}

// --- the precondition ---------------------------------------------------------------------------
export const MAPPING_BLOCK_TITLE = "Tell pdpd where your description lives";
export const MAPPING_BLOCK_CTA = "Set up field mapping";

// --- write authorization (D-013) -----------------------------------------------------------------
export const CONSENT_TITLE = "One-time authorization to publish to your store";
export const CONSENT_BODY =
  "Up to now pdpd has only read your store. Publishing writes to it, so it needs your explicit " +
  "go-ahead — limited to the fields you mapped. pdpd never touches your theme, your design, or " +
  "your product titles.";
export const CONSENT_CTA = "Authorize publishing";

// --- publish -------------------------------------------------------------------------------------
export const PUBLISH_CTA = "Publish to my store";
export const PUBLISHING = "Publishing…";

/** The hard-fail override: deliberately hostile, per-product, typed out in full. */
export const OVERRIDE_PHRASE = "PUBLISH ANYWAY";
export const OVERRIDE_PROMPT =
  `pdpd found something on this page it can't prove survived. If you're sure, type ` +
  `${OVERRIDE_PHRASE} and tell pdpd why. This applies to this one product only.`;
export const OVERRIDE_REASON_LABEL = "Why publish it anyway?";
export const OVERRIDE_CTA = "Publish this one anyway";

/**
 * The soft-fail acknowledgement. A soft finding never stops the publish (spec 01 §6: it warns,
 * one click to accept, logged), so by the time the merchant sees it the page is live — the click
 * clears the warning, it does not authorize anything.
 */
export const SOFT_ACCEPT_CTA = "Got it — I've read this";

// --- outcomes ------------------------------------------------------------------------------------
export const YOUR_PAGE_CHANGED_TITLE = "Your live page changed since pdpd last read it";
export const YOUR_PAGE_CHANGED_BODY =
  "Someone edited this page outside pdpd. Nothing has been published. Take a look at what's " +
  "live now, then decide whether to publish your version over it.";
export const YOUR_PAGE_CHANGED_RELOAD = "Show me what's live now";

export const SUCCESS_TITLE = "Published";
export const SUCCESS_BODY =
  "Your page carries everything it did before, plus your changes.";
export const SHOW_CHANGES = "Show me what changed";

// --- the free path -------------------------------------------------------------------------------
export const FREE_COPY_CTA = "Copy my description";
export const FREE_COPY_FAILED =
  "Your browser wouldn't let pdpd reach the clipboard. Select the text below and copy it yourself.";
export const FREE_INSTRUCTIONS_TITLE = "Paste it into your store";
export const FREE_CHECKING = "Reading your live page…";
export const FREE_KEEP_WORKING_HINT =
  "Nothing has been recorded yet — your version is safe here either way.";
