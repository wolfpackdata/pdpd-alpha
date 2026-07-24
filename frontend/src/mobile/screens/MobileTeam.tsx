import { useEffect, useState } from "react";

import {
  fetchTeam,
  setSeatMetricsVisibility,
  setSeatRole,
  type TeamSeat,
  type TeamView,
} from "../api";
import { seatRoleCopy } from "../copy";

interface Props {
  storeId: string;
  isAdmin: boolean;
  csrf: string;
}

/**
 * Team settings (ADR 0005): admin-only editing of seats/roles and the metrics-visibility grant.
 * A non-admin sees the roster **read-only**; the write controls aren't rendered for them, and the
 * server refuses the write regardless (spec 06 §1) — the hidden control is a courtesy, not the
 * control. The `isAdmin` flag comes from the store switcher's seat role.
 */
export function MobileTeam({ storeId, isAdmin, csrf }: Props) {
  const [team, setTeam] = useState<TeamView | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = () =>
    fetchTeam(storeId)
      .then(setTeam)
      .catch(() => setError("Couldn't load the team just now."));

  useEffect(() => {
    setError(null);
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [storeId]);

  async function changeRole(seat: TeamSeat, role: string) {
    setError(null);
    try {
      await setSeatRole(storeId, seat.user_id, role, csrf);
      await reload();
    } catch {
      setError("That change was refused. Team edits need an admin seat.");
    }
  }

  async function toggleMetrics(seat: TeamSeat) {
    setError(null);
    try {
      await setSeatMetricsVisibility(storeId, seat.user_id, !seat.metrics_visibility, csrf);
      await reload();
    } catch {
      setError("That change was refused. Team edits need an admin seat.");
    }
  }

  return (
    <div className="m-screen">
      <h2 className="m-h2">
        Team{team ? <span className="m-badge">{team.seat_count}</span> : null}
      </h2>
      {!isAdmin && <p className="m-muted m-pad">You can view the team. Editing needs an admin seat.</p>}
      {error && (
        <p className="m-error m-pad" role="alert">
          {error}
        </p>
      )}
      <ul className="m-list" aria-label="Seats">
        {team?.seats.map((seat) => (
          <li key={seat.user_id} className="m-card">
            <div className="m-card__head m-card__head--static">
              <span className="m-card__title">{seat.email}</span>
              <span className="m-tagline">{seatRoleCopy(seat.role)}</span>
            </div>
            {isAdmin && (
              <div className="m-actions m-actions--wrap">
                <label className="m-inline">
                  Role
                  <select
                    className="m-select m-select--sm"
                    value={seat.role}
                    onChange={(e) => void changeRole(seat, e.target.value)}
                  >
                    <option value="regular">{seatRoleCopy("regular")}</option>
                    <option value="admin">{seatRoleCopy("admin")}</option>
                  </select>
                </label>
                <label className="m-inline">
                  <input
                    type="checkbox"
                    checked={seat.metrics_visibility}
                    onChange={() => void toggleMetrics(seat)}
                  />
                  Sees reporting
                </label>
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
