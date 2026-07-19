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

// Instance identity surface (spec 07 §3) — already live from unit 1.
export const HEALTH_PATH = "/health";
