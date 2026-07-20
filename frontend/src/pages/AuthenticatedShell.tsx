import { useCallback, useEffect, useState } from "react";

import type { InstanceIdentity } from "../api/health";
import { fetchStores, type StoreListing } from "../api/onboarding";
import { AppShell } from "../components/AppShell";
import { StoreSwitcher } from "../components/StoreSwitcher";
import { OnboardingWizard } from "../onboarding/OnboardingWizard";
import "./AuthenticatedShell.css";

interface Props {
  instance: InstanceIdentity | null;
  onSignOut?: () => void;
}

type Onboarding = "checking" | "needed" | "complete";

/**
 * The signed-in surface. Onboarding is a **blocking wizard** (spec 01 §1, IA doc §4): the app
 * shows nothing else until a store connection exists. On mount we ask the account layer whether
 * the caller holds a seat on any store — none ⇒ the wizard fills the surface; otherwise the
 * workspace placeholder (the editor-on-the-page IA lands in later units).
 */
export function AuthenticatedShell({ instance, onSignOut }: Props) {
  const [state, setState] = useState<Onboarding>("checking");
  const [stores, setStores] = useState<StoreListing[]>([]);

  const refresh = useCallback(async () => {
    try {
      const rows = await fetchStores();
      setStores(rows);
      setState(rows.length > 0 ? "complete" : "needed");
    } catch {
      // If we cannot tell, default to the wizard — the app does nothing without a connection.
      setState("needed");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return (
    <AppShell
      instance={instance}
      topbarRight={
        <>
          <StoreSwitcher />
          <button type="button" className="btn btn-secondary signout-btn" onClick={onSignOut}>
            Sign out
          </button>
        </>
      }
    >
      {state === "checking" && (
        <div className="authed-placeholder">
          <p className="placeholder-copy">Loading your workspace…</p>
        </div>
      )}

      {state === "needed" && <OnboardingWizard onComplete={() => void refresh()} />}

      {state === "complete" && (
        <div className="authed-placeholder">
          <h2 className="section-title">Workspace</h2>
          <p className="placeholder-copy">
            {stores.length === 1
              ? `${stores[0]!.name} is connected. Paste any product's URL from your site to start.`
              : "Your stores are connected. Paste any product's URL to start working on it."}
          </p>
        </div>
      )}
    </AppShell>
  );
}
