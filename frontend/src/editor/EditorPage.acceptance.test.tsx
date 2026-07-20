import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { EditorPage } from "./EditorPage";
import {
  DEFINED_CLASSES,
  installEditorServer,
  MERCHANT_CSS,
  PDP_URL,
} from "../test/editorServer";

// THE M2 ACCEPTANCE TEST (issue #35) — the milestone lens, run in CI (the frontend vitest job),
// driving the REAL editor page against a mock backend that speaks the #32/#33 contract exactly:
//
//   omnibox URL load → NL turn (stub gateway) → WIP rendered with the store's OWN stylesheet
//   applied and the class-emission bound held → undo → save as draft → carousel AND side-by-side
//   both render → mobile-width preview renders → text diff appears on request.
//
// It is sandboxed by construction: the mock exposes no store-write route, so nothing this flow
// touches can reach a live store.

// The edited frame's shadow root — where the WIP renders in the merchant's CSS, isolated.
function editedShadow(): ShadowRoot {
  const host = screen.getByTestId("preview-frame-edited") as HTMLElement;
  if (!host.shadowRoot) throw new Error("preview frame has no shadow root");
  return host.shadowRoot;
}

describe("M2 acceptance — the sandbox editor flow (issue #35)", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("runs load → turn → render-in-store-CSS → undo → draft → previews → diff", async () => {
    installEditorServer();
    const user = userEvent.setup();
    render(<EditorPage storeId="store-1" storeName="Fixture Auto Parts" />);

    // --- omnibox URL load: a pasted URL is no-click straight-to-load -----------------------
    const omnibox = await screen.findByLabelText(/Load a product page/i);
    await user.click(omnibox);
    await user.paste(PDP_URL);

    // The preview mounts, rendered exactly-as-live in the merchant's OWN stylesheet.
    await waitFor(() => expect(screen.getByTestId("preview-frame-edited")).toBeInTheDocument());
    await waitFor(() => {
      const shadow = editedShadow();
      expect(shadow.querySelector("style")?.textContent).toContain(".prose");
      expect(shadow.querySelector("style")?.textContent).toBe(MERCHANT_CSS);
      expect(shadow.textContent).toContain("Nordic wool throw");
    });

    // --- NL turn over the stub gateway ------------------------------------------------------
    const prompt = screen.getByLabelText(/Ask Petey to change this page/i);
    await user.type(prompt, "make the opening punchier");
    await user.click(screen.getByRole("button", { name: /^send$/i }));

    // The WIP is rewritten and rendered — still inside the merchant's CSS.
    await waitFor(() => expect(editedShadow().textContent).toContain("Built to last"));

    // The class-emission bound HELD: every class in the rendered WIP is one the merchant's
    // stylesheet already defines — no invented CSS rule leaked through the turn.
    const shadow = editedShadow();
    for (const el of Array.from(shadow.querySelectorAll("[class]"))) {
      for (const cls of Array.from(el.classList)) {
        expect(DEFINED_CLASSES).toContain(cls);
      }
    }
    // And the load-bearing entities survived verbatim (fence-and-mask), never annotated.
    expect(shadow.innerHTML).toContain('<script src="https://cdn.example.com/reviews.js">');
    expect(shadow.innerHTML).toContain('[size_chart id="7"]');
    expect(shadow.innerHTML).not.toContain("@@PDPD"); // no mask sentinel leak

    // --- undo: back to the pristine page ----------------------------------------------------
    await user.click(screen.getByRole("button", { name: /^undo$/i }));
    await waitFor(() => expect(editedShadow().textContent).not.toContain("Built to last"));
    expect(editedShadow().textContent).toContain("Nordic wool throw — warm and honest");

    // The user asks again (undo demonstrated) so there is a real edit to save and to diff.
    await user.type(prompt, "punch it up again");
    await user.click(screen.getByRole("button", { name: /^send$/i }));
    await waitFor(() => expect(editedShadow().textContent).toContain("Built to last"));

    // --- save as draft ----------------------------------------------------------------------
    await user.click(screen.getByRole("button", { name: /save this version/i }));
    await waitFor(() =>
      expect(screen.getByText(/Saved versions: 1 of 10/i)).toBeInTheDocument(),
    );

    // --- carousel is the DEFAULT; side-by-side renders both frames ---------------------------
    // Carousel: exactly one frame (the two-state carousel shows one side at a time).
    expect(screen.getByTestId("preview-frame-edited")).toBeInTheDocument();
    expect(screen.queryByTestId("preview-frame-live")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /carousel/i })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    await user.click(screen.getByRole("button", { name: /side by side/i }));
    await waitFor(() => {
      expect(screen.getByTestId("preview-frame-edited")).toBeInTheDocument();
      expect(screen.getByTestId("preview-frame-live")).toBeInTheDocument();
    });

    // --- mobile-width preview renders (the frame constrains to phone width) ------------------
    await user.click(screen.getByRole("button", { name: /^phone$/i }));
    await waitFor(() => {
      expect((screen.getByTestId("preview-frame-edited") as HTMLElement).style.width).toBe("390px");
    });

    // --- text diff on request appears IN THE CONVERSATION (never on the preview) -------------
    await user.click(screen.getByRole("button", { name: /show changes/i }));
    const diffCard = await screen.findByTestId("diff-card");
    // GitHub-style: the added copy is marked; the preview itself carries no annotation.
    expect(within(diffCard).getByText(/Built to last/)).toHaveAttribute("data-op", "add");
    expect(editedShadow().innerHTML).not.toContain("data-op"); // preview stays exactly-as-live
  });
});
