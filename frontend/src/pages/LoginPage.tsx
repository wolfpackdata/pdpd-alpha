import { useState, type FormEvent } from "react";

import { loginWithPassword, startGoogleLogin } from "../api/auth";
import "./LoginPage.css";

interface Props {
  onSignedIn?: () => void;
}

/**
 * Login — email + password, plus "Sign in with Google" wired to the OIDC seam's redirect
 * route (ADR 0009 auth row). Bespoke, minimal (design principle 1). Merchant-native, no
 * jargon (principle 4); Petey's register stays dead straight here (principle 5).
 */
export function LoginPage({ onSignedIn }: Props) {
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
      if (result.ok) {
        onSignedIn?.();
      } else {
        setError(result.detail ?? "Sign-in failed. Check your email and password.");
      }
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
    <div className="login-page">
      <section className="login-card panel" aria-labelledby="login-heading">
        <h1 id="login-heading" className="login-heading">
          Sign in to pdpd
        </h1>

        <form className="login-form" onSubmit={handleSubmit} noValidate>
          <div className="field">
            <label htmlFor="login-email">Email</label>
            <input
              id="login-email"
              className="input"
              type="email"
              name="email"
              autoComplete="email"
              placeholder="you@store.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>

          <div className="field">
            <label htmlFor="login-password">Password</label>
            <input
              id="login-password"
              className="input"
              type="password"
              name="password"
              autoComplete="current-password"
              placeholder="Your password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </div>

          {error && (
            <p className="login-error" role="alert">
              {error}
            </p>
          )}

          <button type="submit" className="btn btn-primary login-submit" disabled={submitting}>
            {submitting ? "Signing in…" : "Sign in"}
          </button>
        </form>

        <div className="login-divider" aria-hidden="true">
          <span>or</span>
        </div>

        <button
          type="button"
          className="btn btn-secondary login-google"
          onClick={handleGoogle}
        >
          Sign in with Google
        </button>
      </section>
    </div>
  );
}
