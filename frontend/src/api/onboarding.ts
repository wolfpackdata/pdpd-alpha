// The onboarding wizard's API layer (spec 01 §1/§8, design 04 §A). One typed module for the
// connect flow, ingestion polling, and the field-mapping surface — the single place the wizard
// names backend routes. Mutating routes carry the session CSRF token (fetched from /auth/session)
// in `X-CSRF-Token`, matching the backend's double-submit guard.

import {
  ACCOUNT_STORES_PATH,
  AUTH_SESSION_PATH,
  CONNECT_DENIED_PATH,
  CONNECT_READ_PATH,
  CONNECT_SESSION_PATH,
  CONNECT_START_PATH,
  fieldMappingDiscoveryPath,
  fieldMappingPath,
  fieldMappingsPath,
  ingestionPath,
} from "./routes";

// --- types -----------------------------------------------------------------------------------
export type Platform = "shopify" | "bigcommerce";

export interface StoreListing {
  store_id: string;
  name: string;
  platform: string;
  role: string;
}

export interface WizardState {
  platform: string | null;
  // "none" | "pending" | "oauth_denied" | "identity_failed" | "connected"
  status: string;
  shop_domain: string | null;
  reason: string | null;
  store_id: string | null;
}

export interface ConnectionProof {
  kind: string; // "revenue_best_seller" | "units_best_seller" | "catalog_signal"
  available: boolean;
  window: string | null;
  sku: string | null;
  product_id: string | null;
  product_title: string | null;
  product_url: string | null;
  revenue: { amount: string; currency_code: string } | null;
  units: number | null;
  catalog_count: number | null;
}

export interface Connection {
  store_id: string;
  connection_id: string;
  platform_identity_email: string;
  ingest_job_id: string;
  proof: ConnectionProof;
  wizard: WizardState;
}

export interface IngestionStatus {
  store_id: string;
  job_id: string | null;
  state: string; // "none" | "pending" | "running" | "paused" | "succeeded" | "failed"
  mode: string | null;
  items_upserted: number;
  pages: number;
  phase: string | null;
  updated_at: string | null;
}

export interface FieldSlot {
  key: string;
  label: string;
  writable: boolean;
  required: boolean;
  help: string;
}

export interface Mapping {
  pdp_field: string;
  platform_address: string;
  mapped_at: string | null;
}

export interface MappingCollection {
  store_id: string;
  slots: FieldSlot[];
  mappings: Mapping[];
  title_mapped: boolean;
  can_finish: boolean;
}

export interface DiscoveryCandidate {
  address: string;
  name: string | null;
  type: string | null;
  description: string | null;
  source: string;
}

export interface Discovery {
  store_id: string;
  slots: FieldSlot[];
  candidates: DiscoveryCandidate[];
}

// A refused connect returns 403 with { detail, wizard } — surfaced as a resumable failure.
export interface ConnectRefused {
  ok: false;
  detail: string;
  wizard: WizardState | null;
}
export type ConnectResult = { ok: true; connection: Connection } | ConnectRefused;

// --- helpers ---------------------------------------------------------------------------------
class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(path, { headers: { Accept: "application/json" } });
  if (!res.ok) {
    throw new ApiError(res.status, `GET ${path} failed (${res.status})`);
  }
  return (await res.json()) as T;
}

async function detailOf(res: Response, fallback: string): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: string };
    if (body.detail) return body.detail;
  } catch {
    /* non-JSON body — keep the fallback */
  }
  return fallback;
}

// --- session (for the CSRF token the mutating routes require) --------------------------------
export interface AuthSession {
  user_id: string;
  email: string;
  scope: string;
  csrf_token: string;
}

export async function fetchAuthSession(): Promise<AuthSession> {
  return getJson<AuthSession>(AUTH_SESSION_PATH);
}

function mutatingHeaders(csrfToken: string): HeadersInit {
  return {
    "Content-Type": "application/json",
    Accept: "application/json",
    "X-CSRF-Token": csrfToken,
  };
}

// --- account / resumption --------------------------------------------------------------------
export async function fetchStores(): Promise<StoreListing[]> {
  return getJson<StoreListing[]>(ACCOUNT_STORES_PATH);
}

export async function fetchWizardState(): Promise<WizardState> {
  return getJson<WizardState>(CONNECT_SESSION_PATH);
}

// --- connect ---------------------------------------------------------------------------------
export async function startConnect(
  csrfToken: string,
  platform: Platform,
  shopDomain?: string,
): Promise<WizardState> {
  const res = await fetch(CONNECT_START_PATH, {
    method: "POST",
    headers: mutatingHeaders(csrfToken),
    body: JSON.stringify({ platform, shop_domain: shopDomain ?? null }),
  });
  if (!res.ok) {
    throw new ApiError(res.status, await detailOf(res, `connect start failed (${res.status})`));
  }
  return (await res.json()) as WizardState;
}

/** Record an OAuth denial so the wizard stays open with the reason shown (resumability). */
export async function denyConnect(
  csrfToken: string,
  platform: Platform,
  reason?: string,
  shopDomain?: string,
): Promise<WizardState> {
  const res = await fetch(CONNECT_DENIED_PATH, {
    method: "POST",
    headers: mutatingHeaders(csrfToken),
    body: JSON.stringify({ platform, shop_domain: shopDomain ?? null, reason }),
  });
  if (!res.ok) {
    throw new ApiError(res.status, await detailOf(res, `connect denied failed (${res.status})`));
  }
  return (await res.json()) as WizardState;
}

/**
 * Complete the read-scope OAuth. In this build the mock adapter is the platform: the consenting
 * email is verified against the store account (the plagiarism gate). A refused identity check or
 * an API failure returns a resumable failure carrying the reason, not a throw.
 */
export async function connectRead(
  csrfToken: string,
  params: {
    platform: Platform;
    consentingEmail: string;
    grantedScopes?: string[];
    shopDomain?: string;
    storeName?: string;
    publicBaseUrl?: string;
  },
): Promise<ConnectResult> {
  let res: Response;
  try {
    res = await fetch(CONNECT_READ_PATH, {
      method: "POST",
      headers: mutatingHeaders(csrfToken),
      body: JSON.stringify({
        platform: params.platform,
        consenting_email: params.consentingEmail,
        granted_scopes: params.grantedScopes ?? ["read_products"],
        shop_domain: params.shopDomain ?? null,
        store_name: params.storeName ?? null,
        public_base_url: params.publicBaseUrl ?? null,
      }),
    });
  } catch {
    return { ok: false, detail: "Could not reach the platform. Your progress is saved.", wizard: null };
  }
  if (res.ok) {
    return { ok: true, connection: (await res.json()) as Connection };
  }
  // A 403 refusal carries { detail, wizard }; other errors carry { detail }.
  let detail = `connect failed (${res.status})`;
  let wizard: WizardState | null = null;
  try {
    const body = (await res.json()) as { detail?: string; wizard?: WizardState };
    if (body.detail) detail = body.detail;
    if (body.wizard) wizard = body.wizard;
  } catch {
    /* non-JSON body */
  }
  return { ok: false, detail, wizard };
}

// --- ingestion -------------------------------------------------------------------------------
export async function fetchIngestion(storeId: string): Promise<IngestionStatus> {
  return getJson<IngestionStatus>(ingestionPath(storeId));
}

// --- field mapping ---------------------------------------------------------------------------
export async function fetchMappings(storeId: string): Promise<MappingCollection> {
  return getJson<MappingCollection>(fieldMappingsPath(storeId));
}

export async function fetchDiscovery(storeId: string): Promise<Discovery> {
  return getJson<Discovery>(fieldMappingDiscoveryPath(storeId));
}

export async function putMapping(
  csrfToken: string,
  storeId: string,
  field: string,
  platformAddress: string,
): Promise<MappingCollection> {
  const res = await fetch(fieldMappingPath(storeId, field), {
    method: "PUT",
    headers: mutatingHeaders(csrfToken),
    body: JSON.stringify({ platform_address: platformAddress }),
  });
  if (!res.ok) {
    throw new ApiError(res.status, await detailOf(res, `mapping failed (${res.status})`));
  }
  return (await res.json()) as MappingCollection;
}

export async function deleteMapping(
  csrfToken: string,
  storeId: string,
  field: string,
): Promise<MappingCollection> {
  const res = await fetch(fieldMappingPath(storeId, field), {
    method: "DELETE",
    headers: mutatingHeaders(csrfToken),
  });
  if (!res.ok) {
    throw new ApiError(res.status, await detailOf(res, `unmap failed (${res.status})`));
  }
  return (await res.json()) as MappingCollection;
}

export { ApiError };
