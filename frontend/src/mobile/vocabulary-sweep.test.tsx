import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { MobileJobs } from "./screens/MobileJobs";
import { MobilePdps } from "./screens/MobilePdps";

// The rendered-DOM vocabulary sweep (D-023, issue #109 Acceptance: "vocabulary sweeps run over the
// rendered DOM"). copy.test.ts pins that the copy *functions* never echo a raw code; this file
// pins the other half — that the mobile *screens* actually call them, so no server-authored
// machine token (a version `kind`, a job `state`, a provenance) is ever rendered verbatim to a
// merchant. Each screen is driven with fixtures whose fields carry the raw codes; the sweep then
// asserts those codes are absent from the rendered text while the human labels are present. Render
// `{v.kind}` / `{batch.state}` raw again and this sweep goes red.

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

//: The server codes that must never survive to the rendered DOM. Each is chosen so its authored
//: label does NOT contain it as a substring — a raw leak is the only way it can appear.
const FORBIDDEN_CODES = [
  "baseline",
  "revert_of",
  "pdpd_push",
  "succeeded",
  "pending",
] as const;

function assertNoRawCodes(text: string) {
  for (const code of FORBIDDEN_CODES) {
    expect(text).not.toContain(code);
  }
}

afterEach(() => vi.restoreAllMocks());

const CHANGED = {
  total: 1,
  limit: 50,
  offset: 0,
  products: [
    {
      pdp_id: "pdp-1",
      sku: "SKU-1",
      title: "Trail Runner 12",
      url: "https://store.example/p/trail-runner-12",
      change_count: 2,
      first_changed_at: "2026-07-01T00:00:00Z",
      last_changed_at: "2026-07-10T00:00:00Z",
      live_version_id: "v-live",
      live_since: "2026-07-10T00:00:00Z",
    },
  ],
};

function version(over: Record<string, unknown>) {
  return {
    version_id: "v0",
    pdp_id: "pdp-1",
    kind: "published",
    provenance: "pdpd_push",
    content_hash: "h",
    live_from: "2026-07-01T00:00:00Z",
    live_until: null,
    is_live: false,
    bulk_run_id: null,
    revert_of_version_id: null,
    created_by: null,
    created_at: "2026-07-01T00:00:00Z",
    spilled: false,
    tags: [],
    ...over,
  };
}

describe("mobile rendered-DOM vocabulary sweep (D-023)", () => {
  it("MobilePdps renders version-kind and batch-state words, never the server codes", async () => {
    const RUN_ID = "run-1";
    // A baseline version (kind=baseline, provenance=pdpd_push) that also belongs to a bulk run,
    // plus a revert version (provenance=revert_of) — the three codes the history card once leaked.
    const VERSIONS = [
      version({ version_id: "v-base", kind: "baseline", bulk_run_id: RUN_ID }),
      version({ version_id: "v-rev", kind: "published", provenance: "revert_of" }),
    ];
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : (input as Request).url;
      if (url.includes("/changed-products")) return jsonResponse(CHANGED);
      if (url.endsWith("/versions")) return jsonResponse(VERSIONS);
      // The single-version fetch (`/versions/{id}`) that backs the in-app viewer.
      if (url.endsWith("/versions/v-base")) {
        return jsonResponse({
          ...VERSIONS[0],
          fields: { description: "original body" },
        });
      }
      if (url.includes(`/bulk-runs/${RUN_ID}/revert`)) {
        return jsonResponse(
          {
            job_id: "job-1",
            bulk_run_id: RUN_ID,
            state: "succeeded",
            pages: 3,
            reverted: 3,
            already_reverted: 0,
            failed: 0,
            items: [],
          },
          202,
        );
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<MobilePdps storeId="s1" csrf="csrf-1" />);
    await userEvent.click(await screen.findByText("Trail Runner 12"));

    // The history cards author the kind/provenance codes into words.
    await waitFor(() => expect(screen.getByText(/original \(before pdpd\)/i)).toBeInTheDocument());
    expect(screen.getByText(/put back an earlier version/i)).toBeInTheDocument();

    // Open the baseline version in the in-app viewer — the viewer bar must author the kind too, not
    // echo the raw code. Render `{viewing.kind}` raw again and this assertion (and the sweep) go red.
    await userEvent.click(screen.getAllByRole("button", { name: /^view$/i })[0]);
    await waitFor(() =>
      expect(screen.getByRole("dialog", { name: /view only/i })).toBeInTheDocument(),
    );
    expect(screen.getByText(/view only — original \(before pdpd\)/i)).toBeInTheDocument();

    // Drive the batch revert so the batch-state callout renders too.
    await userEvent.click(screen.getByRole("button", { name: /revert whole run/i }));
    await waitFor(() => expect(screen.getByTestId("batch-status")).toHaveTextContent(/done/i));

    assertNoRawCodes(container.textContent ?? "");
  });

  it("MobileJobs renders job kind/state words, never the server codes", async () => {
    const JOBS = {
      jobs: [
        {
          id: "j1",
          kind: "bulk",
          state: "succeeded",
          progress: { pages: 3, reverted: 3 },
          created_at: "2026-07-10T00:00:00Z",
          updated_at: "2026-07-10T00:00:00Z",
        },
        {
          id: "j2",
          kind: "ingest",
          state: "pending",
          progress: {},
          created_at: "2026-07-09T00:00:00Z",
          updated_at: "2026-07-09T00:00:00Z",
        },
      ],
    };
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : (input as Request).url;
      if (url.includes("/jobs")) return jsonResponse(JOBS);
      if (url.includes("/activity")) return jsonResponse({ entries: [] });
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<MobileJobs storeId="s1" />);

    await waitFor(() => expect(screen.getByText("Bulk run")).toBeInTheDocument());
    expect(screen.getByText("Done")).toBeInTheDocument();
    expect(screen.getByText("Queued")).toBeInTheDocument();

    assertNoRawCodes(container.textContent ?? "");
  });
});
