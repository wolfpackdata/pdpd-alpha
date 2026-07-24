import { useState, type FormEvent } from "react";

import { loginWithPassword, startGoogleLogin } from "../../api/auth";

interface Props {
  onSignedIn: () => void;
}

/**
 * The mobile login — **returning login only** (ADR 0005). Email + password or Google, exactly as
 * desktop, but there is deliberately **no signup link and no store-connect** here: session
 * issuance assumes a desktop-completed onboarding. A phone signs a returning user back in; it
 * never onboards a new one. (The server refuses `/auth/signup` and `/connect/*` on this surface
 * regardless, so the absence here is the honest UI over a server-enforced rule, not the control.)
 */
export function MobileLogin({ onSignedIn }: Props) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const result = await loginWithPassword(email, password);
      if (result.ok) onSignedIn();
      else setError(result.detail ?? "Sign-in failed. Check your email and password.");
    } catch {
      setError("Could not reach the server. Try again.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleGoogle() {
    setError(null);
    try {
      await startGoogleLogin();
    } catch {
      setError("Could not start Google sign-in. Try again.");
    }
  }

  return (
    <section className="m-login" aria-labelledby="m-login-heading">
      <h1 id="m-login-heading" className="m-login__heading">
        Sign in to pdpd
      </h1>
      <p className="m-muted">Sign in to view your catalog and revert changes on the go.</p>

      <form className="m-form" onSubmit={handleSubmit} noValidate>
        <label className="m-field">
          <span>Email</span>
          <input
            className="m-input"
            type="email"
            name="email"
            autoComplete="email"
            inputMode="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
        </label>
        <label className="m-field">
          <span>Password</span>
          <input
            className="m-input"
            type="password"
            name="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </label>

        {error && (
          <p className="m-error" role="alert">
            {error}
          </p>
        )}

        <button type="submit" className="m-btn m-btn--primary" disabled={submitting}>
          {submitting ? "Signing in…" : "Sign in"}
        </button>
      </form>

      <div className="m-or" aria-hidden="true">
        <span>or</span>
      </div>

      <button type="button" className="m-btn m-btn--secondary" onClick={handleGoogle}>
        Sign in with Google
      </button>
    </section>
  );
}
