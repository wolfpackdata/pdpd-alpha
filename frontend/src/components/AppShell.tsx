import type { ReactNode } from "react";

import type { InstanceIdentity } from "../api/health";
import { InstanceBadge } from "./InstanceBadge";
import "./AppShell.css";

interface Props {
  instance: InstanceIdentity | null;
  topbarRight?: ReactNode;
  children: ReactNode;
}

/**
 * The chrome every page lives in. The topbar carries the instance-identity surface (spec 07
 * §3) on the right, so which instance you are in — and the test badge — is visible on every
 * page, authenticated or not. Bespoke, minimal (design principle 1; no heavy UI kit).
 */
export function AppShell({ instance, topbarRight, children }: Props) {
  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-left">
          <span className="wordmark">pdpd</span>
        </div>
        <div className="topbar-right">
          {topbarRight}
          <InstanceBadge instance={instance} />
        </div>
      </header>
      <main className="app-main">{children}</main>
    </div>
  );
}
