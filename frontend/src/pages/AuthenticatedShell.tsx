import { useCallback, useEffect, useState } from "react";

import type { InstanceIdentity } from "../api/health";
import { fetchStores, type StoreListing } from "../api/onboarding";
import { AppShell } from "../components/AppShell";
import { StoreSwitcher } from "../components/StoreSwitcher";
import { EditorPage } from "../editor/EditorPage";
import { OnboardingWizard } from "../onboarding/OnboardingWizard";
import { MetricsTrackerPage } from "../metrics/MetricsTrackerPage";
import { VersionManagerPage } from "../versions/VersionManagerPage";
import type { VersionHandoff } from "../versions/VersionHistory";
import "./AuthenticatedShell.css";

interface Props {
  instance: InstanceIdentity | null;
  onSignOut?: () => void;
}

type Onboarding = "checking" | "needed" | "complete";
/** The workspace surfaces that exist today. Bulk actions and settings land in later units. */
type Workspace = "editor" | "versions" | "metrics";

/**
 * The signed-in surface. Onboarding is a **blocking wizard** (spec 01 §1, IA doc §4): the app
 * shows nothing else until a store connection exists. On mount we ask the account layer whether
 * the caller holds a seat on any store — none ⇒ the wizard fills the surface; otherwise the
 * workspace.
 *
 * The shell owns the editor ↔ Version Manager hand-off, because it is the only place that sees
 * both. Two pieces of state cross between them and neither belongs to either page: the version a
 * merchant chose to *edit* (the Version Manager hands it over; the editor loads it as the working
 * copy), and whether the editor currently holds unsaved work (which the Version Manager needs in
 * order to decide whether "edit this version" warns first).
 */
export function AuthenticatedShell({ instance, onSignOut }: Props) {
  const [state, setState] = useState<Onboarding>("checking");
  const [stores, setStores] = useState<StoreListing[]>([]);
  const [workspace, setWorkspace] = useState<Workspace>("editor");
  const [handoff, setHandoff] = useState<VersionHandoff | null>(null);
  const [versionFocus, setVersionFocus] = useState<string | null>(null);
  const [wipDirty, setWipDirty] = useState(false);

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

  const openVersionInEditor = useCallback((next: VersionHandoff) => {
    setHandoff(next);
    setWorkspace("editor");
  }, []);

  // The M5 → M4 hand-off: a version the tracker attributed a number to, opened where its history
  // lives. The tracker never renders version content itself — the Version Manager owns that.
  const openVersionManager = useCallback((_pdpId: string, versionId?: string) => {
    setVersionFocus(versionId ?? null);
    setWorkspace("versions");
  }, []);

  const store = stores[0];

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

      {state === "complete" && store && (
        <>
          <nav className="workspace-nav" aria-label="Workspace">
            <button
              type="button"
              className={workspace === "editor" ? "workspace-tab is-active" : "workspace-tab"}
              aria-current={workspace === "editor"}
              onClick={() => setWorkspace("editor")}
            >
              Editor
            </button>
            <button
              type="button"
              className={workspace === "versions" ? "workspace-tab is-active" : "workspace-tab"}
              aria-current={workspace === "versions"}
              onClick={() => setWorkspace("versions")}
            >
              Version history
            </button>
            <button
              type="button"
              className={workspace === "metrics" ? "workspace-tab is-active" : "workspace-tab"}
              aria-current={workspace === "metrics"}
              onClick={() => setWorkspace("metrics")}
            >
              Metrics
            </button>
          </nav>

          {workspace === "editor" && (
            <EditorPage
              storeId={store.store_id}
              storeName={store.name}
              versionHandoff={handoff}
              onWipDirtyChange={setWipDirty}
            />
          )}
          {workspace === "versions" && (
            <VersionManagerPage
              key={versionFocus ?? "versions"}
              storeId={store.store_id}
              hasUnsavedWip={wipDirty}
              onEditVersion={openVersionInEditor}
              onOpenEditor={() => setWorkspace("editor")}
              onOpenMetrics={() => setWorkspace("metrics")}
            />
          )}
          {workspace === "metrics" && (
            <MetricsTrackerPage
              storeId={store.store_id}
              onOpenVersionManager={openVersionManager}
            />
          )}
        </>
      )}
    </AppShell>
  );
}
