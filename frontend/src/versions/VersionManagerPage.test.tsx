import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { VersionManagerPage } from "./VersionManagerPage";
import * as copy from "./copy";
import {
  assertOneLiveVersion,
  installVersionsServer,
  STORE_CSS,
  VersionStore,
  type VersionsServerHandle,
} from "../test/versionsServer";

function seeded(): VersionStore {
  const store = new VersionStore();
  store.addPdp("pdp-1", "AX-100", "Billet wheel hub");
  store.publish("pdp-1", "<p>First rewrite — machined, not cast.</p>");
  store.publish("pdp-1", "<p>Second rewrite — machined from 6061-T6 billet.</p>");
  store.addPdp("pdp-2", "BX-200", "Sealed bearing kit");
  store.publish("pdp-2", "<p>A double-row sealed unit.</p>");
  // Ingested, read, never published to — this one must never appear on the list.
  store.addPdp("pdp-3", "CX-300", "Nitrile lip seal");
  return store;
}

async function openVersions(user: ReturnType<typeof userEvent.setup>, productTitle: RegExp) {
  const row = (await screen.findByText(productTitle)).closest("tr")!;
  await user.click(within(row).getByRole("button", { name: /^versions$/i }));
}

describe("Version Manager — the list (spec 01 §10, design 04 §D)", () => {
  // These list tests assert on what is rendered, not on what the server was asked, so the
  // handle is installed for its side effect (the stubbed fetch) and never read.
  beforeEach(() => {
    vi.restoreAllMocks();
    installVersionsServer({ store: seeded() });
  });
  afterEach(() => vi.restoreAllMocks());

  it("lists only products pdpd has changed — never a page it merely read", async () => {
    render(<VersionManagerPage storeId="store-1" />);

    expect(await screen.findByText(/Billet wheel hub/)).toBeInTheDocument();
    expect(screen.getByText(/Sealed bearing kit/)).toBeInTheDocument();
    expect(screen.queryByText(/Nitrile lip seal/)).not.toBeInTheDocument();
  });

  it("shows the change count and a live-page link per row", async () => {
    render(<VersionManagerPage storeId="store-1" />);

    const row = (await screen.findByText(/Billet wheel hub/)).closest("tr")!;
    expect(within(row).getByText("2")).toBeInTheDocument();
    const link = within(row).getByRole("link", { name: new RegExp(copy.VIEW_LIVE, "i") });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("href", expect.stringContaining("ax-100"));
  });

  it("an untouched store gets the invitation, not an empty table", async () => {
    vi.restoreAllMocks();
    installVersionsServer({ store: new VersionStore() });
    const onOpenEditor = vi.fn();
    render(<VersionManagerPage storeId="store-1" onOpenEditor={onOpenEditor} />);

    expect(await screen.findByText(copy.EMPTY_TITLE)).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: copy.EMPTY_CTA }));
    expect(onOpenEditor).toHaveBeenCalled();
  });

  it("a search that finds nothing is distinguished from a store with no changes", async () => {
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    await screen.findByText(/Billet wheel hub/);

    await user.type(screen.getByLabelText(copy.SEARCH_LABEL), "no-such-part");
    await user.click(screen.getByRole("button", { name: /^search$/i }));

    expect(await screen.findByText(copy.SEARCH_EMPTY)).toBeInTheDocument();
    // Crucially NOT the "pdpd hasn't changed anything" state — that would read as data loss.
    expect(screen.queryByText(copy.EMPTY_TITLE)).not.toBeInTheDocument();
  });

  it("searches the list by SKU", async () => {
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    await screen.findByText(/Billet wheel hub/);

    await user.type(screen.getByLabelText(copy.SEARCH_LABEL), "BX-200");
    await user.click(screen.getByRole("button", { name: /^search$/i }));

    await waitFor(() => expect(screen.queryByText(/Billet wheel hub/)).not.toBeInTheDocument());
    expect(screen.getByText(/Sealed bearing kit/)).toBeInTheDocument();
  });
});

describe("Version Manager — the dropdown and row actions (design 05 §3)", () => {
  let handle: VersionsServerHandle;

  beforeEach(() => {
    vi.restoreAllMocks();
    handle = installVersionsServer({ store: seeded() });
  });
  afterEach(() => vi.restoreAllMocks());

  it("there is always a dropdown, and the baseline is always in it", async () => {
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    await openVersions(user, /Sealed bearing kit/);

    // pdp-2 has exactly one published change — and STILL has a dropdown, because the pristine
    // original is always there to choose.
    const select = await screen.findByLabelText(copy.VERSIONS_LABEL);
    const options = within(select as HTMLElement).getAllByRole("option");
    expect(options).toHaveLength(2);
    expect(options.some((o) => o.textContent?.includes(copy.BASELINE_LABEL))).toBe(true);
  });

  it("opens on the version that is live right now", async () => {
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    await openVersions(user, /Billet wheel hub/);

    const live = assertOneLiveVersion(handle.store, "pdp-1");
    const select = (await screen.findByLabelText(copy.VERSIONS_LABEL)) as HTMLSelectElement;
    expect(select.value).toBe(live.version_id);
    expect(screen.getAllByText(copy.LIVE_BADGE).length).toBeGreaterThan(0);
  });

  it("shows kind, provenance, author and timestamp for the chosen version", async () => {
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    await openVersions(user, /Billet wheel hub/);

    const select = (await screen.findByLabelText(copy.VERSIONS_LABEL)) as HTMLSelectElement;
    const baseline = handle.store.pdps.get("pdp-1")!.versions[0];
    await user.selectOptions(select, baseline.version_id);

    expect(screen.getByText("What this is")).toBeInTheDocument();
    expect(screen.getByText(copy.BASELINE_LABEL)).toBeInTheDocument();
    expect(screen.getByText("When")).toBeInTheDocument();
    expect(screen.getByText("Who")).toBeInTheDocument();
  });

  it("cannot revert to the version that is already live", async () => {
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    await openVersions(user, /Billet wheel hub/);

    expect(await screen.findByRole("button", { name: copy.REVERT })).toBeDisabled();
  });

  it("the diff is on request only, and names the fields a merchant knows", async () => {
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    await openVersions(user, /Billet wheel hub/);

    const select = (await screen.findByLabelText(copy.VERSIONS_LABEL)) as HTMLSelectElement;
    const baseline = handle.store.pdps.get("pdp-1")!.versions[0];
    await user.selectOptions(select, baseline.version_id);

    expect(screen.queryByTestId("version-diff")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: copy.SHOW_DIFF }));

    const diff = await screen.findByTestId("version-diff");
    expect(within(diff).getByText("Description")).toBeInTheDocument();
    expect(diff.textContent).toContain("Nordic wool throw");
  });
});

describe("Version Manager — revert (spec 01 §11)", () => {
  let handle: VersionsServerHandle;

  beforeEach(() => {
    vi.restoreAllMocks();
    handle = installVersionsServer({ store: seeded() });
  });
  afterEach(() => vi.restoreAllMocks());

  async function chooseBaselineAndRevert(user: ReturnType<typeof userEvent.setup>) {
    await openVersions(user, /Billet wheel hub/);
    const select = (await screen.findByLabelText(copy.VERSIONS_LABEL)) as HTMLSelectElement;
    const baseline = handle.store.pdps.get("pdp-1")!.versions[0];
    await user.selectOptions(select, baseline.version_id);
    await user.click(screen.getByRole("button", { name: copy.REVERT }));
    return baseline;
  }

  it("asks are-you-sure before it touches the store", async () => {
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    await chooseBaselineAndRevert(user);

    expect(await screen.findByText(copy.REVERT_CONFIRM_TITLE)).toBeInTheDocument();
    // Nothing has been asked of the backend yet.
    expect(handle.calls.filter((c) => c.method === "POST" && c.path.endsWith("/revert"))).toEqual(
      [],
    );
  });

  it("cancelling changes nothing", async () => {
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    await chooseBaselineAndRevert(user);
    await user.click(await screen.findByRole("button", { name: copy.REVERT_CANCEL }));

    expect(screen.queryByText(copy.REVERT_CONFIRM_TITLE)).not.toBeInTheDocument();
    expect(handle.store.pdps.get("pdp-1")!.versions).toHaveLength(3);
  });

  it("confirming appends a new version and never rewinds history", async () => {
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    const baseline = await chooseBaselineAndRevert(user);
    const before = handle.store.pdps.get("pdp-1")!.versions.map((v) => v.version_id);

    await user.click(await screen.findByRole("button", { name: copy.REVERT_CONFIRM_CTA }));

    expect(await screen.findByText(copy.REVERT_SUCCESS_TITLE)).toBeInTheDocument();
    const after = handle.store.pdps.get("pdp-1")!.versions;
    // Every prior version is still exactly where it was, and one was ADDED on top.
    expect(after.map((v) => v.version_id).slice(0, before.length)).toEqual(before);
    expect(after).toHaveLength(before.length + 1);

    const appended = after[after.length - 1];
    expect(appended.provenance).toBe("revert_of");
    expect(appended.revert_of_version_id).toBe(baseline.version_id);
    expect(appended.version_id).not.toBe(baseline.version_id);
    expect(appended.fields.description).toBe(baseline.fields.description);
  });

  it("a revert records no credit event — the one publish path that bills nothing", async () => {
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    const creditsBefore = handle.store.creditEvents.length;

    await chooseBaselineAndRevert(user);
    await user.click(await screen.findByRole("button", { name: copy.REVERT_CONFIRM_CTA }));
    await screen.findByText(copy.REVERT_SUCCESS_TITLE);

    expect(handle.store.creditEvents).toHaveLength(creditsBefore);
  });

  it("a safety failure blocks and leads with the state of the store", async () => {
    vi.restoreAllMocks();
    const store = seeded();
    handle = installVersionsServer({
      store,
      revertOutcome: {
        status: "judge_blocked",
        message: "internal detail the merchant never reads",
        pdp_id: "pdp-1",
        target_version_id: "v1",
        version_id: null,
        provenance: null,
        metered: false,
        report: {
          outcome: "hard_fail",
          headline: "Blocked — pdpd could not prove 1 thing survived.",
          groups: [
            {
              cause: "vendor_hook:judge.me",
              severity: "hard",
              consequence: "your reviews widget would disappear from this page.",
              count: 1,
              details: ["div.jdgm-widget"],
            },
          ],
          actions: ["fix", "edit", "skip"],
          allow_publish_anyway: false,
        },
      },
    });
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    await chooseBaselineAndRevert(user);
    await user.click(await screen.findByRole("button", { name: copy.REVERT_CONFIRM_CTA }));

    expect(await screen.findByText(copy.REVERT_BLOCKED_TITLE)).toBeInTheDocument();
    expect(screen.getByText(/reviews widget would disappear/i)).toBeInTheDocument();
    // Nothing was appended: the page is exactly as it was.
    expect(store.pdps.get("pdp-1")!.versions).toHaveLength(3);
  });

  it("reverting to what is already live is reported as a no-op, not a success", async () => {
    vi.restoreAllMocks();
    const store = seeded();
    handle = installVersionsServer({
      store,
      revertOutcome: {
        status: "already_reverted",
        message: "This page already shows that version — nothing to revert.",
        pdp_id: "pdp-1",
        target_version_id: "v1",
        version_id: null,
        provenance: null,
        metered: false,
        report: null,
      },
    });
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    await chooseBaselineAndRevert(user);
    await user.click(await screen.findByRole("button", { name: copy.REVERT_CONFIRM_CTA }));

    expect(await screen.findByText(copy.ALREADY_REVERTED_TITLE)).toBeInTheDocument();
    expect(store.pdps.get("pdp-1")!.versions).toHaveLength(3);
  });
});

describe("Version Manager — Preview (spec 01 §10)", () => {
  let handle: VersionsServerHandle;

  beforeEach(() => {
    vi.restoreAllMocks();
    handle = installVersionsServer({ store: seeded() });
  });
  afterEach(() => vi.restoreAllMocks());

  it("previews the SELECTED version's content, not whatever is live", async () => {
    const write = vi.fn();
    vi.stubGlobal(
      "open",
      vi.fn(() => ({ document: { write, close: vi.fn() } })),
    );
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    await openVersions(user, /Billet wheel hub/);

    const select = (await screen.findByLabelText(copy.VERSIONS_LABEL)) as HTMLSelectElement;
    const pdp = handle.store.pdps.get("pdp-1")!;
    const baseline = pdp.versions[0];
    const live = pdp.versions[pdp.versions.length - 1];
    expect(baseline.fields.description).not.toBe(live.fields.description);

    await user.selectOptions(select, baseline.version_id);
    await user.click(screen.getByRole("button", { name: copy.PREVIEW }));

    await waitFor(() => expect(write).toHaveBeenCalled());
    const doc = write.mock.calls[0][0] as string;
    // The baseline's body — NOT the live body. This is the whole point of the surface.
    expect(doc).toContain(baseline.fields.description);
    expect(doc).not.toContain(live.fields.description);
    // Rendered in the merchant's own stylesheet, and labelled as not-live.
    expect(doc).toContain(STORE_CSS);
    expect(doc).toContain("NOT what your store is showing right now");
  });

  it("previewing never touches the store", async () => {
    vi.stubGlobal(
      "open",
      vi.fn(() => ({ document: { write: vi.fn(), close: vi.fn() } })),
    );
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    await openVersions(user, /Billet wheel hub/);
    await user.click(await screen.findByRole("button", { name: copy.PREVIEW }));

    await waitFor(() => expect(window.open).toHaveBeenCalled());
    expect(handle.calls.every((c) => c.method === "GET")).toBe(true);
    expect(handle.store.pdps.get("pdp-1")!.versions).toHaveLength(3);
  });

  it("surfaces a blocked pop-up instead of appearing to do nothing", async () => {
    vi.stubGlobal(
      "open",
      vi.fn(() => null),
    );
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    await openVersions(user, /Billet wheel hub/);
    await user.click(await screen.findByRole("button", { name: copy.PREVIEW }));

    expect(await screen.findByText(copy.PREVIEW_BLOCKED)).toBeInTheDocument();
  });
});

describe("Version Manager — the 3-dot menu (design 05 §3)", () => {
  let handle: VersionsServerHandle;

  beforeEach(() => {
    vi.restoreAllMocks();
    handle = installVersionsServer({ store: seeded() });
  });
  afterEach(() => vi.restoreAllMocks());

  it("metrics says honestly that the tracker isn't here yet, rather than going nowhere", async () => {
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" />);
    await openVersions(user, /Billet wheel hub/);

    await user.click(await screen.findByRole("button", { name: copy.MORE_ACTIONS }));
    await user.click(screen.getByRole("menuitem", { name: copy.GO_TO_METRICS }));

    expect(screen.getByText(copy.METRICS_PLACEHOLDER)).toBeInTheDocument();
  });

  it("hands metrics to the tracker once one exists", async () => {
    const onOpenMetrics = vi.fn();
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" onOpenMetrics={onOpenMetrics} />);
    await openVersions(user, /Billet wheel hub/);

    await user.click(await screen.findByRole("button", { name: copy.MORE_ACTIONS }));
    await user.click(screen.getByRole("menuitem", { name: copy.GO_TO_METRICS }));

    expect(onOpenMetrics).toHaveBeenCalledWith("pdp-1");
    expect(screen.queryByText(copy.METRICS_PLACEHOLDER)).not.toBeInTheDocument();
  });

  it("edit-this-version hands the chosen version's content to the editor", async () => {
    const onEditVersion = vi.fn();
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" onEditVersion={onEditVersion} />);
    await openVersions(user, /Billet wheel hub/);

    const select = (await screen.findByLabelText(copy.VERSIONS_LABEL)) as HTMLSelectElement;
    const baseline = handle.store.pdps.get("pdp-1")!.versions[0];
    await user.selectOptions(select, baseline.version_id);
    await user.click(screen.getByRole("button", { name: copy.MORE_ACTIONS }));
    await user.click(screen.getByRole("menuitem", { name: copy.EDIT_THIS_VERSION }));

    await waitFor(() => expect(onEditVersion).toHaveBeenCalled());
    expect(onEditVersion.mock.calls[0][0]).toMatchObject({
      pdpId: "pdp-1",
      versionId: baseline.version_id,
      fields: { description: baseline.fields.description },
    });
    // Loading a version into the editor is NOT a publish — nothing reached the store.
    expect(handle.calls.some((c) => c.method === "POST" && c.path.endsWith("/revert"))).toBe(false);
  });

  it("warns before replacing unsaved work in the editor [PROPOSED edge case]", async () => {
    const onEditVersion = vi.fn();
    const user = userEvent.setup();
    render(
      <VersionManagerPage storeId="store-1" hasUnsavedWip onEditVersion={onEditVersion} />,
    );
    await openVersions(user, /Billet wheel hub/);

    await user.click(await screen.findByRole("button", { name: copy.MORE_ACTIONS }));
    await user.click(screen.getByRole("menuitem", { name: copy.EDIT_THIS_VERSION }));

    expect(await screen.findByText(copy.UNSAVED_WIP_TITLE)).toBeInTheDocument();
    expect(onEditVersion).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: copy.UNSAVED_WIP_CTA }));
    await waitFor(() => expect(onEditVersion).toHaveBeenCalled());
  });

  it("does not warn when there is nothing unsaved to lose", async () => {
    const onEditVersion = vi.fn();
    const user = userEvent.setup();
    render(<VersionManagerPage storeId="store-1" onEditVersion={onEditVersion} />);
    await openVersions(user, /Billet wheel hub/);

    await user.click(await screen.findByRole("button", { name: copy.MORE_ACTIONS }));
    await user.click(screen.getByRole("menuitem", { name: copy.EDIT_THIS_VERSION }));

    await waitFor(() => expect(onEditVersion).toHaveBeenCalled());
    expect(screen.queryByText(copy.UNSAVED_WIP_TITLE)).not.toBeInTheDocument();
  });
});

// --- the hand-off arrives focused (issue #72) ---------------------------------------------
//
// "Open in Version Manager" on a specific attributed version used to land on the unfiltered list:
// the shell passed the version id as a React `key` and dropped the pdp id entirely. These tests
// assert the identifiers are *carried*, so dropping one again fails the suite rather than quietly
// degrading the button into a tab switch.
describe("Version Manager — a hand-off lands on what it named (#72)", () => {
  let store: VersionStore;

  beforeEach(() => {
    vi.restoreAllMocks();
    store = seeded();
    installVersionsServer({ store });
  });
  afterEach(() => vi.restoreAllMocks());

  it("opens the history of the page it was handed, without a click", async () => {
    render(<VersionManagerPage storeId="store-1" focus={{ pdpId: "pdp-2" }} />);

    expect(await screen.findByTestId("history-pdp-2")).toBeInTheDocument();
    // Only that page — a hand-off is not "expand everything".
    expect(screen.queryByTestId("history-pdp-1")).not.toBeInTheDocument();
  });

  it("opens the dropdown on the version it was handed, not on the live one", async () => {
    const versions = store.pdps.get("pdp-1")!.versions;
    const baseline = versions[0];
    const live = versions[versions.length - 1];
    expect(baseline.version_id).not.toBe(live.version_id);

    render(
      <VersionManagerPage
        storeId="store-1"
        focus={{ pdpId: "pdp-1", versionId: baseline.version_id }}
      />,
    );

    const history = await screen.findByTestId("history-pdp-1");
    await waitFor(() =>
      expect(within(history).getByRole("combobox")).toHaveValue(baseline.version_id),
    );
    // The default — the live version — is what it would have shown had the id been dropped.
    expect(within(history).getByRole("combobox")).not.toHaveValue(live.version_id);
  });

  it("falls back to the live version when the store does not hold the handed id", async () => {
    const live = assertOneLiveVersion(store, "pdp-1");

    render(
      <VersionManagerPage storeId="store-1" focus={{ pdpId: "pdp-1", versionId: "v-nope" }} />,
    );

    const history = await screen.findByTestId("history-pdp-1");
    await waitFor(() =>
      expect(within(history).getByRole("combobox")).toHaveValue(live.version_id),
    );
    // `toHaveValue` alone cannot see a faked selection: a controlled <select> holding an id that
    // matches no option reports selectedIndex 0, and option 0 here IS the live version. These two
    // read what the merchant is actually looking at — a written-through fake selects nothing, so
    // `selected` is null and the whole version-detail block below the dropdown disappears.
    expect(within(history).getByText("What this is")).toBeInTheDocument();
    const cb = within(history).getByRole("combobox") as HTMLSelectElement;
    expect(cb.options[cb.selectedIndex]?.value).toBe(live.version_id);
  });

  it("lands on the handed page even when it sorts off the loaded page of the list", async () => {
    // The list route serves 50 rows, newest-changed first, and this surface has no pager. The
    // pages metrics attribute numbers to are changed *a while ago*, so the row a hand-off names
    // is routinely past the end of the loaded page — which is exactly where the hand-off used to
    // silently degrade into "here is the unfiltered list".
    vi.restoreAllMocks();
    const big = new VersionStore();
    for (let i = 0; i < 60; i += 1) {
      big.addPdp(`pdp-${i}`, `SKU-${i}`, `Part number ${i}`);
      big.publish(`pdp-${i}`, `<p>rewrite ${i}</p>`);
    }
    installVersionsServer({ store: big });

    render(<VersionManagerPage storeId="store-1" focus={{ pdpId: "pdp-55" }} />);

    // The proof it is the paged case: the list itself stopped short of this row.
    expect(await screen.findByText("Part number 0")).toBeInTheDocument();
    expect(screen.queryByText("Part number 59")).not.toBeInTheDocument();

    expect(await screen.findByTestId("history-pdp-55")).toBeInTheDocument();
    expect(screen.getByText("Part number 55")).toBeInTheDocument();
    // And the caption counts what is on screen against the whole list — both numbers measured.
    expect(screen.getByText("Showing 51 of 60 changed products")).toBeInTheDocument();
  });

  it("does not invent a row for a page pdpd has never changed", async () => {
    // `pdp-3` is ingested and read, never published to — it is not a changed product, and a
    // hand-off naming it must leave the list telling the truth rather than manufacture a line.
    render(<VersionManagerPage storeId="store-1" focus={{ pdpId: "pdp-3" }} />);

    expect(await screen.findByText(/Billet wheel hub/)).toBeInTheDocument();
    expect(screen.queryByText(/Nitrile lip seal/)).not.toBeInTheDocument();
    expect(screen.queryByTestId("history-pdp-3")).not.toBeInTheDocument();
    expect(screen.getByText("2 changed products")).toBeInTheDocument();
  });

  it("no hand-off still opens on the unfiltered list", async () => {
    render(<VersionManagerPage storeId="store-1" />);

    expect(await screen.findByText(/Billet wheel hub/)).toBeInTheDocument();
    expect(screen.queryByTestId("history-pdp-1")).not.toBeInTheDocument();
    expect(screen.queryByTestId("history-pdp-2")).not.toBeInTheDocument();
  });
});
