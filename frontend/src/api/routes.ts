// Backend route constants. Auth endpoints are owned by unit 3 (the auth API); these are the
// single place the SPA names them, so reconciling with the landed auth routes is a one-line
// change rather than a hunt. Values follow ADR 0009 (Google OAuth via OIDC / authlib;
// session-cookie login).

// The OIDC seam's redirect route: hitting it starts the Google sign-in hand-off on the
// backend (a full-page navigation, not fetch — the browser must follow the 302 to Google).
export const GOOGLE_LOGIN_PATH = "/api/auth/google/login";

// Email + password session login (server-side sessions in Postgres — ADR 0009).
export const PASSWORD_LOGIN_PATH = "/api/auth/login";

// Instance identity surface (spec 07 §3) — already live from unit 1.
export const HEALTH_PATH = "/health";
