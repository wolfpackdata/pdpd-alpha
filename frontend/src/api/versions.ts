// The Version Manager's API layer (spec 01 §10/§11, spec 06 "versions"; issue #57) — the single
// place the version surfaces name their backend routes.
//
// Two things about this module are load-bearing, and both come straight from ADR 0002:
//
// 1. **History is append-only and immutable.** Nothing here can edit or delete a version. A
//    revert is a POST that *appends* a new version whose provenance points at the restored one —
//    so a "revert" call always yields a NEW version id, never the target's. There is deliberately
//    no update/delete verb on a version anywhere in this file.
// 2. **A bulk run is one revertable unit.** `bulk_run_id` groups a run, so reverting a run is one
//    call that answers **202 + a job** to poll — not a fan-out the client orchestrates.
//
// Revert outcomes follow the publish module's convention: every *outcome the user acts on*
// (a safety block, a your-page-changed conflict) resolves as a structured result rather than
// throwing, because each is a decision, not a broken request.

import { ApiError } from "./editor";
import type { PreservationReport } from "./publish";
import {
  bulkRunRevertPath,
  bulkRunVersionsPath,
  changedProductPath,
  changedProductsPath,
  pdpTagPath,
  pdpTagsPath,
  pdpVersionDiffPath,
  pdpVersionLiveAtPath,
  pdpVersionPath,
  pdpVersionsPath,
  revertPdpPath,
} from "./routes";

function mutatingHeaders(csrfToken: string): HeadersInit {
  return {
    "Content-Type": "application/json",
    Accept: "application/json",
    "X-CSRF-Token": csrfToken,
  };
}

async function getJson<T>(path: string, fallback: string): Promise<T> {
  const res = await fetch(path, { headers: { Accept: "application/json" } });
  if (!res.ok) throw new ApiError(res.status, fallback);
  return (await res.json()) as T;
}

// --- the list ------------------------------------------------------------------------------------
export interface ChangedProduct {
  pdp_id: string;
  sku: string | null;
  title: string | null;
  url: string | null;
  /** Published versions on this page — how many times pdpd changed it. */
  change_count: number;
  first_changed_at: string;
  last_changed_at: string;
  live_version_id: string | null;
  live_since: string | null;
}

export interface ChangedProductsPage {
  total: number;
  limit: number;
  offset: number;
  products: ChangedProduct[];
}

export async function fetchChangedProducts(
  storeId: string,
  opts: { q?: string; limit?: number; offset?: number } = {},
): Promise<ChangedProductsPage> {
  return getJson<ChangedProductsPage>(
    changedProductsPath(storeId, opts),
    "Couldn't load your changed products just now.",
  );
}

/**
 * One row of that list, by id — how a hand-off lands on the page it named.
 *
 * `null` is a real answer, not a failure: a 404 means pdpd has published nothing to that page, so
 * it is genuinely not a changed product. The caller shows the list rather than inventing a row.
 */
export async function fetchChangedProduct(
  storeId: string,
  pdpId: string,
): Promise<ChangedProduct | null> {
  const res = await fetch(changedProductPath(storeId, pdpId), {
    headers: { Accept: "application/json" },
  });
  if (res.status === 404) return null;
  if (!res.ok) throw new ApiError(res.status, "Couldn't open that product just now.");
  return (await res.json()) as ChangedProduct;
}

// --- versions ------------------------------------------------------------------------------------
/** `baseline` is the pristine original; `published` was on the storefront; `draft` never was. */
export type VersionKind = "baseline" | "published" | "draft";
/** How this version came to be: pdpd pushed it, the merchant pasted it, or it restored another. */
export type VersionProvenance = "pdpd_push" | "verified_paste" | "revert_of";

export interface Version {
  version_id: string;
  pdp_id: string;
  kind: VersionKind;
  provenance: VersionProvenance;
  content_hash: string;
  live_from: string;
  live_until: string | null;
  /** Exactly one version of a page is live at any instant — the temporal chain's invariant. */
  is_live: boolean;
  bulk_run_id: string | null;
  revert_of_version_id: string | null;
  created_by: string | null;
  created_at: string;
  spilled: boolean;
  tags: string[];
}

export interface VersionContent extends Version {
  /** The mapped field payloads. A spilled body is rehydrated server-side before it gets here. */
  fields: Record<string, string>;
}

export async function fetchVersions(storeId: string, pdpId: string): Promise<Version[]> {
  return getJson<Version[]>(
    pdpVersionsPath(storeId, pdpId),
    "Couldn't load this page's history just now.",
  );
}

export async function fetchVersion(
  storeId: string,
  pdpId: string,
  versionId: string,
): Promise<VersionContent> {
  return getJson<VersionContent>(
    pdpVersionPath(storeId, pdpId, versionId),
    "Couldn't open that version just now.",
  );
}

/**
 * *What was live on this page at T.* `null` is a real answer, not a failure: before pdpd captured
 * the page it does not know, and it says so rather than guessing.
 */
export async function fetchLiveAt(
  storeId: string,
  pdpId: string,
  at?: string,
): Promise<Version | null> {
  return getJson<Version | null>(
    pdpVersionLiveAtPath(storeId, pdpId, at),
    "Couldn't check what was live at that time.",
  );
}

// --- diff ----------------------------------------------------------------------------------------
export interface FieldDiff {
  field: string;
  before: string;
  after: string;
  unified: string;
}

export interface VersionDiff {
  from_version_id: string;
  to_version_id: string;
  changed_fields: string[];
  fields: FieldDiff[];
}

/** On request only (design 05 §2) — the diff is never the default view of a change. */
export async function fetchDiff(
  storeId: string,
  pdpId: string,
  fromVersionId: string,
  toVersionId: string,
): Promise<VersionDiff> {
  return getJson<VersionDiff>(
    pdpVersionDiffPath(storeId, pdpId, fromVersionId, toVersionId),
    "Couldn't compare those two versions just now.",
  );
}

// --- tags ----------------------------------------------------------------------------------------
export interface VersionTag {
  name: string;
  version_id: string;
  pdp_id: string;
  created_at: string;
}

export async function fetchTags(storeId: string, pdpId: string): Promise<VersionTag[]> {
  return getJson<VersionTag[]>(pdpTagsPath(storeId, pdpId), "Couldn't load this page's labels.");
}

/** Point a name at a version — creating the label, or moving it. The version is never touched. */
export async function putTag(
  storeId: string,
  pdpId: string,
  name: string,
  versionId: string,
  csrfToken: string,
): Promise<VersionTag> {
  const res = await fetch(pdpTagPath(storeId, pdpId, name), {
    method: "PUT",
    headers: mutatingHeaders(csrfToken),
    body: JSON.stringify({ version_id: versionId }),
  });
  if (!res.ok) {
    const detail = await res
      .json()
      .then((b: { detail?: string }) => b.detail)
      .catch(() => null);
    throw new ApiError(res.status, detail ?? "Couldn't save that label.");
  }
  return (await res.json()) as VersionTag;
}

export async function deleteTag(
  storeId: string,
  pdpId: string,
  name: string,
  csrfToken: string,
): Promise<void> {
  const res = await fetch(pdpTagPath(storeId, pdpId, name), {
    method: "DELETE",
    headers: mutatingHeaders(csrfToken),
  });
  if (!res.ok) throw new ApiError(res.status, "Couldn't remove that label.");
}

// --- revert --------------------------------------------------------------------------------------
export type RevertStatus =
  | "published"
  | "already_reverted"
  | "your_page_changed"
  | "judge_blocked"
  | "refused_builder"
  | "refused_headless"
  | "auto_reverted"
  | "push_failed"
  /** Client-side only: the one-time write authorization is missing (402), same as publish. */
  | "write_consent_required";

export interface RevertResult {
  status: RevertStatus;
  message: string;
  pdp_id: string;
  target_version_id: string;
  /**
   * The **new** version the revert appended. A revert never mutates and never rewinds, so on a
   * successful revert this is a fresh id — never `target_version_id`.
   */
  version_id: string | null;
  provenance: string | null;
  /** Structurally false: a revert is the one publish path that bills nothing (FR-5). */
  metered: boolean;
  /** Present only when a safety check has something to say — and on revert, only when it failed. */
  report: PreservationReport | null;
}

/**
 * Revert one page to a stored version.
 *
 * The safety checks run **invisibly** (spec 01 §10): the merchant sees no report on the way in,
 * and one only surfaces here if a check actually failed — at which point the revert is blocked
 * pending their call. `confirm` is spec 01 §11's *are you sure*, and the server re-checks it
 * before touching the store, so it is not merely a client-side courtesy.
 */
export async function revertPdp(
  storeId: string,
  pdpId: string,
  versionId: string,
  csrfToken: string,
): Promise<RevertResult> {
  const res = await fetch(revertPdpPath(storeId, pdpId), {
    method: "POST",
    headers: mutatingHeaders(csrfToken),
    body: JSON.stringify({ version_id: versionId, confirm: true }),
  });

  if (res.status === 402) {
    // The server ships a machine-readable `reason`; the client authors the sentence (D-023). A
    // revoked/expired authorization reads differently than a first-time one; the remedy — re-
    // authorize — is the same, so both surface as `write_consent_required`.
    const body = (await res.json().catch(() => null)) as { detail?: { reason?: string } } | null;
    const revoked = body?.detail?.reason === "write_authorization_revoked";
    return {
      status: "write_consent_required",
      message: revoked
        ? "Your write authorization is no longer valid — re-authorize to put a version back. Nothing on your live store has changed."
        : "Putting a version back on your store needs a one-time authorization from you.",
      pdp_id: pdpId,
      target_version_id: versionId,
      version_id: null,
      provenance: null,
      metered: false,
      report: null,
    };
  }
  if (res.ok) return (await res.json()) as RevertResult;

  // 409 carries two different bodies: a re-presented revert *outcome* (which has a `status`), and
  // a plain `{detail}` precondition failure. Discriminate on the field, not the status code —
  // casting blindly would render an outcome-less panel with `status: undefined`.
  const body = (await res.json().catch(() => null)) as
    | (Partial<RevertResult> & { detail?: unknown })
    | null;
  if (res.status === 409 && typeof body?.status === "string") return body as RevertResult;

  const detail = typeof body?.detail === "string" ? body.detail : null;
  throw new ApiError(
    res.status,
    detail ?? "Your live site is untouched — that request didn't complete.",
  );
}

// --- bulk runs ------------------------------------------------------------------------------------
export interface BulkRunVersions {
  bulk_run_id: string;
  version_count: number;
  pdp_count: number;
  pdp_ids: string[];
  first_at: string | null;
  last_at: string | null;
  versions: Version[];
}

export async function fetchBulkRun(
  storeId: string,
  bulkRunId: string,
): Promise<BulkRunVersions> {
  return getJson<BulkRunVersions>(
    bulkRunVersionsPath(storeId, bulkRunId),
    "Couldn't load that batch just now.",
  );
}

export interface BulkRevertItem {
  pdp_id: string;
  target_version_id: string;
  status: string;
  message: string;
  settled: boolean;
  version_id: string | null;
}

export interface BulkRevertJob {
  job_id: string;
  bulk_run_id: string;
  /** queued → running → succeeded / paused / failed. */
  state: string;
  pages: number;
  reverted: number;
  already_reverted: number;
  failed: number;
  items: BulkRevertItem[];
}

/**
 * Put a whole batch back. Answers **202 + a job** (spec 06 §3) — the work has been accepted, not
 * finished, so the caller polls {@link fetchBulkRevertJob} for progress. Asking twice while a
 * revert of the same run is in flight returns the same job rather than racing a second one over
 * the same live pages.
 */
export async function revertBulkRun(
  storeId: string,
  bulkRunId: string,
  csrfToken: string,
): Promise<BulkRevertJob> {
  const res = await fetch(bulkRunRevertPath(storeId, bulkRunId), {
    method: "POST",
    headers: mutatingHeaders(csrfToken),
    body: JSON.stringify({ confirm: true }),
  });
  if (!res.ok) {
    const detail = await res
      .json()
      .then((b: { detail?: string }) => b.detail)
      .catch(() => null);
    throw new ApiError(
      res.status,
      detail ?? "Your live site is untouched — that batch didn't start.",
    );
  }
  return (await res.json()) as BulkRevertJob;
}

export async function fetchBulkRevertJob(
  storeId: string,
  bulkRunId: string,
): Promise<BulkRevertJob> {
  return getJson<BulkRevertJob>(
    bulkRunRevertPath(storeId, bulkRunId),
    "Couldn't check on that batch just now.",
  );
}

/** A job is done when it stops moving — succeeded, paused for a decision, or failed. */
export function isJobFinished(job: BulkRevertJob): boolean {
  return job.state === "succeeded" || job.state === "paused" || job.state === "failed";
}
