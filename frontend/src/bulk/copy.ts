// Every sentence the bulk surface says, in one file — because on this surface the *wording* is
// most of the feature. A staged rollout is the one place pdpd writes to a merchant's storefront a
// thousand pages at a time, and the thing that makes that safe is that the screen says exactly what
// pdpd did, exactly what it will do, and exactly what it does not know.
//
// Four rules these strings encode:
//
// 1. **Merchant-native words only.** Never "judge", "agent", "commit", "deploy", "fan-out",
//    "bucket" as a verb, "exemplar", "escalation". The merchant has product pages, ranges of
//    products, a page they checked themselves, and a spending limit. `assertMerchantNative` below
//    is the enforcement, and `copy.test.ts` runs it over every string in this file.
// 2. **A sample is a sample.** Never "we checked everything", never "verified", never a tick that
//    could be read as coverage. §12.8 calls it a confidence sample precisely because it is not the
//    safety net, and the copy has to keep saying so.
// 3. **A gap is a sentence, never a zero.** An unmeasured rate is absent and explained; it is
//    never rendered as 0% or 100%.
// 4. **Spend above the limit is explained by the thing that paid for it.** See
//    `spendAgainstLimit` — the hardest sentence on this surface.

import type { Bucket, BucketPlan, CapWindow, Usage } from "../api/bulk";

// --- money ---------------------------------------------------------------------------------------
// Micro-USD in, dollars out. The server sends `*_display` strings for the figures it considers
// canonical and this mirrors that formatting for the ones it does not — it never *derives* an
// amount, only renders one.
const usd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
});
const count = new Intl.NumberFormat("en-US");

export function formatMicros(micros: number): string {
  return usd.format(micros / 1_000_000);
}

export function formatCount(n: number): string {
  return count.format(n);
}

export function pages(n: number): string {
  return `${count.format(n)} ${n === 1 ? "page" : "pages"}`;
}

// --- the wizard ----------------------------------------------------------------------------------
export const PAGE_TITLE = "Bulk edits";
export const PAGE_SUBTITLE = "roll one page's changes out across your catalog";

export const STEP_LABELS = {
  select: "Choose pages",
  evidence: "Check one page yourself",
  buckets: "Set the order",
  forecast: "Cost",
  run: "Roll out",
} as const;

export const SELECT_TITLE = "Which pages?";
export const SELECT_HELP =
  "pdpd works out which of your product pages match, and re-checks the match when the run " +
  "starts — so a page you add tomorrow is a page pdpd will ask you about, not one it quietly " +
  "includes.";
export const SELECTION_LABELS: Record<string, string> = {
  catalog: "Every product page",
  collection: "One collection",
  url_pattern: "Pages whose web address matches",
  title_pattern: "Pages whose title matches",
};
export const SELECTION_VALUE_LABEL: Record<string, string> = {
  collection: "Collection name",
  url_pattern: "Web address contains",
  title_pattern: "Title contains",
};
export const AUTOSAVED_NOTE = "Saved as you go — you can close this and come back.";
/**
 * The matched-pages count, **with the moment pdpd counted it**.
 *
 * This used to read *"N pages match right now"*. It was the one present-tense claim on the
 * surface that pdpd had not measured in the present: `snapshot_size` is the count taken when the
 * setup was saved, and reading the setup back re-resolves nothing — so a page added to the
 * catalog afterwards made the sentence quietly wrong. The count is still worth showing; what it
 * is not is current, so the sentence says when it was taken and stays in the past tense. The
 * catalog is re-checked when the run starts, which is what `SELECT_HELP` promises.
 */
export const MATCHED_PAGES = (n: number, measuredAtIso: string | null): string =>
  measuredAtIso
    ? `${pages(n)} matched when pdpd last counted, on ${new Date(measuredAtIso).toLocaleString()}`
    : `${pages(n)} matched when pdpd last counted`;
export const NAME_THIS_SETUP = "Save this setup under a name";
export const SAVED_SETUPS = "Your saved setups";

// --- the evidence gate ---------------------------------------------------------------------------
// The hard gate of §12.3. The copy has to make the merchant understand that this is not a
// formality, without using the word "gate".
export const EVIDENCE_TITLE = "Check one page yourself first";
export const EVIDENCE_BODY =
  "Edit one product page, publish it, then open it on your live store and look at it. pdpd " +
  "copies what you approved on that one page across the pages you chose — so it will not start " +
  "until you have seen one of them for real.";
export const EVIDENCE_PICK = "Which page did you check?";
// Only what the screen can actually do. It used to also offer "or paste its address on your live
// store" — a control that was never built, which left the merchant hunting for a field that does
// not exist. A promise the surface cannot keep is the same kind of untruth as a number pdpd did
// not measure.
export const EVIDENCE_PASTE_HELP =
  "Pick a page you've published through pdpd and opened on your live store.";
export const EVIDENCE_CONFIRM =
  "I opened this page on my live store and it looks the way I want the rest to look.";
export const EVIDENCE_CONFIRM_HELP =
  "pdpd can't see your store the way you can. This is you saying you looked.";
export const EVIDENCE_SUBMIT = "This is my checked page";
/**
 * What the gate says when pdpd has nothing to offer: no page in this selection has anything pdpd
 * published still live on it. That is a measured state of the store, and the merchant needs the
 * way out of it — not an empty dropdown they cannot get past.
 */
export const EVIDENCE_NO_CANDIDATES =
  "pdpd hasn't published anything that's still live on the pages you chose, so there's nothing " +
  "here yet for you to point at. Edit one of these pages, publish it, look at it on your live " +
  "store — then come back and it will be in this list.";
export const EVIDENCE_DONE = (whenIso: string | null): string =>
  whenIso
    ? `Checked by you on ${new Date(whenIso).toLocaleString()}.`
    : "Checked by you.";
export const EVIDENCE_STALE_TITLE = "That page has changed since you checked it";
export const EVIDENCE_STALE_BODY =
  "What's live on your checked page is no longer what you approved, so pdpd won't copy it. " +
  "Take another look and confirm it again.";

/** Every gate refusing right now, not just the first (issue #82). */
export const BLOCKED_TITLE = "Not ready to run yet";
export const BLOCKED_INTRO = (n: number): string =>
  n === 1 ? "One thing to sort out first:" : `${count.format(n)} things to sort out first:`;

/**
 * THE REFUSALS, IN THE MERCHANT'S WORDS.
 *
 * These used to be the server's own sentences, rendered verbatim. That is how the one screen a
 * *stuck* merchant reads came to be written in pdpd's machinery vocabulary: *"this run has no
 * verified **exemplar** … before anything **fans out**"*, *"this run has no **buckets** — **derive
 * its buckets** before starting it"*. Every flagged word is on this file's own
 * `FORBIDDEN_WORDS` list, and "derive its buckets" names an object and an action the interface
 * does not have — the step is *Set the order*, the things are *ranges*.
 *
 * So the server now sends a **code** beside each refusal (`run.blocked_codes`, position for
 * position with `blocked_reasons`), and the wording is this file's job. The server's sentence is
 * still there, for logs and for API clients that are not a storefront; nothing renders it to a
 * person.
 *
 * Each sentence says the same thing the refusal says and names the door out of it, because a
 * refusal a merchant cannot act on is a dead end.
 */
export const BLOCKED_REASONS: Record<string, string> = {
  evidence_missing:
    "You haven't checked a page yet. Edit one of these pages, publish it, open it on your live " +
    "store — then tell pdpd which one it was.",
  evidence_no_live_version:
    "The page you checked has nothing of yours live on it any more. Publish it again, look at " +
    "it, and confirm it.",
  evidence_changed:
    "The page you checked has changed since you looked at it, so pdpd won't copy it. Take " +
    "another look and confirm it again.",
  run_not_runnable:
    "This bulk edit isn't at a point pdpd can work from — it has either finished already or " +
    "hasn't been set up yet.",
  plan_absent: "pdpd hasn't worked out the ranges yet. Open “Set the order” and it will.",
  plan_covers_unapproved_pages:
    "The ranges pdpd worked out cover pages you never chose — your selection moved after they " +
    "were worked out. Open “Set the order” to do them again.",
  plan_stale:
    "The ranges pdpd worked out include pages your selection no longer matches. Open “Set the " +
    "order” to do them again.",
  checked_page_out_of_scope:
    "The page you checked isn't one of the pages you chose, so it doesn't tell pdpd anything " +
    "about them. Check one of these pages instead, or confirm a selection that includes it.",
  selection_unresolvable:
    "pdpd can't work out which pages this setup means, so it isn't guessing. Change the " +
    "selection and it will count them again.",
  plan_locked:
    "This bulk edit has already started, so its ranges and their order are the queue pdpd is " +
    "working through. They can't be changed while it runs.",
  run_control_not_applicable:
    "This bulk edit isn't at a point where that does anything — it has either finished or hasn't " +
    "started.",
};

/**
 * What the screen says when the server refuses with a code this build has no sentence for.
 *
 * Rendering the server's own string instead would be the defect this whole mechanism exists to
 * stop, and inventing a reason would be pdpd stating a finding it does not have. So it says the
 * true thing: pdpd is holding the run back, and this screen cannot put the reason into words.
 */
export const BLOCKED_UNKNOWN =
  "pdpd is holding this bulk edit back, and this screen doesn't have the reason in words it can " +
  "show you. Nothing has been published.";

/** The scope gate, with the counts the server measured — or without them when it sent none. */
export const SCOPE_GREW = (approved: number, now: number, added: number): string =>
  `${pages(added)} have joined your selection since you approved it — you approved ` +
  `${pages(approved)} and it now matches ${count.format(now)}. Look at the selection as it ` +
  `stands and confirm it before pdpd writes to anything.`;
export const SCOPE_GREW_UNCOUNTED =
  "Your selection has grown since you approved it. Look at it as it stands and confirm it " +
  "before pdpd writes to anything.";

/**
 * One refusal, in merchant words — from the code, never from the server's sentence.
 *
 * `resolution` is the server's own measured before/after count, so the scope sentence can carry
 * numbers pdpd took rather than numbers this file worked out. When it is absent the sentence is
 * simply shorter; it never fills the gap with an estimate.
 */
export function blockedReason(
  code: string,
  resolution?: { snapshot_size: number; size: number; added: number } | null,
): string {
  if (code === "scope_grew") {
    return resolution
      ? SCOPE_GREW(resolution.snapshot_size, resolution.size, resolution.added)
      : SCOPE_GREW_UNCOUNTED;
  }
  return BLOCKED_REASONS[code] ?? BLOCKED_UNKNOWN;
}

// --- buckets: ordering only ----------------------------------------------------------------------
export const BUCKETS_TITLE = "The order pdpd will work in";
export const BUCKETS_BODY =
  "pdpd groups your pages into ranges and works through them one range at a time, stopping " +
  "after each one so you can look. You can change the order. You can't change what's in a " +
  "range — the groups come from your own catalog, not from a setting.";
export const BUCKETS_ORDER_HINT = "Drag, or use the arrows, to change the order.";
export const MOVE_UP = "Move earlier";
export const MOVE_DOWN = "Move later";
export const BUCKET_FIRST_BADGE = "First";

/** §12.5's announced fallback. It is a value, never a silence. */
export const SIZE_FALLBACK_TITLE = "These ranges are just batches";
export const SIZE_FALLBACK_BODY =
  "pdpd couldn't find a grouping in your catalog that fits these pages, so it split them into " +
  "same-sized batches instead. They are not related to each other beyond their size.";

export const DIMENSION_LABELS: Record<string, string> = {
  collection: "collections",
  tag: "tags",
  url: "web address shape",
  product_type: "product type",
  vendor: "brand",
  template: "page template",
};

export function dimensionLabel(dimension: string): string {
  return DIMENSION_LABELS[dimension] ?? dimension;
}

/**
 * The two dimension lists, worded so they cannot read as contradicting each other (issue #82,
 * NB-4). They answer different questions, so the labels ask different questions.
 */
export const DIMENSIONS_CONSIDERED = "pdpd looked at";
export const DIMENSIONS_NOT_CONSIDERED = "pdpd stopped before";
export const DIMENSIONS_WITHOUT_DATA = "pdpd has no information about";
export const DIMENSIONS_NOT_CONSIDERED_HELP =
  "It found a grouping that worked before it got to these, so it isn't saying anything about " +
  "how they would have grouped your pages.";
export const DIMENSIONS_WITHOUT_DATA_HELP =
  "pdpd hasn't read these from your store, so it has no opinion about them either way.";

export const COVERAGE = (dimension: string, carrying: number, of: number): string =>
  `${dimensionLabel(dimension)} — ${count.format(carrying)} of ${pages(of)}`;

/**
 * A bucket's uncertainty, in merchant words — or an honest absence.
 *
 * `uncertainty` is the measured fraction of a range's pages on a different page template from the
 * page the merchant checked. `null` means pdpd could not read the checked page's template, and the
 * surface says exactly that instead of drawing a reassuring 0%.
 */
export function bucketConfidence(bucket: Bucket): string {
  if (bucket.uncertainty == null) {
    return "pdpd couldn't tell how much these pages resemble the page you checked";
  }
  const percent = Math.round(bucket.uncertainty * 100);
  if (percent === 0) return "every page here uses the same template as the page you checked";
  return `${percent}% of these pages use a different template from the page you checked`;
}

export function bucketHeading(bucket: Bucket): string {
  if (bucket.derivation === "size_fallback") return `Batch: ${bucket.value}`;
  return `${dimensionLabel(bucket.derivation)}: ${bucket.value}`;
}

/** The plan's own announcement, plus the fallback banner when it is one. Server words, kept. */
export function planAnnouncement(plan: BucketPlan): string {
  return plan.announcement;
}

// --- the forecast and the three doors ------------------------------------------------------------
export const FORECAST_TITLE = "What this will cost";
export const FORECAST_AT_MOST = (display: string, billable: number): string =>
  `At most ${display} — ${pages(billable)} at your rate.`;
export const FORECAST_UPPER_BOUND =
  "At most, because pdpd doesn't know yet which pages it will leave alone. Pages it skips cost " +
  "nothing, and neither do the pages it hands you for a spot-check.";
export const FORECAST_EVIDENCE_EXCLUDED =
  "The page you checked isn't in this — you already published it yourself.";
export const FORECAST_ALREADY_DONE = (n: number): string =>
  `${pages(n)} in this selection are already done from an earlier attempt and aren't charged again.`;
export const FORECAST_FITS = "This fits inside your spending limit.";

export const BREACH_TITLE = "This run would go past your spending limit";
export const BREACH_BODY = (bindingCap: string | null, pagesBefore: number | null): string => {
  const window = bindingCap === "monthly" ? "this month's" : "today's";
  if (pagesBefore == null) return `It would go past ${window} limit.`;
  return `pdpd would get through ${pages(pagesBefore)} before it hit ${window} limit and stopped.`;
};
export const DOORS_TITLE = "Three ways forward";
export const DOOR_LABELS: Record<string, string> = {
  pre_buy: "Add credit and run it all now",
  run_to_cap: "Run up to the limit",
  save_for_approval: "Save it and come back",
};
export const DOOR_UNAVAILABLE = "Not an option right now";
export const DOOR_UNAVAILABLE_HELP =
  "There isn't room under your limit for even one page, so this wouldn't get you anywhere.";

// --- always-visible spend, and the Usage section --------------------------------------------------
export const SPEND_TODAY_LABEL = "Spent today";
export const USAGE_TITLE = "Usage";
export const USAGE_SUBTITLE = "what you've spent, against which limits";
export const USAGE_TODAY = "Today";
export const USAGE_MONTH = "This month";
export const USAGE_ON_WHAT =
  "pdpd charges for one thing: a product page it published for you in a bulk run. Pages you " +
  "publish by hand are part of your plan, and pages a bulk run skips or hands you for a " +
  "spot-check cost nothing.";
export const USAGE_BALANCE = (display: string): string => `${display} of credit in hand`;
export const USAGE_BALANCE_HELP = "Credit never expires.";
export const USAGE_NO_LIMIT_TITLE = "Your spending limit is switched off";
export const USAGE_NO_LIMIT_BODY =
  "Someone on this store turned it off deliberately. Nothing will stop a bulk run on cost until " +
  "it's set again.";
export const PAGES_AFFORDABLE = (n: number): string => `Enough for about ${pages(n)} more today`;

/**
 * THE HARDEST SENTENCE ON THIS SURFACE (carried from unit 3 / D-022).
 *
 * After a pre-buy, a merchant can legitimately be shown *"spent $4.00 of your $2.00 limit"*. That
 * is not a bug and it is not a limit that failed: a spending limit brakes spend the merchant has
 * **not already paid for**, so credit bought inside the same window raises that window's ceiling
 * by exactly what was bought (ADR 0010). Rendered as a bare pair of numbers it reads as broken or
 * dishonest, so this function does three things and no more:
 *
 * * it states the two numbers pdpd measured — what was spent, and the limit that was set;
 * * it names the **funded** part as its own measured thing, because that is what accounts for the
 *   difference — and it is a figure from the ledger, not one this file works out;
 * * it says the limit is **back to its own number** in the next window, so nothing here can be
 *   read as "buying credit raised my limit". It did not. It raised one window's ceiling, once.
 *
 * It deliberately does not say the merchant "has" more limit, does not compute a new limit, and
 * does not congratulate anyone. `funded_micros` is zero on the overwhelming majority of stores, in
 * which case there is nothing to explain and the plain sentence is returned.
 */
export function spendAgainstLimit(win: CapWindow): string {
  const period = win.window === "monthly" ? "this month" : "today";
  const plain = `${win.spent_display} spent ${period}, against your ${win.cap_display} limit.`;
  if (win.funded_micros <= 0) return plain;
  const nextPeriod = win.window === "monthly" ? "Next month" : "Tomorrow";
  return (
    `${plain} ${win.funded_display} of that is covered by credit you bought ${period}, which is ` +
    `why the total can be higher than the limit itself — a limit holds back spending you haven't ` +
    `paid for yet. ${nextPeriod} the limit is back to your own ${win.cap_display}.`
  );
}

/** True when this window's numbers need the explanation above — i.e. there is funding to name. */
export function needsFundedExplanation(win: CapWindow): boolean {
  return win.funded_micros > 0;
}

/**
 * The always-visible indicator. One measured number and, when the pair would otherwise look
 * wrong, a short flag that routes to the full sentence rather than trying to be it.
 */
export function spendTodaySummary(usage: Usage): string {
  if (usage.caps_removed) return `${usage.daily.spent_display} spent today — no limit set`;
  return `${usage.daily.spent_display} of ${usage.daily.cap_display} today`;
}

export const FUNDED_BADGE = "includes credit you bought";

// --- the rollout ----------------------------------------------------------------------------------
export const RUN_TITLE = "Rolling out";
export const RUN_START = "Start";
export const RUN_CONTINUE = "I've looked — carry on";
export const RUN_STOP = "Stop";
export const RUN_STOP_HELP =
  "Stops after the page pdpd is on. Everything already published stays published, and the pages " +
  "it hasn't reached are untouched.";
export const RUN_WAITING_TITLE = "Paused for your look";
export const RUN_WAITING_BODY =
  "pdpd finished a range and stopped on purpose. Open a few of the pages it just did, on your " +
  "live store, before you carry on.";

export const RUN_STATE_LABELS: Record<string, string> = {
  pending_evidence: "Waiting for you to check a page",
  approved: "Ready to start",
  running: "Working",
  paused_between_buckets: "Paused for your look",
  stopped_at_cap: "Stopped at your spending limit",
  done: "Finished",
};

export const BUCKET_STATE_LABELS: Record<string, string> = {
  pending: "Not started",
  running: "Working now",
  // Carried from unit 2: a range the run ended inside is not "working now" and not "done".
  paused: "Stopped partway",
  done: "Done",
  skipped: "Skipped",
};

export function bucketStateLabel(state: string): string {
  return BUCKET_STATE_LABELS[state] ?? state;
}

export const COL_PUBLISHED = "Published";
export const COL_SKIPPED = "Left for you";
export const COL_FAILED = "Couldn't finish";
export const COL_REMAINING = "Not reached yet";
export const REMAINING_HELP =
  "pdpd hasn't got to these. They're untouched — not checked and passed, just untouched.";

export const CAP_HALT_TITLE = "Stopped at your spending limit";
export const CAP_HALT_BODY =
  "pdpd stopped one page before it would have gone over. The pages it didn't get to are saved " +
  "as their own setup — raise your limit or add credit, then run that.";

export const STOPPED_BY_YOU_TITLE = "You stopped this run";
export const STOPPED_BY_YOU_BODY =
  "Everything published before you stopped is live and charged for. The rest of the pages are " +
  "untouched and still in the list you approved.";

// --- the review bucket ---------------------------------------------------------------------------
export const REVIEW_TITLE = "Pages pdpd left for you";
export const REVIEW_BODY =
  "pdpd decided not to write to these. Your live pages are exactly as you left them — this is a " +
  "list to look at, not a list of failures.";
export const REVIEW_EMPTY = "pdpd didn't have to leave any pages for you in this run.";
export const REVIEW_COUNT = (n: number): string => `${pages(n)} to look at`;
/**
 * WHY PDPD LEFT A PAGE ALONE — WRITTEN HERE, FROM THE SERVER'S **CODE**.
 *
 * `ReviewPage.outcome` is a stable name from a closed set (`flagged_skipped`, `css_mismatch`,
 * `judge_failed`); `ReviewPage.detail` beside it is pdpd's own sentence for the same decision,
 * written for a log by the pipeline and, for a judge-blocked page, by the publish service. Those
 * sentences say *"so pdpd **bucketed** it instead of publishing to it"*, *"it shares 0.00 of its
 * **element profile**"*, *"**judge_blocked**: …"* — three words off this file's own
 * `FORBIDDEN_WORDS` list — and the surface used to render them verbatim under a merchant-facing
 * heading.
 *
 * Rewording the server's strings is not the fix: they are shared with the editor's publish
 * surface, and a reworded pass-through is still a pass-through — the next string written there
 * breaks it again. So the boundary is here, in the same shape as `BLOCKED_REASONS`: the code is
 * the contract, and the wording is this file's job.
 */
export const REVIEW_OUTCOME_LABELS: Record<string, string> = {
  flagged_skipped: "Nothing like the page you checked",
  css_mismatch: "Built with a different page template",
  judge_failed: "pdpd wasn't confident enough to publish it",
};
/** The same three, one sentence further: what it means, and that the live page is untouched. */
export const REVIEW_OUTCOME_DETAILS: Record<string, string> = {
  flagged_skipped:
    "This page is put together too differently from the page you checked for pdpd to treat it " +
    "the same way, so it left it as it was. Open it and decide for yourself.",
  css_mismatch:
    "It's built on a different page template, so what you approved on the page you checked says " +
    "nothing about how this one would come out. Open it and decide for yourself.",
  judge_failed:
    "pdpd couldn't satisfy itself that everything on this page came through the rewrite intact, " +
    "so it didn't publish it. Open it and decide for yourself.",
};
/**
 * An outcome this build has no wording for. It says the true thing and nothing more — the same
 * rule as `BLOCKED_UNKNOWN`, and for the same reason: the alternative is rendering the raw code
 * (`judge_failed` reads *"judge"* on a merchant's screen) or inventing a reason pdpd never gave.
 */
export const REVIEW_OUTCOME_UNKNOWN_LABEL = "pdpd left this one alone";
export const REVIEW_OUTCOME_UNKNOWN_DETAIL =
  "pdpd recorded why, in words this screen can't show you. Nothing on this page was changed.";
export function reviewOutcomeLabel(outcome: string): string {
  return REVIEW_OUTCOME_LABELS[outcome] ?? REVIEW_OUTCOME_UNKNOWN_LABEL;
}
export function reviewOutcomeDetail(outcome: string): string {
  return REVIEW_OUTCOME_DETAILS[outcome] ?? REVIEW_OUTCOME_UNKNOWN_DETAIL;
}

// --- the confidence sample -----------------------------------------------------------------------
// §12.8: "presented as a confidence sample, never as the safety net". Every string here is written
// so that no reading of it claims coverage.
export const SAMPLE_TITLE = "A spot-check, free";
export const SAMPLE_BODY = (size: number, published: number): string =>
  `pdpd picked ${pages(size)} out of the ${count.format(published)} it published for you to look ` +
  `at, and charged nothing for them. This is a sample — the other pages were not checked by hand ` +
  `by you or by pdpd.`;
export const SAMPLE_NOT_A_GUARANTEE =
  "Looking at these tells you what the run generally did. It does not tell you that every other " +
  "page is right.";
export const SAMPLE_EMPTY =
  "This run was too small for a spot-check sample. Open the pages it published and look at them.";
export const SAMPLE_WHY = "Picked because";
export const SAMPLE_STRATUM_LABELS: Record<string, string> = {
  per_bucket: "one from this range",
  per_template: "one on this page template",
  judge_near_miss: "pdpd was least sure about this one",
  largest_diff: "this page changed the most",
  top_revenue: "one of your best sellers",
  random: "picked at random",
};
/** A stratum this build has no wording for — named as unsaid, never as a raw server code. */
export const SAMPLE_STRATUM_UNKNOWN =
  "pdpd recorded why it picked this one, in words this screen can't show you";
export function stratumLabel(stratum: string): string {
  return SAMPLE_STRATUM_LABELS[stratum] ?? SAMPLE_STRATUM_UNKNOWN;
}
export const SAMPLE_STRATA_ABSENT = (labels: string[]): string =>
  `No page was picked for: ${labels.join(", ")}. pdpd doesn't record whether that's because ` +
  `nothing qualified or because the sample filled up first, so it isn't saying.`;

// --- the run's own quality number ------------------------------------------------------------------
// The tier-1/tier-2 split is an internal economics metric (NFR D2), not something to put in front
// of a merchant in those words. What a merchant is owed is "how often did pdpd need a second look",
// and an absent number when nothing has been checked yet.
export const QUALITY_TITLE = "How often pdpd needed a second look";
export function qualityLine(tier1OnlyRate: number | null, judged: number): string {
  if (tier1OnlyRate == null || judged === 0) {
    return "pdpd hasn't checked any pages in this run yet, so there's nothing to report here.";
  }
  const secondLook = Math.round((1 - tier1OnlyRate) * 100);
  return `pdpd took a second look at ${secondLook}% of the ${pages(judged)} it checked in this run.`;
}

// --- error states ---------------------------------------------------------------------------------
export const LOADING = "Loading…";
export const LOAD_ERROR = "Couldn't load this bulk action just now. Nothing has changed — try again.";

/**
 * THE ANTI-ABUSE GUARDRAIL, IN THE MERCHANT'S WORDS — and honest about what it is (issue #90).
 *
 * The server pauses activity that arrives at abuse-level volume and answers with a **code**
 * (`fair_use_pause`), never a sentence (D-023). This is that sentence. Two things it must do and one
 * it must never: it says pdpd paused this for a moment and it costs nothing, it says try again
 * shortly — and it **never impersonates a spending limit**. A guardrail is a backstop against abuse,
 * not the merchant's own money brake, and a message that read like a cap would tell them their
 * spending stopped this when their spending had nothing to do with it. So this copy names neither a
 * limit nor a charge nor a balance — `guardrailPause.test`-style sweeps pin exactly that.
 */
export const GUARDRAIL_PAUSE_TITLE = "Just a moment";
export const GUARDRAIL_PAUSE_BODY =
  "That came through faster than pdpd expected, so it paused for a few seconds as a safety check. " +
  "Nothing was charged and nothing changed — wait a moment and try again.";

// --- the merchant-native vocabulary check ---------------------------------------------------------
/**
 * Words this surface may never say. Enforced over every export in this module by `copy.test.ts`,
 * so the rule is a test rather than a review note.
 *
 * They fall into two groups. The first is pdpd's internal machinery — a merchant does not have
 * agents, judges or fan-outs, and naming them makes the tool the subject of the sentence instead
 * of their store. The second is coverage language: "verified", "guaranteed", "checked everything"
 * are claims the confidence sample explicitly does not make (§12.8).
 */
export const FORBIDDEN_WORDS = [
  "agent",
  "judge",
  "commit",
  "deploy",
  "fan-out",
  "fan out",
  "exemplar",
  "escalation",
  "escalated",
  "tier 1",
  "tier 2",
  "bucket",
  "guarantee",
  "guaranteed",
  "we verified",
  "fully checked",
  "checked everything",
  "all pages are correct",
];

/** Returns the forbidden words a string uses. Empty means the string is merchant-native. */
export function forbiddenWordsIn(text: string): string[] {
  const haystack = text.toLowerCase();
  return FORBIDDEN_WORDS.filter((word) => haystack.includes(word));
}
