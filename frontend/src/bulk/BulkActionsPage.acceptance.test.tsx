import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { BulkActionsPage } from "./BulkActionsPage";
import { installBulkServer, STORE_ID, EXEMPLAR_VERSION_ID } from "../test/bulkServer";

// THE M6 acceptance flow at the screen a merchant actually touches (issue #78).
//
// `backend/tests/acceptance/test_m6_bulk.py` proves the same milestone against a real Postgres,
// the real staged-rollout worker and the real meter. This one proves the half that lives in the
// browser: that the evidence gate is *shown* as a hard gate, that ranges can only be reordered,
// that the three doors appear with the numbers the meter will bill, and that a run's progress is
// reported as counted rows rather than as reassurance.
//
// The mock backend enforces the server's rules (see `src/test/bulkServer.ts`), so a component that
// tries to talk its way past one fails here rather than in front of a merchant.

afterEach(() => {
  vi.unstubAllGlobals();
});

// Rendered exactly as `AuthenticatedShell` renders it — store id and nothing else.
//
// This used to pass the evidence candidates in as a prop, and that is precisely how the shipped
// tab came to be a dead end: nothing but this file ever supplied them, so in the real SPA the
// gate's control had one blank option and a submit that could never enable. The page now reads
// the list from the server itself, and every walk below goes through that read.
function renderPage() {
  return render(<BulkActionsPage storeId={STORE_ID} />);
}

async function reachEvidence(user: ReturnType<typeof userEvent.setup>) {
  await screen.findByText(/matched when pdpd last counted/i);
  await user.click(screen.getByRole("button", { name: /check one page yourself/i }));
  return screen.findByRole("heading", { name: /check one page yourself first/i });
}

describe("M6 acceptance — the merchant's walk through a bulk edit", () => {
  it("asks the server which pages it would accept, and offers those", async () => {
    // **Counterfactual:** take the `/evidence-candidates` read back out and have the page fall
    // back to an empty list — the shipped shape — and this fails on the option: the merchant
    // reaches step 2 of five and cannot leave it, because the only choice is the blank one.
    const user = userEvent.setup();
    const handle = installBulkServer();
    renderPage();
    await reachEvidence(user);

    expect(handle.calls.some((c) => c.path.endsWith("/evidence-candidates"))).toBe(true);
    const picker = screen.getByLabelText(/which page did you check/i) as HTMLSelectElement;
    const offered = within(picker).getAllByRole("option") as HTMLOptionElement[];
    expect(offered.map((o) => o.value)).toEqual(["", EXEMPLAR_VERSION_ID]);
    expect(offered[1].textContent).toBe("Brembo Rotor 01");

    // The screen offers only what the surface can actually do: there is no address field, so the
    // help text must not send the merchant looking for one.
    expect(screen.queryByText(/paste its address/i)).toBeNull();
  });

  it("says pdpd has published nothing to point at rather than showing a control that can't be used", async () => {
    // The other half of the same defect: with no candidates the form was still rendered, so the
    // merchant faced a dropdown holding one blank option and a permanently disabled submit. The
    // empty state is a measured fact about the store, and it names the way out.
    const user = userEvent.setup();
    installBulkServer({ evidenceCandidates: [] });
    renderPage();
    await reachEvidence(user);

    expect(screen.getByText(/hasn't published anything that's still live/i)).toBeVisible();
    expect(screen.getByText(/publish it, look at it on your live store/i)).toBeVisible();
    expect(screen.queryByLabelText(/which page did you check/i)).toBeNull();
    expect(screen.queryByRole("button", { name: /this is my checked page/i })).toBeNull();
  });

  it("dates the matched-pages count instead of claiming it describes the catalog now", async () => {
    // **Counterfactual:** render `snapshot_size` as "480 pages match right now" — the shipped
    // sentence — and this fails. That count was taken when the setup was saved and the read
    // re-resolves nothing, so a page added since makes the present tense false.
    const user = userEvent.setup();
    installBulkServer();
    renderPage();

    const said = await screen.findByText(/matched when pdpd last counted/i);
    expect(said.textContent).toContain("480 pages");
    expect(said.textContent).not.toMatch(/right now/i);
    expect(said.textContent).toContain(new Date("2026-07-20T10:00:00Z").toLocaleString());
    await reachEvidence(user);
  });

  it("will not let a run start until one page has been checked by hand, and says every reason", async () => {
    // **Counterfactual:** have `BlockedReasons` render `run.blocked_reason` alone (the pre-#82
    // shape) and the second assertion fails — the merchant is told about the missing check, sorts
    // it, presses on, and is refused again by a gate that was already true.
    const user = userEvent.setup();
    const handle = installBulkServer();
    renderPage();
    await reachEvidence(user);

    const blocked = await screen.findByText(/things to sort out first/i);
    const panel = blocked.closest("div") as HTMLElement;
    expect(within(panel).getByText(/verified by hand/i)).toBeInTheDocument();
    expect(within(panel).getByText(/no ranges yet/i)).toBeInTheDocument();

    // The submit is inert until the merchant both names a page and says they looked at it.
    const submit = screen.getByRole("button", { name: /this is my checked page/i });
    expect(submit).toBeDisabled();
    await user.selectOptions(screen.getByLabelText(/which page did you check/i), [
      EXEMPLAR_VERSION_ID,
    ]);
    expect(submit).toBeDisabled();
    await user.click(screen.getByRole("checkbox"));
    expect(submit).toBeEnabled();

    // And nothing has been asked of the server that could move a page.
    expect(handle.calls.some((c) => c.path.endsWith("/start"))).toBe(false);
  });

  it("takes the merchant's approval, derives ranges, and lets them reorder but not redefine", async () => {
    const user = userEvent.setup();
    const handle = installBulkServer();
    renderPage();
    await reachEvidence(user);

    await user.selectOptions(screen.getByLabelText(/which page did you check/i), [
      EXEMPLAR_VERSION_ID,
    ]);
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: /this is my checked page/i }));

    await screen.findByRole("heading", { name: /the order pdpd will work in/i });
    // The approval the server received was explicit — the client cannot supply it silently.
    const evidenceCall = handle.calls.find((c) => c.path.endsWith("/evidence"));
    expect((evidenceCall?.body as { approved: boolean }).approved).toBe(true);

    // Ordering is the whole vocabulary. There is no control that changes what a range holds.
    for (const forbidden of [/split/i, /merge/i, /add page/i, /remove page/i, /edit range/i]) {
      expect(screen.queryByRole("button", { name: forbidden })).toBeNull();
    }

    const listed = () => screen.getAllByRole("listitem").map((li) => li.textContent ?? "");
    expect(listed()[0]).toContain("Brake Rotors");
    await user.click(screen.getByRole("button", { name: /move later: product type: brake rotors/i }));
    await waitFor(() => expect(handle.order()[0]).toBe("bucket-b"));
    await waitFor(() => expect(listed()[0]).toContain("Air Filters"));
  });

  it("shows the forecast and exactly three doors when a breach is predicted", async () => {
    // **Counterfactual:** render the doors unconditionally instead of behind `breach_predicted`
    // and the last assertion fails — pdpd would be offering a merchant three ways out of a
    // problem it just measured as absent.
    const user = userEvent.setup();
    installBulkServer();
    renderPage();
    await reachEvidence(user);
    await user.selectOptions(screen.getByLabelText(/which page did you check/i), [
      EXEMPLAR_VERSION_ID,
    ]);
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: /this is my checked page/i }));
    await screen.findByRole("heading", { name: /the order pdpd will work in/i });
    await user.click(screen.getByRole("button", { name: /^cost$/i }));

    await screen.findByRole("heading", { name: /what this will cost/i });
    // The meter's own number, and the "at most" that keeps it honest.
    expect(screen.getByText(/At most \$4\.79 — 479 pages/)).toBeInTheDocument();
    expect(screen.getByText(/pdpd doesn't know yet which pages it will leave alone/i)).toBeVisible();

    expect(screen.getByText(/would go past your spending limit/i)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /three ways forward/i })).toBeInTheDocument();
    const doors = screen.getAllByRole("listitem").filter((li) => li.className.includes("door"));
    expect(doors).toHaveLength(3);
    expect(screen.getByText(/Pre-buy \$2\.79 of credit for \$2\.09/)).toBeInTheDocument();
    expect(screen.getByText(/Run 200 of 479 pages now/)).toBeInTheDocument();
    expect(screen.getByText(/nothing published and nothing billed/)).toBeInTheDocument();
  });

  it("does not offer the doors when the run fits inside the limit", async () => {
    const user = userEvent.setup();
    installBulkServer({
      forecastOverrides: { breach_predicted: false, doors: [], binding_cap: null },
    });
    renderPage();
    await reachEvidence(user);
    await user.selectOptions(screen.getByLabelText(/which page did you check/i), [
      EXEMPLAR_VERSION_ID,
    ]);
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: /this is my checked page/i }));
    await screen.findByRole("heading", { name: /the order pdpd will work in/i });
    await user.click(screen.getByRole("button", { name: /^cost$/i }));

    await screen.findByText(/fits inside your spending limit/i);
    expect(screen.queryByRole("heading", { name: /three ways forward/i })).toBeNull();
    expect(screen.getByRole("button", { name: /^start$/i })).toBeEnabled();
  });
});

describe("the ranges screen explains itself without contradicting itself (issue #82, NB-4)", () => {
  it("labels what pdpd weighed and what it stopped before as different questions", async () => {
    // **Counterfactual:** render `dimensions_with_data` under one heading beside the
    // announcement — the pre-fix shape — and a merchant reads "pdpd looked at … vendor, template"
    // directly above "pdpd stopped before vendor and template". This asserts they are separated.
    const user = userEvent.setup();
    installBulkServer({ evidenceComplete: true });
    renderPage();
    await reachEvidence(user);
    await user.click(screen.getByRole("button", { name: /^set the order$/i }));
    await screen.findByRole("heading", { name: /the order pdpd will work in/i });

    const considered = screen.getByText("pdpd looked at").nextElementSibling as HTMLElement;
    const stopped = screen.getByText("pdpd stopped before").nextElementSibling as HTMLElement;
    expect(considered.textContent).toContain("tags");
    expect(considered.textContent).toContain("product type");
    expect(considered.textContent).not.toContain("brand");
    expect(stopped.textContent).toContain("brand");
    expect(stopped.textContent).toContain("page template");
    // And the absent dimensions are stated as absent, never as a finding.
    expect(screen.getByText("pdpd has no information about")).toBeInTheDocument();
    expect(screen.getByText(/no opinion about them either way/i)).toBeInTheDocument();
  });

  it("announces size batches as batches rather than as a grouping pdpd found", async () => {
    const user = userEvent.setup();
    installBulkServer({
      evidenceComplete: true,
      planOverrides: {
        derivation: "size_fallback",
        size_fallback: true,
        dimensions_considered: ["tag"],
        dimensions_not_considered: [],
      },
    });
    renderPage();
    await reachEvidence(user);
    await user.click(screen.getByRole("button", { name: /^set the order$/i }));
    await screen.findByRole("heading", { name: /the order pdpd will work in/i });
    expect(screen.getByText(/these ranges are just batches/i)).toBeInTheDocument();
    expect(screen.getByText(/not related to each other beyond their size/i)).toBeInTheDocument();
  });
});
