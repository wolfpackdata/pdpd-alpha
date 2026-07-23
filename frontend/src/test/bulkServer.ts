import { vi } from "vitest";

// An in-memory pdpd **bulk backend** for the staged-rollout surface tests.
//
// Like the version-store and metrics mocks, this is deliberately more than a canned-response
// table: it enforces the properties the surface is built on, so a component that violates one
// fails here rather than in production. Three properties are enforced below, and each is a rule
// the real server also enforces:
//
// 1. **The evidence gate is the server's.** `start` answers 409 while the run's evidence is
//    incomplete, and every refusal that applies is listed in `blocked_reasons` — not just the
//    first (issue #82). A component that renders its own idea of "ready" gets caught.
// 2. **Buckets are ordered, never defined.** The only bucket-mutating route is `/buckets/order`,
//    and it refuses anything that is not a permutation with a 422. There is no route here that
//    would let a client change what a range contains, because there is none on the server.
// 3. **Money is measured, never derived.** Every micro-USD figure below is a fixed number with a
//    matching `*_display` string; nothing is computed from another field, so a component that
//    does its own arithmetic disagrees with the fixture and fails.

import type {
  Bucket,
  BucketPlan,
  BulkRun,
  ConfidenceSample,
  EvidenceCandidate,
  ReviewBucket,
  RunForecast,
  RunReport,
  SavedAction,
  Usage,
} from "../api/bulk";

export const STORE_ID = "store-1";
export const RUN_ID = "run-1";
export const EXEMPLAR_VERSION_ID = "ver-exemplar";

function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

/** The header a real pdpd refusal carries — see `_refusal` in `backend/.../routers/bulk.py`. */
export const REFUSAL_CODE_HEADER = "X-PDPD-Refusal";

/**
 * The refusals **as the real server words them**, keyed by the code it sends beside each.
 *
 * These strings are copied from `bulk_evidence.evidence_status` and `bulk_setup`; they are
 * deliberately pdpd's own machinery vocabulary, because that is what the server actually says.
 * This mock used to invent kinder, merchant-worded reasons of its own — so the acceptance tests
 * approved a screen the server never produces, and the surface shipped rendering *"no verified
 * exemplar … before anything fans out"* to a merchant. Keeping the server's real words here is
 * what makes those tests able to catch it.
 */
export const SERVER_REASONS: Record<string, string> = {
  evidence_missing:
    "this run has no verified exemplar: one representative page must be published to the live " +
    "site and verified by hand before anything fans out",
  evidence_changed:
    "the evidence page has changed since it was verified — look at it again and re-verify " +
    "before fanning out",
  plan_absent:
    "this run has no buckets, so there is nothing for it to publish — derive its buckets " +
    "(and order them) before starting it.",
};

/**
 * The **review-bucket reasons as the real server words them**, keyed by the outcome code it sends
 * beside each — the same discipline as `SERVER_REASONS` above, one surface over.
 *
 * These are `bulk_page_outcome.detail`, copied character for character from what
 * `bulk_pipeline.check_css_consistency` / `measure_divergence` produce and from the publish
 * service's `judge_blocked` status. `backend/tests/unit/test_bulk_pipeline.py::
 * test_the_reason_recorded_for_a_review_page_is_pdpds_own_words` pins them on that side, so this
 * copy cannot silently drift.
 *
 * This mock used to invent *kinder* details of its own ("pdpd measured 8% shared wording…"), so
 * every test approved a review list nobody ever sees — and the surface shipped rendering
 * *"bucketed"*, *"element profile"* and *"judge_blocked"* to a merchant. A mock that is nicer than
 * production is a mock that hides production's defects.
 */
export const SERVER_REVIEW_DETAILS: Record<string, string> = {
  flagged_skipped:
    "pdpd flagged this page instead of touching it: it shares 0.00 of its element profile with " +
    "the evidence page (pdpd flags below 0.35) and its visible text is 0.01× the evidence page's " +
    "(pdpd flags outside 0.2×–5×). It is in the review bucket for you to look at.",
  css_mismatch:
    "this page renders through template 'pagefly', not the evidence page's 'default' — the page " +
    "you approved says nothing about how this one renders, so pdpd bucketed it instead of " +
    "publishing to it.",
  judge_failed:
    "judge_blocked: Publish blocked — pdpd could not prove everything survived the rewrite.",
};

export const AUTOSAVE: SavedAction = {
  id: "action-1",
  status: "autosave",
  label: null,
  exemplar_version_id: null,
  rule: { kind: "catalog", value: null },
  snapshot_size: 480,
  // The count is a measurement with a time on it. The real server re-resolves nothing on this
  // read, so a surface that renders `snapshot_size` in the present tense is making a claim about
  // the catalog now out of a number counted then.
  snapshot_resolved_at: "2026-07-20T10:00:00Z",
  saved_at: "2026-07-20T10:00:00Z",
  cost_estimate_at_save: null,
};

/**
 * The pages this run's gate would accept — the server's own list, which is why the surface has
 * one at all. The real endpoint filters to published-and-still-live versions inside the run's
 * approved scope; an empty list is the honest "pdpd has published nothing in this selection".
 */
export const EVIDENCE_CANDIDATES: EvidenceCandidate[] = [
  {
    version_id: EXEMPLAR_VERSION_ID,
    pdp_id: "pdp-exemplar",
    title: "Brembo Rotor 01",
    url: "https://store.example/products/rotor-01",
    published_at: "2026-07-20T09:00:00Z",
  },
];

function buckets(): Bucket[] {
  return [
    {
      id: "bucket-a",
      derivation: "product_type",
      value: "Brake Rotors",
      user_order: 0,
      size: 200,
      uncertainty: 0,
      state: "pending",
    },
    {
      id: "bucket-b",
      derivation: "product_type",
      value: "Air Filters",
      user_order: 1,
      size: 180,
      uncertainty: 0.4,
      state: "pending",
    },
    {
      id: "bucket-c",
      derivation: "product_type",
      value: "Wiper Blades",
      user_order: 2,
      size: 100,
      // pdpd could not measure how like the checked page these are. Absent, never 0.
      uncertainty: null,
      state: "pending",
    },
  ];
}

export function plan(overrides: Partial<BucketPlan> = {}): BucketPlan {
  return {
    derivation: "product_type",
    size_fallback: false,
    // Word for word what `bulk_buckets.derive_buckets` builds — the SPA renders this verbatim, so
    // a fixture in kinder words than the server's would approve a paragraph nobody ever sees.
    announcement:
      "pdpd split this selection by product type (3 ranges): it takes the dimensions it groups " +
      "on in a fixed order and stops at the first that has a value for every page in the " +
      "selection and yields more than one range. It measured tags (12 of 480 pages) first, " +
      "which did not both cover every page and split it in two. pdpd has no data for collection " +
      "membership on these pages, so it was not examined and pdpd says nothing about how it " +
      "would have split this selection. pdpd stopped before vendor and template, so it makes no " +
      "claim about how this split compares with those. They are ordered from the range the page " +
      "you checked is in outward, most like it first.",
    notes: [],
    dimensions_with_data: ["tag", "product_type", "vendor", "template"],
    dimensions_without_data: ["collection", "url"],
    dimensions_considered: ["tag", "product_type"],
    dimensions_not_considered: ["vendor", "template"],
    coverage: { tag: 12, product_type: 480, vendor: 480, template: 480 },
    coverage_of: 480,
    total_pages: 480,
    buckets: buckets(),
    ...overrides,
  };
}

export function forecast(overrides: Partial<RunForecast> = {}): RunForecast {
  return {
    run_id: RUN_ID,
    tier: "paid",
    billable_pages: 479,
    plan_pages: 480,
    already_settled_pages: 0,
    evidence_page_excluded: true,
    unit_price_micros: 10_000,
    unit_price_display: "$0.01",
    forecast_micros: 4_790_000,
    forecast_display: "$4.79",
    sample_budget_pages: 25,
    forecast_after_sample_micros: 4_540_000,
    balance_micros: 0,
    caps_removed: false,
    daily_cap_micros: 2_000_000,
    daily_spent_micros: 0,
    monthly_cap_micros: 50_000_000,
    monthly_spent_micros: 0,
    daily_funded_micros: 0,
    monthly_funded_micros: 0,
    breach_predicted: true,
    binding_cap: "daily",
    pages_before_cap: 200,
    doors: [
      {
        kind: "pre_buy",
        available: true,
        headline:
          "Pre-buy $2.79 of credit for $2.09 (25% off) — it covers this run against your " +
          "spending limit, so all 479 pages run now.",
        pages_now: 479,
        pages_remaining: 0,
        credit_needed_micros: 2_790_000,
        price_micros: 2_092_500,
      },
      {
        kind: "run_to_cap",
        available: true,
        headline:
          "Run 200 of 479 pages now, up to your spending limit — the remaining 279 come back " +
          "as a saved setup.",
        pages_now: 200,
        pages_remaining: 279,
        credit_needed_micros: null,
        price_micros: null,
      },
      {
        kind: "save_for_approval",
        available: true,
        headline:
          "Save this run as it stands and come back — 479 pages, at most $4.79, nothing " +
          "published and nothing billed.",
        pages_now: 0,
        pages_remaining: 479,
        credit_needed_micros: null,
        price_micros: null,
      },
    ],
    ...overrides,
  };
}

/**
 * A store that has pre-bought credit inside today's window — the D-022 case.
 *
 * Spent ($4.00) is **above** the merchant's own limit ($2.00), by exactly the credit they bought
 * ($2.00). Every one of those three figures is a fixed measured field here, so a surface that
 * explains the gap by computing something instead of reading `funded_micros` will not match.
 */
export function usage(overrides: Partial<Usage> = {}): Usage {
  return {
    store_id: STORE_ID,
    tier: "paid",
    unit_price_micros: 10_000,
    unit_price_display: "$0.01",
    balance_micros: 500_000,
    balance_display: "$0.50",
    caps_removed: false,
    daily: {
      window: "daily",
      cap_micros: 2_000_000,
      cap_display: "$2.00",
      spent_micros: 4_000_000,
      spent_display: "$4.00",
      funded_micros: 2_000_000,
      funded_display: "$2.00",
      headroom_micros: 0,
    },
    monthly: {
      window: "monthly",
      cap_micros: 50_000_000,
      cap_display: "$50.00",
      spent_micros: 4_000_000,
      spent_display: "$4.00",
      funded_micros: 2_000_000,
      funded_display: "$2.00",
      headroom_micros: 48_000_000,
    },
    pages_affordable: 0,
    ...overrides,
  };
}

export function report(overrides: Partial<RunReport> = {}): RunReport {
  return {
    run_id: RUN_ID,
    state: "paused_between_buckets",
    planned_pages: 480,
    review_bucket_pages: 2,
    totals: { pages: 200, published: 198, flagged_skipped: 1, css_mismatch: 1, error: 0 },
    buckets: [
      {
        bucket_id: "bucket-a",
        derivation: "product_type",
        value: "Brake Rotors",
        user_order: 0,
        state: "done",
        size: 200,
        published: 198,
        skipped: 2,
        failed: 0,
        remaining: 0,
      },
      {
        bucket_id: "bucket-b",
        derivation: "product_type",
        value: "Air Filters",
        user_order: 1,
        state: "pending",
        size: 180,
        published: 0,
        skipped: 0,
        failed: 0,
        remaining: 180,
      },
      {
        bucket_id: "bucket-c",
        derivation: "product_type",
        value: "Wiper Blades",
        user_order: 2,
        state: "pending",
        size: 100,
        published: 0,
        skipped: 0,
        failed: 0,
        remaining: 100,
      },
    ],
    judge: { judged: 200, tier1: 196, tier2: 4, unjudged: 0, tier1_only_rate: 0.98 },
    ...overrides,
  };
}

/**
 * The review bucket, carrying the server's **real** `detail` strings (see `SERVER_REVIEW_DETAILS`).
 *
 * The third review outcome — `judge_failed` — is not in the default list because the default is
 * the two-page fixture the counts elsewhere are written against; `JUDGE_FAILED_PAGE` is here for
 * the sweeps that need all three.
 */
export function review(overrides: Partial<ReviewBucket> = {}): ReviewBucket {
  return {
    run_id: RUN_ID,
    size: 2,
    pages: [
      {
        pdp_id: "pdp-flagged",
        bucket_id: "bucket-a",
        bucket_value: "Brake Rotors",
        title: "Brembo Rotor 42",
        url: "https://store.example/products/rotor-42",
        outcome: "flagged_skipped",
        detail: SERVER_REVIEW_DETAILS.flagged_skipped,
      },
      {
        pdp_id: "pdp-mismatch",
        bucket_id: "bucket-a",
        bucket_value: "Brake Rotors",
        title: "Brembo Rotor 51",
        url: "https://store.example/products/rotor-51",
        outcome: "css_mismatch",
        detail: SERVER_REVIEW_DETAILS.css_mismatch,
      },
    ],
    ...overrides,
  };
}

/** A judge-blocked page — the third review outcome, and the one whose reason says *"judge"*. */
export const JUDGE_FAILED_PAGE: ReviewBucket["pages"][number] = {
  pdp_id: "pdp-blocked",
  bucket_id: "bucket-a",
  bucket_value: "Brake Rotors",
  title: "Brembo Rotor 77",
  url: "https://store.example/products/rotor-77",
  outcome: "judge_failed",
  detail: SERVER_REVIEW_DETAILS.judge_failed,
};

export function sample(overrides: Partial<ConfidenceSample> = {}): ConfidenceSample {
  return {
    run_id: RUN_ID,
    size: 3,
    target: 25,
    cap: 50,
    plan_pages: 480,
    published_pages: 198,
    billed_micros: 0,
    strata_represented: ["per_bucket", "largest_diff", "random"],
    strata_absent: ["judge_near_miss", "top_revenue", "per_template"],
    pages: [
      {
        pdp_id: "pdp-s1",
        bucket_id: "bucket-a",
        version_id: "v1",
        stratum: "per_bucket",
        diff_magnitude: 0.2,
        judge_tier: 1,
      },
      {
        pdp_id: "pdp-s2",
        bucket_id: "bucket-a",
        version_id: "v2",
        stratum: "largest_diff",
        diff_magnitude: 0.8,
        judge_tier: 1,
      },
      {
        pdp_id: "pdp-s3",
        bucket_id: "bucket-a",
        version_id: "v3",
        stratum: "random",
        diff_magnitude: null,
        judge_tier: 1,
      },
    ],
    ...overrides,
  };
}

export interface BulkServerOptions {
  /** The run's state machine start point. Defaults to a fresh, un-evidenced run. */
  evidenceComplete?: boolean;
  evidenceStale?: boolean;
  planOverrides?: Partial<BucketPlan>;
  forecastOverrides?: Partial<RunForecast>;
  usageOverrides?: Partial<Usage>;
  /** What the gate has to offer. `[]` is the store where nothing published is live in scope. */
  evidenceCandidates?: EvidenceCandidate[];
  reportOverrides?: Partial<RunReport>;
  reviewOverrides?: Partial<ReviewBucket>;
  sampleOverrides?: Partial<ConfidenceSample>;
  runState?: BulkRun["state"];
  /**
   * A store that has never saved a bulk setup — **the state every store starts in**.
   *
   * `GET /bulk/autosave` then answers `null`, exactly as the real route does ("or ``null`` before
   * one exists"), until something PUTs one. Until this existed the mock answered a populated
   * autosave unconditionally, so no test ever rendered a store's first visit — and the shipped tab
   * was a dead end there.
   */
  withoutAutosave?: boolean;
}

export interface BulkServerHandle {
  fetchMock: ReturnType<typeof vi.fn>;
  calls: { method: string; path: string; body: unknown }[];
  /** The bucket order the server currently holds — the run's actual work queue. */
  order(): string[];
  /** The checked page changes on the live store after approval; Start then refuses with a 409. */
  evidenceGoesStale(): void;
}

export function installBulkServer(options: BulkServerOptions = {}): BulkServerHandle {
  const {
    evidenceComplete = false,
    evidenceStale = false,
    planOverrides = {},
    forecastOverrides = {},
    usageOverrides = {},
    evidenceCandidates = EVIDENCE_CANDIDATES,
    reportOverrides = {},
    reviewOverrides = {},
    sampleOverrides = {},
    runState,
    withoutAutosave = false,
  } = options;

  //: The one autosave row this store/user has, or `null` before one is written — the real table's
  //: shape, so a component that never writes one never gets one.
  let autosave: SavedAction | null = withoutAutosave ? null : AUTOSAVE;
  let evidence = evidenceComplete;
  let stale = evidenceStale;
  let planDerived = false;
  let stoppedByUser = false;
  let order = buckets().map((b) => b.id);
  let state: BulkRun["state"] = runState ?? (evidence ? "approved" : "pending_evidence");

  const handle: BulkServerHandle = {
    fetchMock: vi.fn(),
    calls: [],
    order: () => order,
    // The page the merchant checked changes on their live store *after* they approved it — the
    // real gate re-checks staleness at Start, so the refusal arrives as a 409 on the button rather
    // than as a blocked reason on the screen they already left.
    evidenceGoesStale: () => {
      stale = true;
    },
  };

  function runBody(): BulkRun {
    // **Every** refusal, in the order the server checks them (issue #82, NB-2) — as a code and the
    // server's own sentence, position for position, exactly as the real response carries them.
    const evidenceCode = !evidence ? "evidence_missing" : stale ? "evidence_changed" : null;
    const codes: string[] = [];
    if (evidenceCode) codes.push(evidenceCode);
    if (!planDerived && (state === "pending_evidence" || state === "approved")) {
      codes.push("plan_absent");
    }
    const reasons = codes.map((code) => SERVER_REASONS[code]);
    return {
      id: RUN_ID,
      state,
      saved_bulk_action_id: AUTOSAVE.id,
      evidence: {
        complete: evidence,
        stale: evidence && stale,
        exemplar_version_id: evidence ? EXEMPLAR_VERSION_ID : null,
        exemplar_pdp_id: evidence ? "pdp-exemplar" : null,
        verified_at: evidence ? "2026-07-20T11:00:00Z" : null,
        approved_by: evidence ? "user-1" : null,
        live_version_id: evidence ? EXEMPLAR_VERSION_ID : null,
        // The gate's own refusal: pdpd's sentence for a log, and the code a surface renders from.
        reason: evidenceCode ? SERVER_REASONS[evidenceCode] : null,
        reason_code: evidenceCode,
      },
      resolution: {
        size: 480,
        snapshot_size: 480,
        added: 0,
        removed: 0,
        changed: false,
        resolved_at: "2026-07-20T11:00:00Z",
      },
      can_fan_out: codes.length === 0,
      blocked_reason: reasons[0] ?? null,
      blocked_reasons: reasons,
      blocked_codes: codes,
      scope_confirmation_required: false,
      bucket_derivation_required: !planDerived,
      scope_confirmed_at: null,
      // The server's own record of the stop transition, exactly as `RunOut` carries it: written
      // when a person presses Stop, and never worked out from the counts.
      stopped_by_user: stoppedByUser,
      job_id: state === "running" ? "job-1" : null,
    };
  }

  function orderedPlan(): BucketPlan {
    const base = plan(planOverrides);
    const byId = new Map(base.buckets.map((b) => [b.id, b]));
    return {
      ...base,
      buckets: order.map((id, index) => ({ ...byId.get(id)!, user_order: index })),
    };
  }

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = typeof input === "string" ? input : input.toString();
    const method = (init?.method ?? "GET").toUpperCase();
    const body = init?.body ? JSON.parse(init.body as string) : null;
    handle.calls.push({ method, path, body });

    if (path === "/auth/session") {
      return json({ user_id: "user-1", email: "m@example.com", scope: "full", csrf_token: "csrf" });
    }

    if (method === "GET" && path.endsWith("/bulk/autosave")) return json(autosave);
    if (method === "PUT" && path.endsWith("/bulk/autosave")) {
      // The rule rules the real route enforces: every kind but `catalog` needs a value, and a
      // rule without one is refused rather than stored half-built.
      const rule = body?.rule as SavedAction["rule"] | undefined;
      if (!rule?.kind) return json({ detail: "a selection rule needs a kind" }, 422);
      if (rule.kind !== "catalog" && !rule.value) {
        return json({ detail: `selection kind '${rule.kind}' requires a value` }, 422);
      }
      autosave = { ...AUTOSAVE, rule };
      return json(autosave);
    }
    if (method === "GET" && path.endsWith("/bulk/saved-actions")) {
      return json(autosave ? [autosave] : []);
    }
    if (method === "POST" && path.endsWith("/bulk/saved-actions")) {
      return json({ ...AUTOSAVE, status: "named", label: body?.label ?? null }, 201);
    }

    if (method === "POST" && path.endsWith("/bulk-runs")) return json(runBody(), 201);
    if (method === "GET" && path.endsWith(`/bulk-runs/${RUN_ID}`)) return json(runBody());

    if (method === "GET" && path.endsWith("/evidence-candidates")) {
      return json(evidenceCandidates);
    }

    if (method === "POST" && path.endsWith("/evidence")) {
      // The server, not the client, is what makes the attestation mean anything.
      if (body?.approved !== true) {
        return json({ detail: "the evidence gate needs your explicit approval" }, 400);
      }
      evidence = true;
      state = "approved";
      return json(runBody());
    }

    if (method === "POST" && path.endsWith("/buckets/order")) {
      const ids: string[] = body?.bucket_ids ?? [];
      const same =
        ids.length === order.length && [...ids].sort().join() === [...order].sort().join();
      if (!same) return json({ detail: "that is not this run's set of ranges" }, 422);
      order = ids;
      return json(orderedPlan().buckets);
    }
    if (method === "POST" && path.endsWith("/buckets")) {
      planDerived = true;
      return json(orderedPlan());
    }
    if (method === "GET" && path.endsWith("/buckets")) return json(orderedPlan().buckets);

    if (method === "POST" && path.endsWith("/start")) {
      const current = runBody();
      if (!current.can_fan_out) {
        // The real 409: pdpd's own sentence in `detail`, and the refusal's name in the header.
        return json({ detail: current.blocked_reason }, 409, {
          [REFUSAL_CODE_HEADER]: current.blocked_codes[0],
        });
      }
      state = "running";
      return json(runBody());
    }
    if (method === "POST" && path.endsWith("/continue")) {
      state = "running";
      return json(runBody());
    }
    if (method === "POST" && path.endsWith("/stop")) {
      state = "done";
      // `bulk_progress.stop_run` writes this beside the state, and it is the only writer of it.
      stoppedByUser = true;
      return json(runBody());
    }

    if (method === "GET" && path.endsWith("/report")) {
      return json(report({ state, ...reportOverrides }));
    }
    if (method === "GET" && path.endsWith("/review")) return json(review(reviewOverrides));
    if (method === "GET" && path.endsWith("/sample")) return json(sample(sampleOverrides));
    if (method === "GET" && path.endsWith("/forecast")) return json(forecast(forecastOverrides));

    if (method === "GET" && path.endsWith("/billing/usage")) return json(usage(usageOverrides));
    if (method === "POST" && path.endsWith("/credits/checkout")) {
      return json(
        {
          purchase_id: "purchase-1",
          provider: "stripe",
          provider_session_id: "cs_test_1",
          checkout_url: "https://checkout.test/cs_test_1",
          credit_micros: body?.credit_micros ?? 0,
          credit_display: "$2.79",
          amount_micros: 2_092_500,
          amount_display: "$2.09",
          status: "pending",
        },
        201,
      );
    }

    return json({ detail: `unrouted ${method} ${path}` }, 404);
  });

  handle.fetchMock = fetchMock;
  vi.stubGlobal("fetch", fetchMock);
  return handle;
}
