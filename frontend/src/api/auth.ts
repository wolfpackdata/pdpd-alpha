// Auth calls against the unit-3 API. This scaffold wires the surfaces; the endpoints land
// with unit 3. Password login POSTs credentials for a server-side session (ADR 0009); Google
// sign-in is a full-page navigation to the OIDC redirect route (the browser follows the 302).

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

/** Start the Google OIDC hand-off. A navigation, not a fetch — the backend 302s to Google. */
export function startGoogleLogin(): void {
  window.location.assign(GOOGLE_LOGIN_PATH);
}
