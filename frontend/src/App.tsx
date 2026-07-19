import { useState } from "react";

import { AppShell } from "./components/AppShell";
import { useHealth } from "./hooks/useHealth";
import { AuthenticatedShell } from "./pages/AuthenticatedShell";
import { LoginPage } from "./pages/LoginPage";

/**
 * Root. Auth state is a local placeholder in this scaffold — real session detection lands
 * with unit 3's auth API. The instance-identity surface (spec 07 §3) is read once from
 * /health and shown on every page, signed in or not.
 */
export function App() {
  const { data } = useHealth();
  const instance = data?.instance ?? null;
  const [signedIn, setSignedIn] = useState(false);

  if (signedIn) {
    return <AuthenticatedShell instance={instance} onSignOut={() => setSignedIn(false)} />;
  }

  return (
    <AppShell instance={instance}>
      <LoginPage onSignedIn={() => setSignedIn(true)} />
    </AppShell>
  );
}
