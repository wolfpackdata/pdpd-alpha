import { useCallback, useEffect, useState } from "react";

import type { InstanceIdentity } from "../api/health";
import { fetchStores, type StoreListing } from "../api/onboarding";
import { AppShell } from "../components/AppShell";
import { StoreSwitcher } from "../components/StoreSwitcher";
import { BulkActionsPage } from "../bulk/BulkActionsPage";
import { SpendToday } from "../bulk/SpendToday";
import { EditorPage } from "../editor/EditorPage";
import { OnboardingWizard } from "../onboarding/OnboardingWizard";
import { MetricsTrackerPage } from "../metrics/MetricsTrackerPage";
import {
  VersionManagerPage,
  type VersionManagerFocus,
} from "../versions/VersionManagerPage";
import type { VersionHandoff } from "../versions/VersionHistory";
import "./AuthenticatedShell.css";

interface Props {
  instance: InstanceIdentity | null;
  onSignOut?: () => void;
}

type Onboarding = "checking" | "needed" | "complete";
/** The workspace surfaces that exist today. */
type Workspace = "editor" | "versions" | "metrics" | "bulk";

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
  const [versionFocus, setVersionFocus] = useState<VersionManagerFocus | null>(null);
  const [metricsFocus, setMetricsFocus] = useState<string | null>(null);
  const [wipDirty, setWipDirty] = useState(false);
  // Bumped whenever a surface spends money, so the always-visible spend indicator re-reads
  // instead of polling. Spec 01 §15 asks for "today's spend always visible"; a figure that goes
  // stale the moment a run publishes would be visible and wrong, which is worse than absent.
  const [spendKey, setSpendKey] = useState(0);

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

  // Switching tabs by hand is not a hand-off, so it carries no focus — and it **clears** the one
  // a previous hand-off left behind. Focus is a one-shot instruction ("open on this page"), not a
  // setting: kept, it would re-apply on every later visit, re-expanding a page the merchant did
  // not ask for and re-opening the dropdown on a stale, non-live version each time.
  const goToWorkspace = useCallback((next: Workspace) => {
    setVersionFocus(null);
    setMetricsFocus(null);
    setWorkspace(next);
  }, []);

  const openVersionInEditor = useCallback((next: VersionHandoff) => {
    setHandoff(next);
    setWorkspace("editor");
  }, []);

  // The M5 → M4 hand-off: a version the tracker attributed a number to, opened where its history
  // lives. The tracker never renders version content itself — the Version Manager owns that.
  // Both identifiers travel as a focus **prop**: routing them through a React `key` only forced a
  // remount and landed the merchant on the unfiltered list (issue #72).
  const openVersionManager = useCallback((pdpId: string, versionId?: string) => {
    setMetricsFocus(null);
    setVersionFocus({ pdpId, versionId: versionId ?? null });
    setWorkspace("versions");
  }, []);

  // The M4 → M5 direction: "see this page's numbers" opens the tracker with that SKU's detail
  // panel already open, rather than the catalog-wide table the merchant would have to re-find it in.
  const openMetrics = useCallback((pdpId: string) => {
    setVersionFocus(null);
    setMetricsFocus(pdpId);
    setWorkspace("metrics");
  }, []);

  const store = stores[0];

  return (
    <AppShell
      instance={instance}
      topbarRight={
        <>
          {store && (
            <SpendToday
              storeId={store.store_id}
              refreshKey={spendKey}
              onOpenUsage={() => goToWorkspace("bulk")}
            />
          )}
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
              onClick={() => goToWorkspace("editor")}
            >
              Editor
            </button>
            <button
              type="button"
              className={workspace === "versions" ? "workspace-tab is-active" : "workspace-tab"}
              aria-current={workspace === "versions"}
              onClick={() => goToWorkspace("versions")}
            >
              Version history
            </button>
            <button
              type="button"
              className={workspace === "metrics" ? "workspace-tab is-active" : "workspace-tab"}
              aria-current={workspace === "metrics"}
              onClick={() => goToWorkspace("metrics")}
            >
              Metrics
            </button>
            <button
              type="button"
              className={workspace === "bulk" ? "workspace-tab is-active" : "workspace-tab"}
              aria-current={workspace === "bulk"}
              onClick={() => goToWorkspace("bulk")}
            >
              Bulk edits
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
              storeId={store.store_id}
              focus={versionFocus}
              hasUnsavedWip={wipDirty}
              onEditVersion={openVersionInEditor}
              onOpenEditor={() => goToWorkspace("editor")}
              onOpenMetrics={openMetrics}
            />
          )}
          {workspace === "bulk" && (
            <BulkActionsPage
              storeId={store.store_id}
              onSpendChanged={() => setSpendKey((n) => n + 1)}
            />
          )}
          {workspace === "metrics" && (
            <MetricsTrackerPage
              storeId={store.store_id}
              focusPdpId={metricsFocus}
              onOpenVersionManager={openVersionManager}
            />
          )}
        </>
      )}
    </AppShell>
  );
}
