import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { OnboardingWizard } from "./OnboardingWizard";
import { installOnboardingServer, STORE_EMAIL } from "../test/onboardingServer";

describe("OnboardingWizard", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("runs the full connect → proof → mapping → done flow", async () => {
    const server = installOnboardingServer();
    const onComplete = vi.fn();
    const user = userEvent.setup();
    render(<OnboardingWizard onComplete={onComplete} />);

    // Welcome (why connect) → platform.
    await screen.findByRole("button", { name: /get started/i });
    expect(screen.getByText(/only work on stores you can prove are yours/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /get started/i }));

    // Platform: Shopify is preselected; continue.
    expect(screen.getByRole("radio", { name: /shopify/i })).toHaveAttribute("aria-checked", "true");
    await user.click(screen.getByRole("button", { name: /continue/i }));

    // Authorize (read): enter the store-account email and authorize.
    await screen.findByRole("button", { name: /authorize read access/i });
    await user.type(screen.getByLabelText(/store account email/i), STORE_EMAIL);
    await user.click(screen.getByRole("button", { name: /authorize read access/i }));

    // Connection proof — the best-seller PDP is named; ingestion progress is shown.
    await screen.findByText(/here's a best seller/i);
    expect(screen.getByText(/Fixture Brake Pad/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText(/Indexed 34 products/i)).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: /continue/i }));

    // Mapping: map the required Title, then finish.
    await screen.findByRole("button", { name: /finish setup/i });
    expect(screen.getByRole("button", { name: /finish setup/i })).toBeDisabled();
    await user.type(screen.getByLabelText(/title store field/i), "title");
    await user.click(screen.getAllByRole("button", { name: /^map$/i })[0]!);

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /finish setup/i })).toBeEnabled(),
    );
    await user.click(screen.getByRole("button", { name: /finish setup/i }));

    // Done → land in the editor.
    await screen.findByText(/you're all set/i);
    await user.click(screen.getByRole("button", { name: /go to the editor/i }));
    expect(onComplete).toHaveBeenCalled();
    expect(server.state.wizardStatus).toBe("connected");
  });

  it("keeps the wizard open with the reason shown when the identity check fails", async () => {
    installOnboardingServer();
    const user = userEvent.setup();
    render(<OnboardingWizard onComplete={vi.fn()} />);

    await user.click(await screen.findByRole("button", { name: /get started/i }));
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await screen.findByRole("button", { name: /authorize read access/i });

    // An unaffiliated email is refused, and the wizard stays on the authorize step.
    await user.type(screen.getByLabelText(/store account email/i), "stranger@example.com");
    await user.click(screen.getByRole("button", { name: /authorize read access/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/isn't associated with this store/i);
    expect(screen.getByRole("button", { name: /authorize read access/i })).toBeInTheDocument();
  });

  it("resumes a denied OAuth: it lands on authorize with the reason shown", async () => {
    installOnboardingServer({
      initialWizardStatus: "oauth_denied",
      initialWizardReason: "The store owner did not authorize the connection.",
    });
    render(<OnboardingWizard onComplete={vi.fn()} />);

    // No welcome — the resumed state drops straight onto the authorize step with the reason.
    await screen.findByRole("button", { name: /authorize read access/i });
    expect(screen.getByRole("alert")).toHaveTextContent(/did not authorize/i);
  });
});
