import { useCallback, useEffect, useState } from "react";

import { InstanceBadge } from "../components/InstanceBadge";
import { useHealth } from "../hooks/useHealth";
import { fetchSession, fetchStores, type SessionInfo, type StoreListing } from "./api";
import "./mobile.css";
import { MobileJobs } from "./screens/MobileJobs";
import { MobileLogin } from "./screens/MobileLogin";
import { MobileNotifications } from "./screens/MobileNotifications";
import { MobilePdps } from "./screens/MobilePdps";
import { MobileReporting } from "./screens/MobileReporting";
import { MobileTeam } from "./screens/MobileTeam";

type Tab = "reporting" | "pdps" | "jobs" | "alerts" | "team";

const TABS: { id: Tab; label: string; glyph: string }[] = [
  { id: "reporting", label: "Reporting", glyph: "◧" },
  { id: "pdps", label: "Pages", glyph: "▤" },
  { id: "jobs", label: "Activity", glyph: "≡" },
  { id: "alerts", label: "Alerts", glyph: "◔" },
  { id: "team", label: "Team", glyph: "⚇" },
];

/**
 * The mobile route group's root (ADR 0005). A dedicated **viewer-and-revert** shell — its own
 * surface, not a responsive collapse of the desktop panels. Returning login only (no signup, no
 * connect); once signed in, a phone-shaped set of viewer screens plus revert. The surface header
 * is already installed by main.tsx before this mounts, so every call below is mobile-scoped.
 */
export function MobileApp() {
  const { data: health } = useHealth();
  const [session, setSession] = useState<SessionInfo | null>(null);
  const [checked, setChecked] = useState(false);
  const [stores, setStores] = useState<StoreListing[]>([]);
  const [storeId, setStoreId] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("reporting");

  const loadSession = useCallback(async () => {
    const s = await fetchSession().catch(() => null);
    setSession(s);
    setChecked(true);
    if (s) {
      const list = await fetchStores().catch(() => []);
      setStores(list);
      setStoreId((prev) => prev ?? list[0]?.store_id ?? null);
    }
  }, []);

  useEffect(() => {
    void loadSession();
  }, [loadSession]);

  if (!checked) {
    return (
      <div className="m-app m-app--loading" aria-busy="true">
        <p className="m-muted">Loading…</p>
      </div>
    );
  }

  if (!session) {
    return (
      <div className="m-app">
        <header className="m-topbar">
          <span className="m-wordmark">pdpd</span>
          <InstanceBadge instance={health?.instance ?? null} />
        </header>
        <MobileLogin onSignedIn={() => void loadSession()} />
      </div>
    );
  }

  const activeStore = stores.find((s) => s.store_id === storeId) ?? null;
  const isAdmin = activeStore?.role === "admin";

  return (
    <div className="m-app">
      <header className="m-topbar">
        <span className="m-wordmark">pdpd</span>
        <InstanceBadge instance={health?.instance ?? null} />
      </header>

      {stores.length > 0 && (
        <div className="m-storebar">
          <label className="m-storebar__label" htmlFor="m-store">
            Store
          </label>
          <select
            id="m-store"
            className="m-select"
            value={storeId ?? ""}
            onChange={(e) => setStoreId(e.target.value)}
          >
            {stores.map((s) => (
              <option key={s.store_id} value={s.store_id}>
                {s.name}
              </option>
            ))}
          </select>
        </div>
      )}

      <main className="m-main">
        {!activeStore ? (
          <p className="m-muted m-pad">No stores on this account. Finish setup on a desktop.</p>
        ) : tab === "reporting" ? (
          <MobileReporting storeId={activeStore.store_id} />
        ) : tab === "pdps" ? (
          <MobilePdps storeId={activeStore.store_id} csrf={session.csrf_token} />
        ) : tab === "jobs" ? (
          <MobileJobs storeId={activeStore.store_id} />
        ) : tab === "alerts" ? (
          <MobileNotifications storeId={activeStore.store_id} csrf={session.csrf_token} />
        ) : (
          <MobileTeam
            storeId={activeStore.store_id}
            isAdmin={isAdmin}
            csrf={session.csrf_token}
          />
        )}
      </main>

      <nav className="m-tabbar" aria-label="Mobile sections">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            className={`m-tab${tab === t.id ? " m-tab--active" : ""}`}
            aria-current={tab === t.id ? "page" : undefined}
            onClick={() => setTab(t.id)}
          >
            <span className="m-tab__glyph" aria-hidden="true">
              {t.glyph}
            </span>
            <span className="m-tab__label">{t.label}</span>
          </button>
        ))}
      </nav>
    </div>
  );
}
