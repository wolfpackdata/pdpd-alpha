import { useCallback, useEffect, useState } from "react";

import { fetchAuthSession } from "../api/editor";
import { fetchTeam, setMetricsVisibility, type Seat } from "../api/metrics";
import * as copy from "./copy";

interface Props {
  storeId: string;
  /** Test seams. */
  initialSeats?: Seat[];
  initialCsrf?: string;
}

/**
 * **Who can see metrics** — the team-settings surface for the per-user grant (spec 08 §6, R7 Q25).
 *
 * Metrics are admin-by-default; this panel is where an admin opens the surface to a `regular`
 * member. The checkbox writes `store_user.metrics_visibility`, the *same* flag the API's
 * `require_metrics_visibility` dependency reads — so what happens here is a real permission
 * change, not a UI preference. That is the point worth being loud about: revoking here does not
 * hide a tab, it makes the server refuse the data.
 */
export function MetricsVisibilityPanel({ storeId, initialSeats, initialCsrf }: Props) {
  const [seats, setSeats] = useState<Seat[] | null>(initialSeats ?? null);
  const [csrfToken, setCsrfToken] = useState(initialCsrf ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const team = await fetchTeam(storeId);
      setSeats(team.seats);
    } catch {
      setSeats([]);
      setError("Couldn't load your team just now.");
    }
  }, [storeId]);

  useEffect(() => {
    if (initialSeats) return;
    void load();
    void (async () => {
      try {
        const s = await fetchAuthSession();
        setCsrfToken(s.csrf_token);
      } catch {
        /* the grant call surfaces its own auth error */
      }
    })();
  }, [load, initialSeats]);

  const toggle = async (seat: Seat, next: boolean) => {
    setError(null);
    setBusy(seat.user_id);
    try {
      const updated = await setMetricsVisibility(storeId, seat.user_id, next, csrfToken);
      setSeats((prev) =>
        (prev ?? []).map((s) => (s.user_id === updated.user_id ? updated : s)),
      );
    } catch {
      setError("Couldn't change that person's metrics access. Nothing was changed.");
    } finally {
      setBusy(null);
    }
  };

  if (seats === null) return <p className="mt-muted">Loading your team…</p>;

  return (
    <section className="mt-visibility" aria-label="Metrics access">
      <h2>Who can see metrics</h2>
      <p className="mt-muted">{copy.FORBIDDEN_BODY}</p>
      {error && (
        <p className="mt-error" role="alert">
          {error}
        </p>
      )}
      <ul>
        {seats.map((seat) => (
          <li key={seat.user_id}>
            <span>{seat.email ?? seat.user_id}</span>
            <span className="mt-role">{seat.role}</span>
            {seat.role === "admin" ? (
              <span className="mt-muted">Admins always see metrics.</span>
            ) : (
              <>
                <input
                  type="checkbox"
                  checked={seat.metrics_visibility}
                  disabled={busy === seat.user_id}
                  onChange={(e) => void toggle(seat, e.target.checked)}
                  aria-label={`Metrics access for ${seat.email ?? seat.user_id}`}
                />
                <span>Can see metrics</span>
              </>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
