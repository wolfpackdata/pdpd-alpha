// Auth calls against the unit-3 API (landed under `/auth/*`). Password login POSTs credentials
// for a server-side session (ADR 0009); Google sign-in fetches the OIDC start endpoint for its
// authorize URL, then navigates the browser there to begin the hand-off.

import { GOOGLE_LOGIN_PATH, PASSWORD_LOGIN_PATH } from "./routes";

export interface LoginResult {
  ok: boolean;
  detail?: string;
}

export async function loginWithPassword(email: string, password: string): Promise<LoginResult> {
  const res = await fetch(PASSWORD_LOGIN_PATH, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (res.ok) {
    return { ok: true };
  }
  let detail = `sign-in failed (${res.status})`;
  try {
    const body = (await res.json()) as { detail?: string };
    if (body.detail) detail = body.detail;
  } catch {
    /* non-JSON error body — keep the status-based message */
  }
  return { ok: false, detail };
}

export interface OidcStart {
  authorization_url: string;
  state: string;
}

/**
 * Start the Google OIDC hand-off. The backend's start endpoint is a JSON route that mints
 * anti-forgery `state` (setting its cookie) and returns the Google authorize URL; fetch it,
 * then navigate the browser to `authorization_url`. Throws if the start endpoint is unreachable
 * or errors, so the caller can surface a sign-in error.
 */
export async function startGoogleLogin(): Promise<void> {
  const res = await fetch(GOOGLE_LOGIN_PATH, { headers: { Accept: "application/json" } });
  if (!res.ok) {
    throw new Error(`could not start Google sign-in (${res.status})`);
  }
  const body = (await res.json()) as OidcStart;
  window.location.assign(body.authorization_url);
}
