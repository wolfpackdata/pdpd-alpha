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
