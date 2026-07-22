// The publish surfaces' API layer (spec 01 §8; issue #44) — the single place the publish UI
// names its backend routes.
//
// Two paths, one vocabulary. On **paid**, pdpd performs the write and can therefore refuse it:
// a hard fail from the safety check blocks, and only a typed per-product override gets through.
// On **free**, the merchant is the publish mechanism, so the same findings arrive as a warning
// and pdpd's only real decision comes afterwards — did the paste actually land on the live page.
//
// Every non-success outcome here is a *state the user acts on*, not an exception to swallow:
// `your_page_changed`, `judge_blocked`, `auto_reverted` and friends come back as structured
// bodies on a 409, and this module hands them to the UI unchanged rather than collapsing them
// into a generic error.

import { ApiError } from "./editor";
import {
  freeCheckPath,
  freeClipboardPath,
  publishConsentPath,
  publishPdpPath,
  publishPreflightPath,
} from "./routes";

function mutatingHeaders(csrfToken: string): HeadersInit {
  return {
    "Content-Type": "application/json",
    Accept: "application/json",
    "X-CSRF-Token": csrfToken,
  };
}

// --- the Preservation Report (shared by both paths) --------------------------------------------
export interface ReportGroup {
  cause: string;
  severity: "hard" | "soft";
  /** The business consequence, in the merchant's terms — what breaks on their store. */
  consequence: string;
  count: number;
  details: string[];
}

export interface PreservationReport {
  outcome: "pass" | "soft_fail" | "hard_fail";
  headline: string;
  groups: ReportGroup[];
  actions: string[];
  /** Per-product, typed, logged — never a bulk button (judge research §7). */
  allow_publish_anyway: boolean;
}

// --- preflight (the §8 mapping precondition) ---------------------------------------------------
export interface PublishPreflight {
  can_publish: boolean;
  mapped: Record<string, string>;
  unmapped_writable: string[];
  description_mapped: boolean;
  write_consent_granted: boolean;
  mapping_path: string;
  blocked_reason: string | null;
}

export async function fetchPreflight(storeId: string): Promise<PublishPreflight> {
  const res = await fetch(publishPreflightPath(storeId), {
    headers: { Accept: "application/json" },
  });
  if (!res.ok) throw new ApiError(res.status, "Couldn't check this store's publish settings.");
  return (await res.json()) as PublishPreflight;
}

// --- write consent (D-013) ---------------------------------------------------------------------
export interface ConsentResult {
  connection_id: string;
  scope: string;
  platform_identity_email: string;
  created: boolean;
}

export async function grantWriteConsent(
  storeId: string,
  csrfToken: string,
  consentingEmail: string,
): Promise<ConsentResult> {
  const res = await fetch(publishConsentPath(storeId), {
    method: "POST",
    headers: mutatingHeaders(csrfToken),
    body: JSON.stringify({ consenting_email: consentingEmail, granted_scopes: ["write_products"] }),
  });
  if (!res.ok) {
    const detail = await res
      .json()
      .then((b: { detail?: string }) => b.detail)
      .catch(() => null);
    throw new ApiError(
      res.status,
      detail ?? "That authorization didn't go through. Nothing was changed on your store.",
    );
  }
  return (await res.json()) as ConsentResult;
}

// --- the paid publish sequence -----------------------------------------------------------------
export type PublishStatus =
  | "published"
  | "your_page_changed"
  | "judge_blocked"
  | "refused_builder"
  | "refused_headless"
  | "auto_reverted"
  | "push_failed"
  /** Client-side only: the write authorization is missing and must be granted first (402). */
  | "write_consent_required";

export interface PublishResult {
  status: PublishStatus;
  message: string;
  snapshot_ref: string | null;
  version_id: string | null;
  diff_ref: string | null;
  judge_outcome: string | null;
  reverted: boolean;
  media_published: number;
  conflict_reason: string | null;
  report: PreservationReport | null;
}

export interface PublishOverride {
  reason: string;
  typed_confirmation: string;
}

/**
 * Run the paid publish. Resolves for every publish *outcome* — including the ones that refuse —
 * because each is the user's next decision, not a failure of the request. Only a genuinely
 * broken call (auth, network, a 5xx) throws.
 */
export async function publishPdp(
  storeId: string,
  pdpId: string,
  csrfToken: string,
  override?: PublishOverride,
): Promise<PublishResult> {
  const res = await fetch(publishPdpPath(storeId, pdpId), {
    method: "POST",
    headers: mutatingHeaders(csrfToken),
    body: JSON.stringify(override ? { override } : {}),
  });

  if (res.status === 402) {
    // The write-authorization moment — an actionable state, not an error. The server ships a
    // machine-readable `reason` (D-023: the client authors the sentence, never the server): a
    // revoked/expired authorization is a different sentence than a first-time one, but the remedy
    // is identical — re-authorize — so both drive the same `write_consent_required` prompt.
    const body = (await res.json().catch(() => null)) as {
      detail?: { reason?: string };
    } | null;
    const revoked = body?.detail?.reason === "write_authorization_revoked";
    return {
      status: "write_consent_required",
      message: revoked
        ? "Your write authorization is no longer valid — re-authorize to publish. Nothing on your live store has changed."
        : "Publishing to your live store needs a one-time authorization from you.",
      snapshot_ref: null,
      version_id: null,
      diff_ref: null,
      judge_outcome: null,
      reverted: false,
      media_published: 0,
      conflict_reason: null,
      report: null,
    };
  }
  if (res.ok) return (await res.json()) as PublishResult;

  // 409 is dual-purpose: every *refusal outcome* (your_page_changed, judge_blocked, a builder /
  // headless refusal, auto_reverted, push_failed) is re-presented as a structured PublishResult,
  // but "nothing to publish" is a plain FastAPI `{detail}`. Discriminate on the outcome field
  // rather than the status code — casting the latter would yield `status: undefined` and render
  // an outcome-less panel.
  const body = (await res.json().catch(() => null)) as
    | (Partial<PublishResult> & { detail?: unknown })
    | null;
  if (res.status === 409 && typeof body?.status === "string") return body as PublishResult;

  // A malformed "publish anyway" (400) carries the exact phrase the user has to type; a bare
  // "that didn't complete" would strip the one thing that makes the refusal actionable.
  const detail = typeof body?.detail === "string" ? body.detail : null;
  throw new ApiError(
    res.status,
    detail ?? "Your live site is untouched — that request didn't complete.",
  );
}

// --- the free clipboard path -------------------------------------------------------------------
export interface ClipboardPackage {
  format: string;
  /** `text/plain` on purpose: HTML source, pasted into the editor's HTML view — never rich text. */
  mime: string;
  content: string;
  field_label: string;
  html_view_hint: string;
  instructions: string[];
  carries: string[];
  losses: string[];
  lossless: boolean;
}

export interface ClipboardHandoff {
  report: PreservationReport;
  /** Always false: on free the safety check warns, it never gates. */
  blocks: boolean;
  clipboard: ClipboardPackage;
  headline: string;
  keep_working_label: string;
  check_label: string;
}

export async function fetchClipboardHandoff(
  storeId: string,
  pdpId: string,
  csrfToken: string,
): Promise<ClipboardHandoff> {
  const res = await fetch(freeClipboardPath(storeId, pdpId), {
    method: "POST",
    headers: mutatingHeaders(csrfToken),
  });
  if (!res.ok) {
    const detail = await res
      .json()
      .then((b: { detail?: string }) => b.detail)
      .catch(() => null);
    throw new ApiError(res.status, detail ?? "Couldn't get this version ready to copy.");
  }
  return (await res.json()) as ClipboardHandoff;
}

export type CheckStatus =
  | "verified"
  | "already_published"
  | "not_found_on_page"
  | "page_unreadable"
  | "cannot_verify";

export interface CheckResult {
  status: CheckStatus;
  message: string;
  /** This check recorded a new version. Strict: a repeat check is `settled` but not `verified`. */
  verified: boolean;
  /** The change is live and recorded — present it as done, with nothing to retry. */
  settled: boolean;
  ratio: number;
  version_id: string | null;
  diff_ref: string | null;
}

/** "I pasted and launched, now check" — every outcome resolves; an honest no is an answer. */
export async function checkPaste(
  storeId: string,
  pdpId: string,
  csrfToken: string,
): Promise<CheckResult> {
  const res = await fetch(freeCheckPath(storeId, pdpId), {
    method: "POST",
    headers: mutatingHeaders(csrfToken),
  });
  if (!res.ok) throw new ApiError(res.status, "Couldn't check your live page just now.");
  return (await res.json()) as CheckResult;
}

/**
 * Put the package on the clipboard as **plain text**.
 *
 * Writing HTML source as `text/plain` is the whole point: handed over as `text/html`, the
 * browser and the merchant's admin editor would re-render it as rich text and silently drop the
 * scripts, shortcodes and structured data the safety check just promised to preserve.
 */
export async function copyPackage(pkg: ClipboardPackage): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(pkg.content);
    return true;
  } catch {
    return false;
  }
}
