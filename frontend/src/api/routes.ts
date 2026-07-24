// Backend route constants. Auth endpoints are owned by unit 3 (the auth API), landed on
// develop under `/auth/*` with **no `/api` prefix**; these are the single place the SPA names
// them. Values follow ADR 0009 (Google OAuth via OIDC / authlib; session-cookie login).

// The OIDC start route: a JSON endpoint that mints anti-forgery `state`, sets its cookie, and
// returns the Google authorize URL as `{ authorization_url, state }`. The SPA fetches it and
// then navigates the browser to `authorization_url` to begin the hand-off (see
// startGoogleLogin) — it is NOT a route the browser can navigate to directly.
export const GOOGLE_LOGIN_PATH = "/auth/oidc/google/start";

// Email + password session login (server-side sessions in Postgres — ADR 0009).
export const PASSWORD_LOGIN_PATH = "/auth/login";

// The current session — who am I, my scope, and my CSRF token (needed on mutating routes).
export const AUTH_SESSION_PATH = "/auth/session";

// Instance identity surface (spec 07 §3) — already live from unit 1.
export const HEALTH_PATH = "/health";

// The account store-switcher: every store the caller holds a seat on. Empty ⇒ needs onboarding
// (the blocking wizard; spec 01 §1, IA doc §4).
export const ACCOUNT_STORES_PATH = "/account/stores";

// The connect wizard (spec 01 §1). The session is the resumable state; read completes the
// read-scope OAuth; denied records an OAuth denial; start (re)begins the wizard.
export const CONNECT_SESSION_PATH = "/connect/session";
export const CONNECT_SESSION_PROOF_PATH = "/connect/session/proof";
export const CONNECT_START_PATH = "/connect/start";
export const CONNECT_DENIED_PATH = "/connect/denied";
export const CONNECT_READ_PATH = "/connect/read";

// Ingestion status for the store (unit 3's poll target — the wizard shows the catalog filling).
export const ingestionPath = (storeId: string): string =>
  `/catalog/${encodeURIComponent(storeId)}/ingestion`;

// Field mapping (spec 01 §1/§8) — the onboarding no-defaults surface.
export const fieldMappingsPath = (storeId: string): string =>
  `/stores/${encodeURIComponent(storeId)}/field-mappings`;
export const fieldMappingDiscoveryPath = (storeId: string): string =>
  `${fieldMappingsPath(storeId)}/discovery`;
export const fieldMappingPath = (storeId: string, field: string): string =>
  `${fieldMappingsPath(storeId)}/${encodeURIComponent(field)}`;

// --- The editor surface (M2) ----------------------------------------------------------------
// Omnibox (spec 01 §3, issue #32 — landed): paste resolves a public URL, typed text searches
// the ingested identifier index.
const store = (storeId: string): string => `/stores/${encodeURIComponent(storeId)}`;
export const omniboxResolvePath = (storeId: string, url: string): string =>
  `${store(storeId)}/omnibox/resolve?url=${encodeURIComponent(url)}`;
export const omniboxSearchPath = (storeId: string, q: string): string =>
  `${store(storeId)}/omnibox/search?q=${encodeURIComponent(q)}`;

// Editor session (spec 01 §4, issue #33 — landed): load a PDP, run an NL turn (SSE), undo,
// save-as-draft. The core loop, sandboxed — no route here can reach a live store.
export const editorLoadPath = (storeId: string, pdpId: string): string =>
  `${store(storeId)}/editor/pdps/${encodeURIComponent(pdpId)}/load`;
export const editorTurnPath = (storeId: string, pdpId: string): string =>
  `${store(storeId)}/editor/pdps/${encodeURIComponent(pdpId)}/turn`;
export const editorUndoPath = (storeId: string, pdpId: string): string =>
  `${store(storeId)}/editor/pdps/${encodeURIComponent(pdpId)}/undo`;
export const editorDraftPath = (storeId: string, pdpId: string): string =>
  `${store(storeId)}/editor/pdps/${encodeURIComponent(pdpId)}/draft`;

// Draft PDP lifecycle + media (spec 01 §4.3/§5, issue #34 — landed on develop). The
// list/discard draft routes and the media endpoints below are the ACTUAL unit-3 contract
// (backend routers/editor.py + routers/media.py), reconciled at integration.
export const editorDraftsPath = (storeId: string, pdpId: string): string =>
  `${store(storeId)}/editor/pdps/${encodeURIComponent(pdpId)}/drafts`;
export const editorDraftItemPath = (storeId: string, pdpId: string, versionId: string): string =>
  `${editorDraftsPath(storeId, pdpId)}/${encodeURIComponent(versionId)}`;

// Media is additive-only, primary frozen (spec 01 §5). Unit 3 landed separate create routes
// per kind (image bytes as base64 JSON, YouTube link as its own kind), a two-door placement
// prompt, a per-PDP media list in carousel order, and reorder/delete keyed by media id — NOT a
// single `/assets` endpoint. Media routes are store-scoped (`/editor/media/...`); the list is
// PDP-scoped.
export const editorMediaPlacementPath = (storeId: string): string =>
  `${store(storeId)}/editor/media/placement`;
export const editorMediaImagePath = (storeId: string): string =>
  `${store(storeId)}/editor/media/image`;
export const editorMediaYoutubePath = (storeId: string): string =>
  `${store(storeId)}/editor/media/youtube`;
export const editorPdpMediaPath = (storeId: string, pdpId: string): string =>
  `${store(storeId)}/editor/pdps/${encodeURIComponent(pdpId)}/media`;
export const editorMediaItemPath = (storeId: string, mediaId: string): string =>
  `${store(storeId)}/editor/media/${encodeURIComponent(mediaId)}`;
export const editorMediaReorderPath = (storeId: string, mediaId: string): string =>
  `${editorMediaItemPath(storeId, mediaId)}/reorder`;

// Store context memory (spec 01 §17, issue #32 — landed). Admin store-level lives in admin
// settings; the store-user layer is edited in the chat drawer (self-only).
export const userContextPath = (storeId: string): string => `${store(storeId)}/context/user`;
export const storeContextPath = (storeId: string): string => `${store(storeId)}/context/store`;

// --- Publish (M3) ------------------------------------------------------------------------------
// The §8 precondition surface: which write targets are mapped, and whether write authorization
// exists. The publish button reads this BEFORE it is offered — an unmapped target blocks with a
// route to the mapping screen rather than failing at the push (spec 01 §8).
export const publishPreflightPath = (storeId: string): string =>
  `${store(storeId)}/publish/preflight`;

// The second, explicit write authorization (D-013), requested at the first publish attempt.
export const publishConsentPath = (storeId: string): string => `${store(storeId)}/publish/consent`;

// The paid publish sequence over the approved WIP PDP (spec 01 §8a).
export const publishPdpPath = (storeId: string, pdpId: string): string =>
  `${store(storeId)}/publish/pdps/${encodeURIComponent(pdpId)}`;

// The free clipboard path (spec 01 §8b): hand over the platform-format package, then verify the
// merchant's own paste against their live page. pdpd writes nothing on either call.
export const freeClipboardPath = (storeId: string, pdpId: string): string =>
  `${store(storeId)}/free-publish/pdps/${encodeURIComponent(pdpId)}/clipboard`;
export const freeCheckPath = (storeId: string, pdpId: string): string =>
  `${store(storeId)}/free-publish/pdps/${encodeURIComponent(pdpId)}/check`;

// --- The Version Manager (M4) ------------------------------------------------------------------
// The list is the surface's front door: **only products pdpd has changed** (spec 01 §10). It is
// an aggregate over the version store, not a catalog listing — which is why membership can never
// claim a change pdpd has no record of.
export const changedProductsPath = (
  storeId: string,
  opts: { q?: string; limit?: number; offset?: number } = {},
): string => {
  const params = new URLSearchParams();
  if (opts.q) params.set("q", opts.q);
  if (opts.limit != null) params.set("limit", String(opts.limit));
  if (opts.offset != null) params.set("offset", String(opts.offset));
  const query = params.toString();
  return `${store(storeId)}/changed-products${query ? `?${query}` : ""}`;
};

// One row of that list by id. The list is paged (50 by default, 200 max) and sorted
// most-recently-changed-first, so a page a hand-off points at is frequently *not* on the first
// page — this is how the surface lands on it anyway instead of on the list (issue #72).
export const changedProductPath = (storeId: string, pdpId: string): string =>
  `${store(storeId)}/changed-products/${encodeURIComponent(pdpId)}`;

// Per-PDP history — the dropdown. The baseline always exists, so there is always a dropdown.
export const pdpVersionsPath = (storeId: string, pdpId: string): string =>
  `${store(storeId)}/pdps/${encodeURIComponent(pdpId)}/versions`;
export const pdpVersionPath = (storeId: string, pdpId: string, versionId: string): string =>
  `${pdpVersionsPath(storeId, pdpId)}/${encodeURIComponent(versionId)}`;
export const pdpVersionDiffPath = (
  storeId: string,
  pdpId: string,
  fromVersionId: string,
  toVersionId: string,
): string =>
  `${pdpVersionsPath(storeId, pdpId)}/diff?from=${encodeURIComponent(fromVersionId)}` +
  `&to=${encodeURIComponent(toVersionId)}`;
/** The temporal question: *what was live on this page at T* (ADR 0002's validity chain). */
export const pdpVersionLiveAtPath = (storeId: string, pdpId: string, at?: string): string =>
  `${pdpVersionsPath(storeId, pdpId)}/live-at${at ? `?at=${encodeURIComponent(at)}` : ""}`;

// Tags — a named pointer at an immutable version. Moving a tag moves the pointer, never history.
export const pdpTagsPath = (storeId: string, pdpId: string): string =>
  `${store(storeId)}/pdps/${encodeURIComponent(pdpId)}/tags`;
export const pdpTagPath = (storeId: string, pdpId: string, name: string): string =>
  `${pdpTagsPath(storeId, pdpId)}/${encodeURIComponent(name)}`;

// Revert. A revert **appends** — it never rewinds history — and it bills nothing (FR-5).
export const revertPdpPath = (storeId: string, pdpId: string): string =>
  `${store(storeId)}/pdps/${encodeURIComponent(pdpId)}/revert`;

// A bulk run is one revertable unit (the `bulk_run_id` grouping, ADR 0002). Its versions listing
// and its revert share a path; the revert answers 202 + a job to poll (spec 06 §3).
export const bulkRunVersionsPath = (storeId: string, bulkRunId: string): string =>
  `${store(storeId)}/bulk-runs/${encodeURIComponent(bulkRunId)}/versions`;
export const bulkRunRevertPath = (storeId: string, bulkRunId: string): string =>
  `${store(storeId)}/bulk-runs/${encodeURIComponent(bulkRunId)}/revert`;

// --- Metrics / ROI (M5) --------------------------------------------------------------------------
// The tracker is an **admin surface by default** (spec 08 §6, R7 Q25). Both reads below are gated
// server-side by `require_metrics_visibility`, so a member without the grant gets a 403 from the
// API itself — hiding the tab is a courtesy, never the control.

/** The store-level list over the tracked population, read from the precomputed rollup. */
export const storeMetricsPath = (
  storeId: string,
  opts: { window?: string; limit?: number; offset?: number } = {},
): string => {
  const params = new URLSearchParams();
  if (opts.window) params.set("window", opts.window);
  if (opts.limit != null) params.set("limit", String(opts.limit));
  if (opts.offset != null) params.set("offset", String(opts.offset));
  const query = params.toString();
  return `${store(storeId)}/metrics${query ? `?${query}` : ""}`;
};

/** One SKU's Δ-vs-baseline and version attribution across the trailing windows (computed live). */
export const pdpMetricsPath = (storeId: string, pdpId: string, windows?: string[]): string => {
  const params = new URLSearchParams();
  for (const w of windows ?? []) params.append("windows", w);
  const query = params.toString();
  return `${store(storeId)}/pdps/${encodeURIComponent(pdpId)}/metrics${query ? `?${query}` : ""}`;
};

// The team surface — seats, and the per-user metrics grant an admin hands out.
export const teamPath = (storeId: string): string => `${store(storeId)}/team`;
export const teamMetricsVisibilityPath = (storeId: string, userId: string): string =>
  `${teamPath(storeId)}/${encodeURIComponent(userId)}/metrics-visibility`;
export const teamRolePath = (storeId: string, userId: string): string =>
  `${teamPath(storeId)}/${encodeURIComponent(userId)}/role`;

// --- Bulk actions (M6) ---------------------------------------------------------------------------
// The staged-rollout surface (spec 01 §12). Note what is NOT here: there is no route that defines
// or edits a bucket. pdpd derives them; the merchant may only reorder — so the absence below is
// the product rule, not an omission.
export const bulkAutosavePath = (storeId: string): string => `${store(storeId)}/bulk/autosave`;
export const bulkSavedActionsPath = (storeId: string): string =>
  `${store(storeId)}/bulk/saved-actions`;
export const bulkSavedActionPath = (storeId: string, actionId: string): string =>
  `${bulkSavedActionsPath(storeId)}/${encodeURIComponent(actionId)}`;

export const bulkRunsPath = (storeId: string): string => `${store(storeId)}/bulk-runs`;
const oneRun = (storeId: string, runId: string): string =>
  `${bulkRunsPath(storeId)}/${encodeURIComponent(runId)}`;
export const bulkRunPath = oneRun;
export const bulkRunEvidencePath = (storeId: string, runId: string): string =>
  `${oneRun(storeId, runId)}/evidence`;
/** The pages the gate would accept — without it, "which page did you check?" has no answers. */
export const bulkRunEvidenceCandidatesPath = (storeId: string, runId: string): string =>
  `${oneRun(storeId, runId)}/evidence-candidates`;
export const bulkRunScopePath = (storeId: string, runId: string): string =>
  `${oneRun(storeId, runId)}/scope`;
export const bulkRunBucketsPath = (storeId: string, runId: string): string =>
  `${oneRun(storeId, runId)}/buckets`;
export const bulkRunBucketOrderPath = (storeId: string, runId: string): string =>
  `${oneRun(storeId, runId)}/buckets/order`;
export const bulkRunStartPath = (storeId: string, runId: string): string =>
  `${oneRun(storeId, runId)}/start`;
export const bulkRunContinuePath = (storeId: string, runId: string): string =>
  `${oneRun(storeId, runId)}/continue`;
export const bulkRunStopPath = (storeId: string, runId: string): string =>
  `${oneRun(storeId, runId)}/stop`;
export const bulkRunReportPath = (storeId: string, runId: string): string =>
  `${oneRun(storeId, runId)}/report`;
export const bulkRunReviewPath = (storeId: string, runId: string): string =>
  `${oneRun(storeId, runId)}/review`;
export const bulkRunForecastPath = (storeId: string, runId: string): string =>
  `${oneRun(storeId, runId)}/forecast`;
export const bulkRunSamplePath = (storeId: string, runId: string): string =>
  `${oneRun(storeId, runId)}/sample`;

// --- Spend controls, usage and credits (spec 01 §15) --------------------------------------------
// "Today's spend always visible" is a promise to the person spending it, so the usage read is
// store-scoped and readable by any member — the caps and the pre-buy are admin surfaces.
export const billingUsagePath = (storeId: string): string => `${store(storeId)}/billing/usage`;
export const billingCapsPath = (storeId: string): string => `${store(storeId)}/billing/caps`;
export const billingCheckoutPath = (storeId: string): string =>
  `${store(storeId)}/billing/credits/checkout`;

// --- Jobs, activity, and notifications (M10) ----------------------------------------------------
// The jobs queue and the append-only activity log — the same store-scoped reads that back the
// desktop jobs view (spec 06 §2), and part of the mobile scope (ADR 0005). The notifications
// inbox is the digest-shaped watch-run surface.
export const jobsPath = (storeId: string, opts: { state?: string; kind?: string } = {}): string => {
  const params = new URLSearchParams();
  if (opts.state) params.set("state", opts.state);
  if (opts.kind) params.set("kind", opts.kind);
  const query = params.toString();
  return `${store(storeId)}/jobs${query ? `?${query}` : ""}`;
};
export const activityPath = (storeId: string): string => `${store(storeId)}/activity`;
export const notificationsPath = (storeId: string): string => `${store(storeId)}/notifications`;
export const notificationReadPath = (storeId: string, notificationId: string): string =>
  `${notificationsPath(storeId)}/${encodeURIComponent(notificationId)}/read`;

// The current session — who am I + my CSRF token, needed on the mobile surface's one write (revert)
// and on mark-read. (Aliased from AUTH_SESSION_PATH so the mobile modules name it locally.)
export const sessionInfoPath = AUTH_SESSION_PATH;
