import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { MobilePdps } from "./MobilePdps";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const RUN_ID = "run-1";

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

const VERSIONS = [
  version({ version_id: "v-live", is_live: true, bulk_run_id: RUN_ID }),
  version({ version_id: "v-old", kind: "baseline", is_live: false }),
];

afterEach(() => vi.restoreAllMocks());

describe("MobilePdps — revert (the sole mobile write)", () => {
  it("reverts one page with an explicit confirm and shows the outcome", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : (input as Request).url;
      calls.push({ url, init });
      if (url.includes("/changed-products")) return jsonResponse(CHANGED);
      if (url.endsWith("/versions")) return jsonResponse(VERSIONS);
      if (url.includes("/pdps/pdp-1/revert")) {
        return jsonResponse({
          status: "published",
          message: "",
          pdp_id: "pdp-1",
          target_version_id: "v-old",
          version_id: "v-new",
          provenance: "revert_of",
          metered: false,
          report: null,
        });
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<MobilePdps storeId="s1" csrf="csrf-1" />);
    await userEvent.click(await screen.findByText("Trail Runner 12"));
    await userEvent.click(await screen.findByRole("button", { name: /revert to this/i }));

    await waitFor(() =>
      expect(screen.getByText(/reverted\. the live page is back/i)).toBeInTheDocument(),
    );
    const revertCall = calls.find((c) => c.url.includes("/pdps/pdp-1/revert"));
    expect(revertCall).toBeTruthy();
    const body = JSON.parse((revertCall!.init!.body as string) ?? "{}");
    // The revert carries an explicit are-you-sure and names the target version.
    expect(body.confirm).toBe(true);
    expect(body.version_id).toBe("v-old");
  });

  it("reverts a whole run through the bulk-run revert job", async () => {
    const calls: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : (input as Request).url;
      calls.push(url);
      if (url.includes("/changed-products")) return jsonResponse(CHANGED);
      if (url.endsWith("/versions")) return jsonResponse(VERSIONS);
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

    render(<MobilePdps storeId="s1" csrf="csrf-1" />);
    await userEvent.click(await screen.findByText("Trail Runner 12"));
    await userEvent.click(await screen.findByRole("button", { name: /revert whole run/i }));

    // The callout shows the merchant's word ("Done"), never the raw server state code (D-023).
    await waitFor(() => expect(screen.getByTestId("batch-status")).toHaveTextContent(/done/i));
    expect(screen.getByTestId("batch-status")).not.toHaveTextContent("succeeded");
    expect(calls.some((u) => u.includes(`/bulk-runs/${RUN_ID}/revert`))).toBe(true);
  });
});
