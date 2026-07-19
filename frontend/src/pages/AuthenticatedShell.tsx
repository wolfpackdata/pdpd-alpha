import type { InstanceIdentity } from "../api/health";
import { AppShell } from "../components/AppShell";
import { StoreSwitcher } from "../components/StoreSwitcher";
import "./AuthenticatedShell.css";

interface Props {
  instance: InstanceIdentity | null;
  onSignOut?: () => void;
}

/**
 * The signed-in surface — a placeholder shell. The editor-opens-on-the-page IA (design
 * principle 3, IA doc) lands in later units; this holds the authenticated chrome: the topbar
 * with the store-switcher stub and the ever-present instance-identity surface (spec 07 §3).
 */
export function AuthenticatedShell({ instance, onSignOut }: Props) {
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
      <div className="authed-placeholder">
        <h2 className="section-title">Workspace</h2>
        <p className="placeholder-copy">
          Your catalog lands here. Connect a store to start working on product pages.
        </p>
      </div>
    </AppShell>
  );
}
