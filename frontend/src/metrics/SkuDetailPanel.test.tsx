import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { PdpMetrics, WindowDelta } from "../api/metrics";
import type { Version } from "../api/versions";
import * as copy from "./copy";
import { SkuDetailPanel } from "./SkuDetailPanel";

function windowDelta(over: Partial<WindowDelta> = {}): WindowDelta {
  return {
    window: "30d",
    observed_at: "2026-07-20T00:00:00+00:00",
    source_report_id: "rpt-30",
    has_observation: true,
    supplied_kpis: ["revenue", "units"],
    baseline_supplied_kpis: ["revenue", "units"],
    kpis: [
      { kpi: "units", current: 150, baseline: 100, delta_pct: 50, state: "ok" },
      {
        kpi: "revenue",
        current: { amount: "3000", currency_code: "USD" },
        baseline: { amount: "2000", currency_code: "USD" },
        delta_pct: 50,
        state: "ok",
      },
    ],
    attribution: {
      mixed: false,
      version_ids: ["ver-2"],
      live_version_id: "ver-2",
      sole_version_id: "ver-2",
      interval_start: "2026-06-20T00:00:00+00:00",
      interval_end: "2026-07-20T00:00:00+00:00",
      segments: [
        {
          version_id: "ver-2",
          kind: "published",
          live_from: "2026-06-01T00:00:00+00:00",
          live_until: null,
          overlap_start: "2026-06-20T00:00:00+00:00",
          overlap_end: "2026-07-20T00:00:00+00:00",
          fraction: 1,
        },
      ],
    },
    ...over,
  };
}

const METRICS: PdpMetrics = {
  store_id: "store-1",
  pdp_id: "pdp-a",
  sku: "AAA-1",
  title: "Alpine Daypack 18L",
  url: "https://shop.example/p/aaa-1",
  tracked: true,
  tracked_reason: "pdpd_published",
  tracked_since: "2026-06-01T00:00:00+00:00",
  baseline: {
    captured: true,
    captured_at: "2026-06-01T00:00:00+00:00",
    sku: "AAA-1",
    windows: ["30d", "90d"],
  },
  windows: [windowDelta()],
};

const VERSIONS: Version[] = [
  {
    version_id: "ver-2",
    pdp_id: "pdp-a",
    kind: "published",
    provenance: "pdpd_push",
    content_hash: "h2",
    live_from: "2026-06-01T00:00:00+00:00",
    live_until: null,
    is_live: true,
    bulk_run_id: null,
    revert_of_version_id: null,
    created_by: null,
    created_at: "2026-06-01T00:00:00+00:00",
    spilled: false,
    tags: [],
  },
];

describe("the per-SKU detail", () => {
  it("shows the baseline the Δ% is measured against", () => {
    render(
      <SkuDetailPanel
        storeId="store-1"
        pdpId="pdp-a"
        window="30d"
        onClose={() => {}}
        initialMetrics={METRICS}
        initialVersions={VERSIONS}
      />,
    );
    expect(screen.getByText(/Captured 2026-06-01/)).toBeInTheDocument();
    expect(screen.getByText("$2,000.00")).toBeInTheDocument(); // the pre-edit revenue
    // Units and revenue both moved +50% — the point is that a Δ is stated at all, twice over.
    expect(screen.getAllByText("+50.0%")).toHaveLength(2);
  });

  it("links the attributed version into the Version Manager", async () => {
    const user = userEvent.setup();
    const open = vi.fn();
    render(
      <SkuDetailPanel
        storeId="store-1"
        pdpId="pdp-a"
        window="30d"
        onClose={() => {}}
        onOpenVersionManager={open}
        initialMetrics={METRICS}
        initialVersions={VERSIONS}
      />,
    );
    expect(screen.getByText("live now")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Open in Version Manager" }));
    expect(open).toHaveBeenCalledWith("pdp-a", "ver-2");
  });

  it("refuses to credit a mixed window to one version, and says why", () => {
    const mixed = windowDelta({
      attribution: {
        ...windowDelta().attribution,
        mixed: true,
        sole_version_id: null,
        version_ids: ["ver-1", "ver-2"],
        segments: [
          {
            version_id: "ver-1",
            kind: "baseline",
            live_from: "2026-05-01T00:00:00+00:00",
            live_until: "2026-07-01T00:00:00+00:00",
            overlap_start: "2026-06-20T00:00:00+00:00",
            overlap_end: "2026-07-01T00:00:00+00:00",
            fraction: 0.37,
          },
          { ...windowDelta().attribution.segments[0], fraction: 0.63 },
        ],
      },
    });
    render(
      <SkuDetailPanel
        storeId="store-1"
        pdpId="pdp-a"
        window="30d"
        onClose={() => {}}
        initialMetrics={{ ...METRICS, windows: [mixed] }}
        initialVersions={VERSIONS}
      />,
    );
    expect(screen.getByText(copy.MIXED_WINDOW)).toBeInTheDocument();
    expect(screen.getByText(/37% of the window/)).toBeInTheDocument();
  });

  it("states the missing baseline rather than showing a page of zeros", () => {
    const bare = windowDelta({
      has_observation: false,
      observed_at: null,
      source_report_id: null,
      supplied_kpis: [],
      baseline_supplied_kpis: [],
      kpis: [],
      attribution: {
        mixed: false,
        version_ids: [],
        live_version_id: null,
        sole_version_id: null,
        interval_start: null,
        interval_end: null,
        segments: [],
      },
    });
    render(
      <SkuDetailPanel
        storeId="store-1"
        pdpId="pdp-a"
        window="30d"
        onClose={() => {}}
        initialMetrics={{
          ...METRICS,
          baseline: { captured: false, captured_at: null, sku: null, windows: [] },
          windows: [bare],
        }}
        initialVersions={[]}
      />,
    );
    expect(screen.getByText(copy.NO_BASELINE_TITLE)).toBeInTheDocument();
    expect(screen.getByText(copy.UNKNOWN_ATTRIBUTION)).toBeInTheDocument();
    expect(screen.queryByText(/0\.0%/)).not.toBeInTheDocument();
  });
});
