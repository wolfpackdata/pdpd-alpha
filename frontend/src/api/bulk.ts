// The bulk surface's API layer (FR-6, spec 01 §12/§15; issue #78) — the single place the
// staged-rollout screens name their backend routes.
//
// Three things about this module are load-bearing, and all three are the milestone's own claims:
//
// 1. **The server is the gate, not the button.** `canFanOut` and `blockedReasons` come from the
//    server's own refusal, and every mutating call below can still be refused with a 409. The UI
//    disables what the server would reject; it never *decides* what the server would allow.
// 2. **pdpd derives buckets; the merchant orders them.** There is deliberately no `createBucket`,
//    `editBucket` or `splitBucket` in this file. `reorderBuckets` is the whole vocabulary.
// 3. **No number is computed here.** Every micro-USD figure, page count, rate and forecast
//    crosses the wire already measured. There is no arithmetic in this module and none in the
//    components that read it beyond formatting — a client-side total is a second source of truth,
//    and the merchant is the one who finds the two disagreeing.

import { ApiError } from "./editor";
import { blockedReason } from "../bulk/copy";
import {
  billingCapsPath,
  billingCheckoutPath,
  billingUsagePath,
  bulkAutosavePath,
  bulkRunBucketOrderPath,
  bulkRunBucketsPath,
  bulkRunContinuePath,
  bulkRunEvidenceCandidatesPath,
  bulkRunEvidencePath,
  bulkRunForecastPath,
  bulkRunPath,
  bulkRunReportPath,
  bulkRunReviewPath,
  bulkRunSamplePath,
  bulkRunStartPath,
  bulkRunStopPath,
  bulkRunsPath,
  bulkSavedActionsPath,
} from "./routes";

function mutatingHeaders(csrfToken: string): HeadersInit {
  return {
    "Content-Type": "application/json",
    Accept: "application/json",
    "X-CSRF-Token": csrfToken,
  };
}

/**
 * The header a pdpd refusal carries: **which** gate refused, as a stable name.
 *
 * The response's `detail` is pdpd's own sentence — written for a log, and full of the words this
 * surface may not say (*exemplar*, *fan out*, *derive its buckets*). This layer used to render it
 * straight to the merchant, which is how the screens a stuck merchant reads ended up in pdpd's
 * machinery vocabulary. It is the code that crosses the wire as a contract.
 */
const REFUSAL_CODE_HEADER = "X-PDPD-Refusal";

/**
 * A refusal in merchant words. **Nothing here renders the server's sentence to a person.**
 *
 * A refusal pdpd named gets `copy`'s wording for that name; anything else gets this call's own
 * fallback, which is written in the same voice. The body is deliberately not read: a `detail`
 * string reaching a screen is the defect, not the safety net.
 */
function refusalMessage(res: Response, fallback: string): string {
  const code = res.headers.get(REFUSAL_CODE_HEADER);
  return code ? blockedReason(code) : fallback;
}

async function getJson<T>(path: string, fallback: string): Promise<T> {
  const res = await fetch(path, { headers: { Accept: "application/json" } });
  if (!res.ok) throw new ApiError(res.status, refusalMessage(res, fallback));
  return (await res.json()) as T;
}

async function sendJson<T>(
  path: string,
  csrfToken: string,
  body: unknown,
  fallback: string,
  method: "POST" | "PUT" = "POST",
): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: mutatingHeaders(csrfToken),
    body: JSON.stringify(body ?? {}),
  });
  if (!res.ok) throw new ApiError(res.status, refusalMessage(res, fallback));
  return (await res.json()) as T;
}

// --- target selection & saved actions (spec 01 §12.1/§12.2) --------------------------------------
/** The four target selections of §12.1. There is no fifth, and no free-text query. */
export const SELECTION_KINDS = ["catalog", "collection", "url_pattern", "title_pattern"] as const;
export type SelectionKind = (typeof SELECTION_KINDS)[number];

export interface SelectionRule {
  kind: SelectionKind | string;
  value: string | null;
}

export interface SavedAction {
  id: string;
  status: "autosave" | "named" | "run_snapshot" | string;
  label: string | null;
  exemplar_version_id: string | null;
  rule: SelectionRule;
  /** Pages the rule resolved to when it was saved — a count pdpd took, never an estimate. */
  snapshot_size: number;
  /**
   * When `snapshot_size` was counted. The read re-resolves nothing, so this is the only thing
   * that makes the count sayable: the surface names the moment pdpd counted instead of implying
   * the number describes the catalog as it stands now.
   */
  snapshot_resolved_at: string | null;
  saved_at: string;
  cost_estimate_at_save: Record<string, unknown> | null;
}

export async function fetchAutosave(storeId: string): Promise<SavedAction | null> {
  return getJson<SavedAction | null>(
    bulkAutosavePath(storeId),
    "Couldn't load your last bulk setup.",
  );
}

export async function saveAutosave(
  storeId: string,
  rule: SelectionRule,
  csrfToken: string,
): Promise<SavedAction> {
  return sendJson<SavedAction>(
    bulkAutosavePath(storeId),
    csrfToken,
    { rule },
    "Couldn't save your setup.",
    "PUT",
  );
}

export async function fetchSavedActions(storeId: string): Promise<SavedAction[]> {
  return getJson<SavedAction[]>(
    bulkSavedActionsPath(storeId),
    "Couldn't load your saved bulk actions.",
  );
}

export async function nameCurrentSetup(
  storeId: string,
  label: string,
  csrfToken: string,
): Promise<SavedAction> {
  return sendJson<SavedAction>(
    bulkSavedActionsPath(storeId),
    csrfToken,
    { label },
    "Couldn't save this setup under a name.",
  );
}

// --- the run and its gates -----------------------------------------------------------------------
export interface EvidenceStatus {
  complete: boolean;
  /** The page has changed since it was verified — the approval no longer describes what is live. */
  stale: boolean;
  exemplar_version_id: string | null;
  exemplar_pdp_id: string | null;
  verified_at: string | null;
  approved_by: string | null;
  live_version_id: string | null;
  /** pdpd's own sentence, for a log. Nothing renders it to a merchant — see `reason_code`. */
  reason: string | null;
  /** Which refusal `reason` is. The surface writes its own sentence from this. */
  reason_code: string | null;
}

export interface ScopeResolution {
  size: number;
  snapshot_size: number;
  added: number;
  removed: number;
  changed: boolean;
  resolved_at: string;
}

export interface BulkRun {
  id: string;
  state:
    | "pending_evidence"
    | "approved"
    | "running"
    | "paused_between_buckets"
    | "stopped_at_cap"
    | "done"
    | string;
  saved_bulk_action_id: string;
  evidence: EvidenceStatus;
  resolution: ScopeResolution | null;
  can_fan_out: boolean;
  blocked_reason: string | null;
  /**
   * Every gate refusing right now, **in pdpd's own words** — the surface shows them all, not the
   * first one (issue #82), but it does not show *these*: they are written for a log and name
   * machinery a merchant does not have. `blocked_codes` is what gets rendered.
   */
  blocked_reasons: string[];
  /** The same refusals, position for position, as stable names the surface has wording for. */
  blocked_codes: string[];
  scope_confirmation_required: boolean;
  bucket_derivation_required: boolean;
  scope_confirmed_at: string | null;
  /**
   * A person pressed Stop on this run — **measured at the transition, not worked out here.**
   *
   * The surface used to infer it from `state === "done" && some bucket has pages left`, which is
   * false for a Stop on the last page of the last bucket: every bucket settles, and a run the
   * merchant stopped reads as a clean finish. The server writes the fact when the stop happens
   * (`bulk_run.totals["stopped_by_user"]`) and sends it here. A claim about what the human did is
   * the human's own fact, read rather than guessed at.
   */
  stopped_by_user: boolean;
  job_id: string | null;
}

export async function openRun(
  storeId: string,
  savedActionId: string,
  csrfToken: string,
): Promise<BulkRun> {
  return sendJson<BulkRun>(
    bulkRunsPath(storeId),
    csrfToken,
    { saved_bulk_action_id: savedActionId },
    "Couldn't open this bulk action.",
  );
}

export async function fetchRun(storeId: string, runId: string): Promise<BulkRun> {
  return getJson<BulkRun>(bulkRunPath(storeId, runId), "Couldn't load this bulk action.");
}

/** A page the merchant can offer as the one they checked — the gate's own list of answers. */
export interface EvidenceCandidate {
  version_id: string;
  pdp_id: string;
  title: string | null;
  url: string | null;
  published_at: string;
}

/**
 * The pages this run's gate would accept, read from the server.
 *
 * The gate asks *"which page did you check?"*, and until this existed the screen had nothing to
 * offer in reply — the control was empty, so the step could not be completed at all. The server
 * builds the list from the gate's own conditions, which is why the client does no filtering of
 * its own: a list assembled here would be a second opinion about what the gate allows.
 */
export async function fetchEvidenceCandidates(
  storeId: string,
  runId: string,
): Promise<EvidenceCandidate[]> {
  return getJson<EvidenceCandidate[]>(
    bulkRunEvidenceCandidatesPath(storeId, runId),
    "Couldn't load the pages you could offer as the one you checked.",
  );
}

/**
 * The evidence gate. `approved` is always sent true here because the caller has ticked the
 * attestation — the server refuses `false` with a 400, which is what makes the checkbox a
 * statement the merchant made rather than a formality the client filled in.
 */
export async function approveEvidence(
  storeId: string,
  runId: string,
  exemplarVersionId: string,
  csrfToken: string,
): Promise<BulkRun> {
  return sendJson<BulkRun>(
    bulkRunEvidencePath(storeId, runId),
    csrfToken,
    { exemplar_version_id: exemplarVersionId, approved: true },
    "Couldn't record your verification.",
  );
}

// --- buckets: derived by pdpd, ordered by the merchant (spec 01 §12.5) --------------------------
export interface Bucket {
  id: string;
  derivation: string;
  value: string;
  user_order: number;
  size: number;
  /**
   * Fraction of this bucket's pages on a different template from the evidence page — measured.
   * `null` when the evidence page's template is unknown: an unmeasurable number is absent here,
   * never a fabricated 0.
   */
  uncertainty: number | null;
  state: "pending" | "running" | "paused" | "done" | "skipped" | string;
}

export interface BucketPlan {
  derivation: string;
  /** True when these are size tranches, not a natural break. The UI must say so (§12.5). */
  size_fallback: boolean;
  announcement: string;
  notes: string[];
  /** Dimensions pdpd holds any measured value for in this selection. */
  dimensions_with_data: string[];
  /** Dimensions pdpd holds no data for at all — named as absent, never as a negative finding. */
  dimensions_without_data: string[];
  /** Dimensions pdpd actually weighed as a split for this plan. */
  dimensions_considered: string[];
  /** Had data, never weighed — the search stopped first. What "pdpd stopped before …" means. */
  dimensions_not_considered: string[];
  coverage: Record<string, number>;
  coverage_of: number;
  total_pages: number;
  buckets: Bucket[];
}

export async function deriveBuckets(
  storeId: string,
  runId: string,
  csrfToken: string,
): Promise<BucketPlan> {
  return sendJson<BucketPlan>(
    bulkRunBucketsPath(storeId, runId),
    csrfToken,
    {},
    "Couldn't work out the ranges for this selection.",
  );
}

export async function fetchBuckets(storeId: string, runId: string): Promise<Bucket[]> {
  return getJson<Bucket[]>(bulkRunBucketsPath(storeId, runId), "Couldn't load the ranges.");
}

/**
 * The one thing a merchant may change about a bucket: where it sits in the queue.
 *
 * There is no counterpart that changes what a bucket *contains*, here or on the server. Spec 01
 * §12.5 is explicit — "the user orders them, never defines them" — and the API surface is the
 * enforcement of that, not a convention this file follows.
 */
export async function reorderBuckets(
  storeId: string,
  runId: string,
  bucketIds: string[],
  csrfToken: string,
): Promise<Bucket[]> {
  return sendJson<Bucket[]>(
    bulkRunBucketOrderPath(storeId, runId),
    csrfToken,
    { bucket_ids: bucketIds },
    "Couldn't save that order.",
  );
}

// --- the forecast and the three doors (spec 01 §12.4) --------------------------------------------
export const DOOR_KINDS = ["pre_buy", "run_to_cap", "save_for_approval"] as const;
export type DoorKind = (typeof DOOR_KINDS)[number];

export interface Door {
  kind: DoorKind | string;
  /** False when this door leads nowhere — e.g. no cap headroom for even one page. */
  available: boolean;
  headline: string;
  pages_now: number | null;
  pages_remaining: number | null;
  credit_needed_micros: number | null;
  price_micros: number | null;
}

export interface RunForecast {
  run_id: string;
  tier: string | null;
  billable_pages: number;
  plan_pages: number;
  already_settled_pages: number;
  evidence_page_excluded: boolean;
  unit_price_micros: number;
  unit_price_display: string;
  forecast_micros: number;
  forecast_display: string;
  sample_budget_pages: number;
  forecast_after_sample_micros: number;
  balance_micros: number;
  caps_removed: boolean;
  daily_cap_micros: number;
  daily_spent_micros: number;
  monthly_cap_micros: number;
  monthly_spent_micros: number;
  /** Credit pre-bought inside each window. It is why spend can exceed the cap number (ADR 0010). */
  daily_funded_micros: number;
  monthly_funded_micros: number;
  breach_predicted: boolean;
  binding_cap: "daily" | "monthly" | null;
  pages_before_cap: number | null;
  doors: Door[];
}

export async function fetchForecast(storeId: string, runId: string): Promise<RunForecast> {
  return getJson<RunForecast>(
    bulkRunForecastPath(storeId, runId),
    "Couldn't work out what this would cost.",
  );
}

// --- running it (spec 01 §12.6) ------------------------------------------------------------------
export async function startRun(
  storeId: string,
  runId: string,
  csrfToken: string,
): Promise<BulkRun> {
  return sendJson<BulkRun>(
    bulkRunStartPath(storeId, runId),
    csrfToken,
    {},
    "Couldn't start this bulk action.",
  );
}

export async function continueRun(
  storeId: string,
  runId: string,
  csrfToken: string,
): Promise<BulkRun> {
  return sendJson<BulkRun>(
    bulkRunContinuePath(storeId, runId),
    csrfToken,
    {},
    "Couldn't carry on with this bulk action.",
  );
}

export async function stopRun(storeId: string, runId: string, csrfToken: string): Promise<BulkRun> {
  return sendJson<BulkRun>(
    bulkRunStopPath(storeId, runId),
    csrfToken,
    {},
    "Couldn't stop this bulk action.",
  );
}

export interface BucketProgress {
  bucket_id: string;
  derivation: string;
  value: string;
  user_order: number;
  state: string;
  size: number;
  published: number;
  /** Pages pdpd deliberately did not write to — the review bucket. */
  skipped: number;
  /** Pages pdpd tried and could not finish. Their live pages are untouched. */
  failed: number;
  /** Planned pages with no outcome yet — not yet reached, never "assumed fine". */
  remaining: number;
}

export interface JudgeAccounting {
  judged: number;
  tier1: number;
  tier2: number;
  unjudged: number;
  /** `null` until something has been judged — a rate over zero pages is unmeasured, not 100%. */
  tier1_only_rate: number | null;
}

export interface RunReport {
  run_id: string;
  state: string;
  planned_pages: number;
  review_bucket_pages: number;
  totals: Record<string, number>;
  buckets: BucketProgress[];
  judge: JudgeAccounting;
}

export async function fetchReport(storeId: string, runId: string): Promise<RunReport> {
  return getJson<RunReport>(bulkRunReportPath(storeId, runId), "Couldn't load this run's progress.");
}

// --- the review bucket (spec 01 §12.9) -----------------------------------------------------------
export interface ReviewPage {
  pdp_id: string;
  bucket_id: string | null;
  bucket_value: string | null;
  title: string | null;
  url: string | null;
  /**
   * Why pdpd left this page alone, as a stable name — `flagged_skipped`, `css_mismatch`,
   * `judge_failed`. **This is what the surface renders from**, through `copy.reviewOutcomeLabel`
   * / `copy.reviewOutcomeDetail`, exactly as it renders refusals from `blocked_codes`.
   */
  outcome: string;
  /**
   * The same reason in **pdpd's own words**, written for a log by the publish pipeline. Nothing
   * renders it to a person: it says *"so pdpd bucketed it instead of publishing to it"*, *"it
   * shares 0.00 of its element profile with the evidence page"*, *"judge_blocked: …"*. Three of
   * those words are on this surface's own forbidden list, and the strings are shared with the
   * editor's publish surface — so the boundary is here, not in a reword of the server.
   */
  detail: string | null;
}

export interface ReviewBucket {
  run_id: string;
  size: number;
  pages: ReviewPage[];
}

export async function fetchReviewBucket(storeId: string, runId: string): Promise<ReviewBucket> {
  return getJson<ReviewBucket>(
    bulkRunReviewPath(storeId, runId),
    "Couldn't load the pages waiting for you.",
  );
}

// --- the confidence sample (spec 01 §12.8) -------------------------------------------------------
export interface SampledPage {
  pdp_id: string;
  bucket_id: string | null;
  version_id: string | null;
  /** Why this page is in front of you — the stratum that selected it. */
  stratum: string;
  diff_magnitude: number | null;
  judge_tier: number | null;
}

export interface ConfidenceSample {
  run_id: string;
  size: number;
  target: number;
  cap: number;
  plan_pages: number;
  published_pages: number;
  /** Zero, always. A sampled page has no debit — not a debit that was refunded. */
  billed_micros: number;
  strata_represented: string[];
  /** Contributed no page. pdpd does not record *why*, so the surface must not say. */
  strata_absent: string[];
  pages: SampledPage[];
}

export async function fetchSample(storeId: string, runId: string): Promise<ConfidenceSample> {
  return getJson<ConfidenceSample>(
    bulkRunSamplePath(storeId, runId),
    "Couldn't load this run's spot-check.",
  );
}

// --- spend, caps and the pre-buy (spec 01 §15) ---------------------------------------------------
export interface CapWindow {
  window: "daily" | "monthly" | string;
  cap_micros: number;
  cap_display: string;
  spent_micros: number;
  spent_display: string;
  /**
   * Credit bought inside this window. It raises the window's ceiling by exactly this much
   * (ADR 0010), which is why `headroom_micros` can be larger than `cap − spent` — and why spend
   * can legitimately end up above the merchant's own cap number.
   */
  funded_micros: number;
  funded_display: string;
  headroom_micros: number;
}

export interface Usage {
  store_id: string;
  tier: string | null;
  unit_price_micros: number;
  unit_price_display: string;
  balance_micros: number;
  balance_display: string;
  caps_removed: boolean;
  daily: CapWindow;
  monthly: CapWindow;
  /** `null` when caps are removed — absent because there is no limit, never a made-up number. */
  pages_affordable: number | null;
}

export async function fetchUsage(storeId: string): Promise<Usage> {
  return getJson<Usage>(billingUsagePath(storeId), "Couldn't load your spend just now.");
}

export async function setCaps(
  storeId: string,
  caps: { daily_micros?: number; monthly_micros?: number },
  csrfToken: string,
): Promise<Usage> {
  return sendJson<Usage>(
    billingCapsPath(storeId),
    csrfToken,
    caps,
    "Couldn't change your spending limit.",
    "PUT",
  );
}

export interface Checkout {
  purchase_id: string;
  provider: string;
  provider_session_id: string;
  checkout_url: string | null;
  credit_micros: number;
  credit_display: string;
  amount_micros: number;
  amount_display: string;
  status: string;
}

/**
 * Start a credit pre-buy. **Nothing is credited here** — the balance moves when the payment
 * provider says the money moved, which is why this returns a checkout to send the merchant to
 * rather than a new balance.
 */
export async function startCreditCheckout(
  storeId: string,
  creditMicros: number,
  csrfToken: string,
): Promise<Checkout> {
  return sendJson<Checkout>(
    billingCheckoutPath(storeId),
    csrfToken,
    { credit_micros: creditMicros },
    "Couldn't start that credit purchase.",
  );
}
