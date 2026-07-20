import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { VersionManagerPage } from "./VersionManagerPage";
import * as copy from "./copy";
import {
  assertOneLiveVersion,
  BULK_RUN_ID,
  installVersionsServer,
  VersionStore,
  type VersionsServerHandle,
} from "../test/versionsServer";

// THE M4 ACCEPTANCE FLOW, AT THE SURFACE (issue #57) — the milestone seen through the screen a
// merchant actually uses, driving the REAL Version Manager against a mock backend that speaks the
// #55/#56 contract and enforces the append-only invariants itself.
//
//   edit → publish → edit again → publish
//     → the history shows the full chain, with exactly ONE live version at any instant
//     → a diff between any two versions
//     → revert to the baseline
//     → the live page matches the baseline, a NEW version row is appended with revert_of
//       provenance, ZERO credit events, and pdpd-added media is still present
//     → bulk revert of a run restores every page in it, with job progress on screen
//     → and the temporal query answers "what was live at time T" against the seeded chain.
//
// The backend counterpart (`backend/tests/acceptance/test_m4_versions.py`) proves the same claims
// against a real Postgres and the real publish pipeline. This one proves the surface never lies
// about them.

const BASELINE = "<p>Nordic wool throw — warm and honest.</p>";
const FIRST = "<p>Nordic wool throw — warm, heavy, honest.</p>";
const SECOND = "<p>Nordic wool throw — warm, heavy, honest. Built to last.</p>";

function seedTwoPublishes(): VersionStore {
  const store = new VersionStore();
  store.addPdp("pdp-1", "AX-100", "Nordic wool throw", BASELINE);
  // edit → publish
  store.publish("pdp-1", FIRST);
  // pdpd added an image along the way. Nothing on the revert path may strip it.
  store.addMedia("pdp-1", 2);
  // edit again → publish
  store.publish("pdp-1", SECOND);
  return store;
}

describe("M4 acceptance — the Version Manager flow (issue #57)", () => {
  let handle: VersionsServerHandle;

  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("runs history → one live version → diff → revert-to-baseline → the four guarantees", async () => {
    const store = seedTwoPublishes();
    handle = installVersionsServer({ store });
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);

    // === the list: the page pdpd changed is on it, with its change count ====================
    const row = (await screen.findByText(/Nordic wool throw/)).closest("tr")!;
    expect(within(row).getByText("2")).toBeInTheDocument();

    // === the history shows the FULL chain ===================================================
    await user.click(within(row).getByRole("button", { name: /^versions$/i }));
    const select = (await screen.findByLabelText(copy.VERSIONS_LABEL)) as HTMLSelectElement;
    const options = within(select).getAllByRole("option");
    expect(options).toHaveLength(3); // baseline + two publishes — the baseline is always there
    expect(options.some((o) => o.textContent?.includes(copy.BASELINE_LABEL))).toBe(true);

    // ...and EXACTLY ONE of them is live, at this instant and every instant before it.
    const live = assertOneLiveVersion(store, "pdp-1");
    expect(select.value).toBe(live.version_id);
    expect(live.fields.description).toBe(SECOND);
    expect(within(select).getAllByRole("option", { name: /Live now/ })).toHaveLength(1);

    // === the temporal query: what was live at T ==============================================
    const versions = store.pdps.get("pdp-1")!.versions;
    for (const v of versions) {
      const at = new Date(new Date(v.live_from).getTime() + 1).toISOString();
      expect(store.liveAt("pdp-1", at)?.version_id).toBe(v.version_id);
    }
    // Before pdpd knew the page, the honest answer is "nothing" — not a guess.
    const beforeAnything = new Date(
      new Date(versions[0].live_from).getTime() - 60_000,
    ).toISOString();
    expect(store.liveAt("pdp-1", beforeAnything)).toBeNull();

    // === a diff between any two versions =====================================================
    const baseline = versions[0];
    await user.selectOptions(select, baseline.version_id);
    await user.click(screen.getByRole("button", { name: copy.SHOW_DIFF }));
    const diff = await screen.findByTestId("version-diff");
    expect(diff.textContent).toContain(BASELINE);
    expect(diff.textContent).toContain(SECOND);

    // === revert to the baseline ==============================================================
    const idsBefore = versions.map((v) => v.version_id);
    const creditsBefore = store.creditEvents.length;
    const mediaBefore = store.pdps.get("pdp-1")!.mediaAdded;
    expect(mediaBefore).toBe(2);

    await user.click(screen.getByRole("button", { name: copy.REVERT }));
    expect(await screen.findByText(copy.REVERT_CONFIRM_TITLE)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: copy.REVERT_CONFIRM_CTA }));
    expect(await screen.findByText(copy.REVERT_SUCCESS_TITLE)).toBeInTheDocument();

    const after = store.pdps.get("pdp-1")!.versions;

    // 1. The live page matches the baseline, byte for byte.
    const nowLive = assertOneLiveVersion(store, "pdp-1");
    expect(nowLive.fields.description).toBe(BASELINE);
    expect(nowLive.content_hash).toBe(baseline.content_hash);

    // 2. A NEW version row was appended with revert_of provenance — nothing rewound.
    expect(after.map((v) => v.version_id).slice(0, idsBefore.length)).toEqual(idsBefore);
    expect(after).toHaveLength(idsBefore.length + 1);
    expect(nowLive.version_id).not.toBe(baseline.version_id);
    expect(nowLive.provenance).toBe("revert_of");
    expect(nowLive.revert_of_version_id).toBe(baseline.version_id);

    // 3. ZERO credit events. A revert is the one publish path that bills nothing.
    expect(store.creditEvents).toHaveLength(creditsBefore);

    // 4. Media pdpd added is still there. Removing an asset is always its own separate act.
    expect(store.pdps.get("pdp-1")!.mediaAdded).toBe(mediaBefore);

    // And the surface re-read history rather than guessing: the dropdown now carries four.
    await waitFor(() => {
      const refreshed = screen.getByLabelText(copy.VERSIONS_LABEL) as HTMLSelectElement;
      expect(within(refreshed).getAllByRole("option")).toHaveLength(4);
    });
    // Still exactly one live entry after the revert — the invariant held across the append.
    const refreshed = screen.getByLabelText(copy.VERSIONS_LABEL) as HTMLSelectElement;
    expect(within(refreshed).getAllByRole("option", { name: /Live now/ })).toHaveLength(1);
  });

  it("reverts a whole batch, and shows the job's progress while it runs", async () => {
    // A three-page batch: each page has a baseline, then one version tagged with the run.
    const store = new VersionStore();
    for (const [id, sku, title] of [
      ["pdp-1", "AX-100", "Nordic wool throw"],
      ["pdp-2", "BX-200", "Sealed bearing kit"],
      ["pdp-3", "CX-300", "Nitrile lip seal"],
    ] as const) {
      store.addPdp(id, sku, title, `<p>${title} — original.</p>`);
      store.publish(id, `<p>${title} — rewritten by the batch.</p>`, {
        bulkRunId: BULK_RUN_ID,
      });
      store.addMedia(id, 1);
    }
    handle = installVersionsServer({ store, bulkPollsToFinish: 1 });
    const creditsBefore = store.creditEvents.length;

    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" bulkPollMs={5} />);

    const row = (await screen.findByText(/Nordic wool throw/)).closest("tr")!;
    await user.click(within(row).getByRole("button", { name: /^versions$/i }));

    // The live version carries the batch tag, and the revert-the-whole-run door sits under it.
    const batchTag = await screen.findByTestId("bulk-run-tag");
    expect(within(batchTag).getByText(/Part of a batch/)).toBeInTheDocument();
    await user.click(within(batchTag).getByRole("button", { name: copy.REVERT_RUN }));

    // ONE confirmation for the whole batch, naming how many pages it covers.
    expect(await screen.findByText(copy.REVERT_RUN_CONFIRM_TITLE)).toBeInTheDocument();
    expect(screen.getByText(/3 product pages/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: copy.REVERT_RUN_CTA }));

    // A job, with progress on screen — never a claim that a three-page write already finished.
    await waitFor(() => expect(screen.getByText(copy.REVERT_RUN_DONE)).toBeInTheDocument());
    expect(screen.getByText(/Every page in the batch is back/)).toBeInTheDocument();

    // Every page in the run is back to what preceded it, by an APPEND on each.
    for (const id of ["pdp-1", "pdp-2", "pdp-3"]) {
      const pdp = store.pdps.get(id)!;
      expect(pdp.versions).toHaveLength(3); // baseline + batch version + the revert
      const live = assertOneLiveVersion(store, id);
      expect(live.provenance).toBe("revert_of");
      expect(live.fields.description).toBe(pdp.versions[0].fields.description);
      expect(live.revert_of_version_id).toBe(pdp.versions[0].version_id);
      // The batch version is still in history — a batch revert deletes nothing either.
      expect(pdp.versions[1].bulk_run_id).toBe(BULK_RUN_ID);
      // And the assets pdpd added survived the batch revert too.
      expect(pdp.mediaAdded).toBe(1);
    }

    // Still free: reverting a whole run bills nothing, however many pages it touched.
    expect(store.creditEvents).toHaveLength(creditsBefore);
  });

  it("asking for the same batch revert twice does not start a second run over the same pages", async () => {
    const store = new VersionStore();
    store.addPdp("pdp-1", "AX-100", "Nordic wool throw");
    store.publish("pdp-1", "<p>batched</p>", { bulkRunId: BULK_RUN_ID });
    handle = installVersionsServer({ store, bulkPollsToFinish: 99 });

    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" bulkPollMs={5} />);
    const row = (await screen.findByText(/Nordic wool throw/)).closest("tr")!;
    await user.click(within(row).getByRole("button", { name: /^versions$/i }));
    const batchTag = await screen.findByTestId("bulk-run-tag");
    await user.click(within(batchTag).getByRole("button", { name: copy.REVERT_RUN }));
    await user.click(await screen.findByRole("button", { name: copy.REVERT_RUN_CTA }));

    await waitFor(() => expect(screen.getByText(copy.REVERT_RUN_RUNNING)).toBeInTheDocument());
    const starts = handle.calls.filter(
      (c) => c.method === "POST" && c.path.includes("/bulk-runs/") && c.path.endsWith("/revert"),
    );
    expect(starts).toHaveLength(1);
    expect(handle.jobs.size).toBe(1);
  });
});
