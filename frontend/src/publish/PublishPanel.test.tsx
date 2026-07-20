import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { PublishPanel } from "./PublishPanel";
import {
  HARD_FAIL_REPORT,
  PDP_ID,
  SOFT_FAIL_REPORT,
  STORE_ID,
  installPublishServer,
  publishResult,
} from "../test/publishServer";

const STORE_EMAIL = "owner@fixture-parts.example.com";

function renderPanel(props: Partial<Parameters<typeof PublishPanel>[0]> = {}) {
  return render(
    <PublishPanel
      storeId={STORE_ID}
      pdpId={PDP_ID}
      csrfToken="csrf-1"
      storeEmail={STORE_EMAIL}
      {...props}
    />,
  );
}

describe("PublishPanel — the paid publish surface (spec 01 §8a, design 04 §B4/§B5)", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.unstubAllGlobals());

  it("blocks on an unmapped write target and routes to the mapping screen", async () => {
    installPublishServer({ descriptionMapped: false });
    const opened: string[] = [];
    const user = userEvent.setup();
    renderPanel({ onOpenMapping: (p) => opened.push(p) });

    expect(await screen.findByText(/never guesses/i)).toBeInTheDocument();
    // The publish control isn't offered at all while the precondition is unmet...
    expect(screen.queryByRole("button", { name: /publish to my store/i })).not.toBeInTheDocument();
    // ...and the block carries the way out of it.
    await user.click(screen.getByRole("button", { name: /set up field mapping/i }));
    expect(opened).toEqual([`/stores/${STORE_ID}/field-mappings`]);
  });

  it("asks for write authorization at the first publish, then publishes", async () => {
    const server = installPublishServer({ writeConsent: false });
    const user = userEvent.setup();
    renderPanel();

    await user.click(await screen.findByRole("button", { name: /publish to my store/i }));

    // Its own moment, framed as the deliberate act it is — not folded into the publish click.
    const prompt = await screen.findByRole("alertdialog");
    expect(prompt).toHaveTextContent(/one-time authorization/i);
    expect(prompt).toHaveTextContent(/never touches your theme/i);

    await user.click(screen.getByRole("button", { name: /authorize publishing/i }));
    expect(await screen.findByText(/^Published$/)).toBeInTheDocument();

    const paths = server.calls.map((c) => c.path);
    expect(paths.filter((p) => p.endsWith("/publish/consent"))).toHaveLength(1);
  });

  it("a clean publish reports success and files the diff, shown on request", async () => {
    installPublishServer();
    const user = userEvent.setup();
    renderPanel();

    await user.click(await screen.findByRole("button", { name: /publish to my store/i }));
    expect(await screen.findByText(/carries everything it did before/i)).toBeInTheDocument();

    // "diff" is a word the user opts into (design 01 §4) — the record is behind their click.
    expect(screen.queryByTestId("filed-diff")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /show me what changed/i }));
    expect(screen.getByTestId("filed-diff")).toHaveTextContent("blob:diff-1");
  });

  it("a hard fail BLOCKS, and only a typed per-product override gets through", async () => {
    const server = installPublishServer({
      publishOutcomes: [
        publishResult({
          status: "judge_blocked",
          message: "Publish blocked — pdpd could not prove everything survived the rewrite.",
          version_id: null,
          diff_ref: null,
          judge_outcome: "hard_fail",
          report: HARD_FAIL_REPORT,
        }),
        publishResult({ judge_outcome: "hard_fail" }),
      ],
    });
    const user = userEvent.setup();
    renderPanel();

    await user.click(await screen.findByRole("button", { name: /publish to my store/i }));

    // The Preservation Report leads with the business consequence, grouped by cause.
    expect(await screen.findByText(/Judge\.me reviews widget/i)).toBeInTheDocument();
    expect(screen.getByText(/2 places on this page/i)).toBeInTheDocument();
    expect(screen.getByText(/won't publish a page it can't prove/i)).toBeInTheDocument();

    // The override is deliberately hostile: it must be opened, reasoned, and typed out in full.
    await user.click(screen.getByRole("button", { name: /publish this one anyway/i }));
    const confirmBtn = screen.getAllByRole("button", { name: /publish this one anyway/i }).at(-1)!;
    expect(confirmBtn).toBeDisabled();

    await user.type(screen.getByLabelText(/why publish it anyway/i), "widget moved to the theme");
    expect(confirmBtn).toBeDisabled(); // a reason alone isn't enough

    await user.type(screen.getByLabelText(/type publish anyway/i), "publish anyway");
    expect(confirmBtn).toBeDisabled(); // the phrase is case-sensitive on purpose

    await user.clear(screen.getByLabelText(/type publish anyway/i));
    await user.type(screen.getByLabelText(/type publish anyway/i), "PUBLISH ANYWAY");
    await waitFor(() => expect(confirmBtn).toBeEnabled());

    await user.click(confirmBtn);
    expect(await screen.findByText(/^Published$/)).toBeInTheDocument();

    const overrideCall = server.calls.filter((c) => c.path.includes("/publish/pdps/")).at(-1)!;
    expect(overrideCall.body).toEqual({
      override: { reason: "widget moved to the theme", typed_confirmation: "PUBLISH ANYWAY" },
    });
  });

  it("a soft fail warns, publishes, and clears in one click", async () => {
    installPublishServer({
      publishOutcomes: [publishResult({ judge_outcome: "soft_fail", report: SOFT_FAIL_REPORT })],
    });
    const user = userEvent.setup();
    renderPanel();

    await user.click(await screen.findByRole("button", { name: /publish to my store/i }));

    // A soft finding is a warning, not a veto: the page went live AND the warning is shown.
    expect(await screen.findByText(/heading structure changed/i)).toBeInTheDocument();
    expect(screen.getByText(/^Published$/)).toBeInTheDocument();
    // It is never dressed up as a gate the user is passing — no typing, no second publish.
    expect(screen.queryByText(/won't publish a page it can't prove/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /i've read this/i }));
    expect(screen.queryByText(/heading structure changed/i)).not.toBeInTheDocument();
    expect(screen.getByText(/^Published$/)).toBeInTheDocument();
  });

  it("your-page-changed re-presents the page instead of erroring", async () => {
    installPublishServer({
      publishOutcomes: [
        publishResult({
          status: "your_page_changed",
          message: "Your live page changed since pdpd last read it.",
          version_id: null,
          diff_ref: null,
          judge_outcome: null,
          report: null,
          conflict_reason:
            "Your live page changed since pdpd last read it. Review the current page before " +
            "publishing so pdpd doesn't overwrite an edit you didn't make here.",
        }),
      ],
    });
    const reloaded: number[] = [];
    const user = userEvent.setup();
    renderPanel({ onReloadLive: () => reloaded.push(1) });

    await user.click(await screen.findByRole("button", { name: /publish to my store/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/changed since pdpd last read it/i);
    expect(alert).toHaveTextContent(/overwrite an edit you didn't make/i);
    await user.click(screen.getByRole("button", { name: /show me what's live now/i }));
    expect(reloaded).toEqual([1]);
  });

  it("an auto-revert leads with the state of the store, not the failure", async () => {
    installPublishServer({
      publishOutcomes: [
        publishResult({
          status: "auto_reverted",
          message:
            "Your live site is untouched — the platform didn't preserve the change, so pdpd " +
            "reverted it.",
          version_id: null,
          diff_ref: null,
          judge_outcome: null,
          report: null,
          reverted: true,
        }),
      ],
    });
    const user = userEvent.setup();
    renderPanel();

    await user.click(await screen.findByRole("button", { name: /publish to my store/i }));
    const alert = await screen.findByRole("alert");
    // Safety-first ordering (design 01 §6): the store's state comes before the explanation.
    expect(alert.textContent!.indexOf("Your live site is untouched")).toBe(0);
  });
});
