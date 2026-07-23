import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { BulkActionsPage } from "./BulkActionsPage";
import * as copy from "./copy";
import { forbiddenWordsIn } from "./copy";
import {
  installBulkServer,
  plan as planFixture,
  SERVER_REASONS,
  SERVER_REVIEW_DETAILS,
  STORE_ID,
  EXEMPLAR_VERSION_ID,
} from "../test/bulkServer";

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

describe("a store's very first visit to the Bulk edits tab", () => {
  it("gives the default setup somewhere to live instead of two greyed buttons", async () => {
    // **Counterfactual:** take the "PUT the default when the read is null" line out of
    // `BulkActionsPage` and this fails on the first assertion. `GET /bulk/autosave` answers `null`
    // until an autosave exists, both step-1 buttons are disabled on `!autosave`, and the only
    // writer fires on a *change* of the selection — so a merchant who accepts "Every product
    // page", the default and the obvious choice, sat on step 1 of 5 for ever. The suite was green
    // because the mock answered a populated autosave unconditionally; `withoutAutosave` is the
    // state every store actually starts in.
    const handle = installBulkServer({ withoutAutosave: true });
    renderPage();

    const onward = await screen.findByRole("button", { name: /check one page yourself/i });
    await waitFor(() => expect(onward).toBeEnabled());
    expect(screen.getByRole("button", { name: /save this setup under a name/i })).toBeEnabled();
    // And the count is on screen, because there is now a setup for pdpd to have counted.
    expect(screen.getByText(/matched when pdpd last counted/i)).toBeVisible();

    // The setup pdpd wrote is the one on screen: every product page, nothing invented.
    const written = handle.calls.find((c) => c.method === "PUT" && c.path.endsWith("/autosave"));
    expect((written?.body as { rule: { kind: string } }).rule.kind).toBe("catalog");
  });

  it("does not send a half-built rule the server would refuse", async () => {
    // The escape a stuck merchant would try, before the fix: picking another kind PUT
    // `{kind, value: null}`, which the real server answers 422 — an error banner, and still stuck.
    // A kind that needs a value is now held until there is one.
    const user = userEvent.setup();
    const handle = installBulkServer({ withoutAutosave: true });
    renderPage();
    await screen.findByText(/matched when pdpd last counted/i);

    await user.selectOptions(screen.getByRole("combobox", { name: /which pages/i }), [
      "collection",
    ]);
    const puts = () =>
      handle.calls.filter((c) => c.method === "PUT" && c.path.endsWith("/autosave"));
    expect(puts().map((c) => (c.body as { rule: { value: string | null } }).rule.value)).toEqual([
      null, // the catalog rule, which needs no value
    ]);
    expect(screen.queryByRole("alert")).toBeNull();

    // With a value typed, the same blur saves it — the rule is complete, so the server takes it.
    await user.type(screen.getByLabelText(/collection name/i), "Brakes");
    await user.tab();
    await waitFor(() => expect(puts()).toHaveLength(2));
    expect((puts()[1].body as { rule: { value: string } }).rule.value).toBe("Brakes");
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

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
    expect(within(panel).getByText(/you haven't checked a page yet/i)).toBeInTheDocument();
    expect(within(panel).getByText(/hasn't worked out the ranges yet/i)).toBeInTheDocument();

    // And it is the merchant's screen, not pdpd's log. The mock answers with the server's *real*
    // sentences (`SERVER_REASONS`), so this fails the moment anything renders `blocked_reasons`.
    // The sweep is over the **whole rendered page**, not over the panel or over `copy`'s exports:
    // every defect this unit was sent back for was a server string reaching the DOM by a route
    // `copy.test.ts` cannot see.
    expect(forbiddenWordsIn(document.body.textContent ?? "")).toEqual([]);
    for (const reason of Object.values(SERVER_REASONS)) {
      expect(panel.textContent).not.toContain(reason);
      expect(document.body.textContent).not.toContain(reason);
    }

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

    // The doors screen renders three server-authored headlines VERBATIM (`door.headline`) — the
    // last merchant surface #86 found with no vocabulary sweep on either side. The sweep is the
    // one over `BucketOrder`'s announcement, run here over the rendered DOM of the whole screen.
    // **Counterfactual:** put "bucket" or "fan out" back into a door headline in `bulkServer.ts`
    // (the mock emits the *real* server strings) and this fails — closing #78's B-1 class.
    expect(forbiddenWordsIn(document.body.textContent ?? "")).toEqual([]);
    // And the register #86 flagged: the doors say "your spending limit" and "a saved setup", the
    // same words the rest of the screen uses — not "your cap" / "a saved bulk action".
    expect(screen.getByText(/against your spending limit/)).toBeInTheDocument();
    expect(screen.getByText(/come back\s+as a saved setup/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/your cap\b/);
    expect(document.body.textContent).not.toMatch(/saved bulk action/);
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

describe("a refusal the merchant meets on a button, not on a screen they already left", () => {
  /** Approve the check, derive the ranges, and land on a cost screen with a live Start button. */
  async function reachStart(user: ReturnType<typeof userEvent.setup>) {
    const handle = installBulkServer({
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
    return handle;
  }

  it("says a 409 in the merchant's own words, from the code and never from the server's sentence", async () => {
    // THE REFUSAL PATH, END TO END: a real 409 → `refusalMessage` → `ApiError.message` → the
    // banner a merchant reads. Until this test, nothing walked it — `api/bulk.ts`'s whole
    // client-side half was unpinned, and the PR's claim that "no path renders a server sentence to
    // a person" rested on reading the code.
    //
    // The case is the one the gate is re-checked at Start *for*: the merchant approved a page,
    // went to the cost screen, and the page changed on their live store in between. The server
    // answers 409 with its own sentence in `detail` and the refusal's name in `X-PDPD-Refusal`.
    //
    // **Counterfactual A:** `return fallback;` in `refusalMessage` — the mutation that survived
    // the whole suite — and the first two assertions fail: the merchant is told "Couldn't start
    // this bulk action" and nothing about the page they need to look at again.
    // **Counterfactual B:** return the response's own `detail` and the last two fail, with
    // "fanning out" on screen.
    const user = userEvent.setup();
    const handle = await reachStart(user);
    handle.evidenceGoesStale();

    await user.click(screen.getByRole("button", { name: /^start$/i }));

    const banner = await screen.findByRole("alert");
    expect(banner).toHaveTextContent(copy.BLOCKED_REASONS.evidence_changed);
    expect(banner.textContent).not.toBe("Couldn't start this bulk action.");
    expect(forbiddenWordsIn(banner.textContent ?? "")).toEqual([]);
    expect(banner.textContent).not.toContain(SERVER_REASONS.evidence_changed);

    // And it really was the server that refused: nothing published, and the 409 was answered.
    const start = handle.calls.filter((c) => c.path.endsWith("/start"));
    expect(start).toHaveLength(1);
  });

  it("falls back to its own sentence, never to pdpd's, when the refusal carries no code", async () => {
    // The other branch of the same function. `_refusal` omits the header when the exception has no
    // `code` (a `SavedActionError`, for one), so the fallback is a real path — and it is this
    // call's own merchant-native sentence, not the response body.
    //
    // **Counterfactual:** read `detail` from the body as the fallback — the shipped `detailOf()` —
    // and the last two assertions fail.
    const user = userEvent.setup();
    const handle = await reachStart(user);
    const inner = handle.fetchMock.getMockImplementation()!;
    handle.fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = typeof input === "string" ? input : input.toString();
      if ((init?.method ?? "GET").toUpperCase() === "POST" && path.endsWith("/start")) {
        return new Response(
          JSON.stringify({ detail: "this run is 'running': its scope is the record of a run in flight" }),
          { status: 409, headers: { "Content-Type": "application/json" } },
        );
      }
      return inner(input, init);
    });

    await user.click(screen.getByRole("button", { name: /^start$/i }));

    const banner = await screen.findByRole("alert");
    expect(banner).toHaveTextContent("Couldn't start this bulk action.");
    expect(banner.textContent).not.toContain("run in flight");
    expect(forbiddenWordsIn(banner.textContent ?? "")).toEqual([]);
  });

  it("reaches the rollout screen with the server's real review reasons, and says none of them", async () => {
    // The last merchant-facing surface of the walk, swept in the DOM the merchant actually gets:
    // the run started, the report, the spot-check and the review list all painted from the mock's
    // **real** server payloads (`SERVER_REVIEW_DETAILS` is `bulk_page_outcome.detail`, copied from
    // `bulk_pipeline`).
    //
    // **Counterfactual:** render `page.detail` in `ReviewBucketBlock` again and this fails on
    // both assertions — "judge" and "bucket" on the screen, and the server's sentence in it.
    const user = userEvent.setup();
    await reachStart(user);
    await user.click(screen.getByRole("button", { name: /^start$/i }));

    await screen.findByRole("heading", { name: /pages pdpd left for you/i });
    expect(forbiddenWordsIn(document.body.textContent ?? "")).toEqual([]);
    for (const detail of Object.values(SERVER_REVIEW_DETAILS)) {
      expect(document.body.textContent).not.toContain(detail);
    }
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

  it("renders the server's announcement, and the server's announcement is merchant words", async () => {
    // `copy.planAnnouncement` is a pass-through, so this paragraph escaped `copy.test.ts`'s
    // vocabulary check entirely — and the server used to write *"pdpd split this selection by
    // product type (3 buckets): it takes the dimensions it buckets on…"*. Step 3 of the happy
    // path, the screen headed "The order pdpd will work in", called ranges buckets.
    //
    // **Counterfactual:** put "buckets" back into the fixture announcement (it is the server's own
    // string — `backend/.../bulk_buckets.py`, pinned there by
    // `test_the_announcement_is_written_in_merchant_words`) and this fails.
    const user = userEvent.setup();
    installBulkServer({ evidenceComplete: true });
    renderPage();
    await reachEvidence(user);
    await user.click(screen.getByRole("button", { name: /^set the order$/i }));
    await screen.findByRole("heading", { name: /the order pdpd will work in/i });

    const said = screen.getByText(/pdpd split this selection by product type/i);
    expect(said.textContent).toBe(planFixture().announcement);
    expect(forbiddenWordsIn(said.textContent ?? "")).toEqual([]);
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
