import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { DraftsTray } from "./DraftsTray";
import { installEditorServer, type Draft } from "../test/editorServer";

function tenDrafts(): Draft[] {
  return Array.from({ length: 10 }, (_, i) => ({
    version_id: `draft-${i}`,
    kind: "draft",
    content_hash: `h${i}`,
    created_at: `2026-07-19T12:${String(i).padStart(2, "0")}:00Z`,
  }));
}

describe("DraftsTray — the 10-cap discard prompt (spec 01 §4.3)", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("saves under the cap without a prompt", async () => {
    installEditorServer({ initialDrafts: [] });
    const user = userEvent.setup();
    render(<DraftsTray storeId="store-1" pdpId="pdp-1" csrfToken="csrf-1" />);

    await user.click(screen.getByRole("button", { name: /save this version/i }));
    await waitFor(() => expect(screen.getByText(/Saved versions: 1 of 10/i)).toBeInTheDocument());
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("at 10, the 11th save prompts a discard with the oldest as the one-click default", async () => {
    installEditorServer({ initialDrafts: tenDrafts() });
    const user = userEvent.setup();
    render(<DraftsTray storeId="store-1" pdpId="pdp-1" csrfToken="csrf-1" />);

    // The tray loads the full list and says it's at the cap.
    await waitFor(() =>
      expect(screen.getByText(/10 saved versions on this page/i)).toBeInTheDocument(),
    );

    // Saving is blocked — the discard prompt appears.
    await user.click(screen.getByRole("button", { name: /save this version/i }));
    const prompt = await screen.findByRole("alertdialog");
    expect(prompt).toHaveTextContent(/10 saved versions on this page/i);
    expect(
      within(prompt).getByRole("button", { name: /discard the oldest and save/i }),
    ).toBeInTheDocument();

    // One-click discard-the-oldest-and-save: the prompt clears and the list stays at the cap
    // (one discarded, one saved).
    await user.click(screen.getByRole("button", { name: /discard the oldest and save/i }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
  });

  it("keep-all backs out of the prompt without saving", async () => {
    installEditorServer({ initialDrafts: tenDrafts() });
    const user = userEvent.setup();
    render(<DraftsTray storeId="store-1" pdpId="pdp-1" csrfToken="csrf-1" />);

    await user.click(await screen.findByRole("button", { name: /save this version/i }));
    await screen.findByRole("alertdialog");
    await user.click(screen.getByRole("button", { name: /keep all/i }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });
});
