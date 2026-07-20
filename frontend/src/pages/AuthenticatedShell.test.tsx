import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";

import { AuthenticatedShell } from "./AuthenticatedShell";
import { installOnboardingServer } from "../test/onboardingServer";
import { testInstance } from "../test/fixtures";

describe("AuthenticatedShell — onboarding is blocking", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("shows the onboarding wizard when the caller has no connected store", async () => {
    installOnboardingServer({ initialStores: [] });
    render(<AuthenticatedShell instance={testInstance} />);

    // Blocking: the workspace is not shown — the wizard fills the surface.
    await screen.findByRole("button", { name: /get started/i });
    expect(screen.queryByText(/Paste any product's URL/i)).not.toBeInTheDocument();
  });

  it("shows the workspace when a store is already connected", async () => {
    installOnboardingServer({
      initialStores: [
        { store_id: "store-1", name: "Fixture Auto Parts", platform: "shopify", role: "admin" },
      ],
    });
    render(<AuthenticatedShell instance={testInstance} />);

    await waitFor(() =>
      expect(screen.getByText(/Fixture Auto Parts is connected/i)).toBeInTheDocument(),
    );
    // The wizard is not mounted when a connection already exists.
    expect(screen.queryByRole("button", { name: /get started/i })).not.toBeInTheDocument();
  });
});
