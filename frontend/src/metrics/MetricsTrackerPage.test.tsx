import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  STORE_ID,
  attributedTo,
  installMetricsServer,
  moneyDelta,
  noBaselineDelta,
  okDelta,
  row,
  untouchedRow,
  type MetricsServer,
} from "../test/metricsServer";
import type { PdpMetrics } from "../api/metrics";
import * as copy from "./copy";
import { MetricsTrackerPage } from "./MetricsTrackerPage";

// The tracker's surface behaviour: sort, filter, window switching — and, above all, what it does
// when it has nothing to say. Each empty-state assertion below is really an assertion that a zero
// is *absent* from the DOM, because a plausible-looking 0% is the exact failure this milestone is
// built to avoid.

const ROWS_30D = [
  row({
    pdp_id: "pdp-a",
    sku: "AAA-1",
    title: "Alpine Daypack 18L",
    deltas: {
      revenue: moneyDelta("revenue", "3000", "2000"),
      units: okDelta("units", 30, 20),
      traffic: okDelta("traffic", 900, 600),
    },
    attribution: attributedTo("ver-a"),
  }),
  row({
    pdp_id: "pdp-b",
    sku: "BBB-2",
    title: "Granite Rain Shell",
    tracked_reason: "pdpd_published",
    deltas: {
      revenue: moneyDelta("revenue", "500", "2000"),
      units: okDelta("units", 5, 20),
      // The platform never reported visitors for this SKU — absent, never zero.
    },
  }),
  // Tracked, published through pdpd, and nothing mirrored yet: the honest "not enough data" row.
  untouchedRow("pdp-c", "CCC-3"),
];

const ROWS_90D = [
  row({
    pdp_id: "pdp-a",
    sku: "AAA-1",
    title: "Alpine Daypack 18L",
    window: "90d",
    deltas: {
      revenue: moneyDelta("revenue", "9000", "9000"),
      units: noBaselineDelta("units", 90),
    },
  }),
];

let server: MetricsServer;

beforeEach(() => {
  vi.unstubAllGlobals();
  server = installMetricsServer({ byWindow: { "30d": ROWS_30D, "90d": ROWS_90D, "365d": [] } });
});

function skuOrder(): string[] {
  const body = screen.getAllByRole("rowgroup")[1];
  return within(body)
    .getAllByRole("row")
    .map((r) => within(r).getAllByRole("cell")[0].textContent ?? "");
}

describe("the metrics tracker table", () => {
  it("renders the tracked population with its mirrored figures", async () => {
    render(<MetricsTrackerPage storeId={STORE_ID} />);
    expect(await screen.findByText("Alpine Daypack 18L")).toBeInTheDocument();
    expect(screen.getByText("$3,000.00")).toBeInTheDocument();
    // AAA-1 moved +50% on all three KPIs — three Δ cells, each a real mirrored ratio.
    expect(screen.getAllByText("+50.0%")).toHaveLength(3);
    expect(screen.getByText(/Showing 3 of 3 tracked SKUs/)).toBeInTheDocument();
  });

  it("sorts a column ascending and descending on click", async () => {
    const user = userEvent.setup();
    render(<MetricsTrackerPage storeId={STORE_ID} />);
    await screen.findByText("Alpine Daypack 18L");

    // Default sort is revenue descending — and the SKU with no revenue at all sits last.
    expect(skuOrder()).toEqual(["AAA-1", "BBB-2", "CCC-3"]);

    await user.click(screen.getByRole("button", { name: /^Revenue/ }));
    // Ascending now: the two known figures swap, the unknown STAYS last. An absence is not a
    // small number, so it must not lead an ascending sort.
    expect(skuOrder()).toEqual(["BBB-2", "AAA-1", "CCC-3"]);

    await user.click(screen.getByRole("button", { name: /^Revenue/ }));
    expect(skuOrder()).toEqual(["AAA-1", "BBB-2", "CCC-3"]);
  });

  it("re-sorts when a hot filter is chosen, and releases it on a manual sort", async () => {
    const user = userEvent.setup();
    render(<MetricsTrackerPage storeId={STORE_ID} />);
    await screen.findByText("Alpine Daypack 18L");

    const decliners = screen.getByRole("button", { name: "Biggest decliners" });
    await user.click(decliners);
    expect(decliners).toHaveAttribute("aria-pressed", "true");
    expect(skuOrder()).toEqual(["BBB-2", "AAA-1", "CCC-3"]);

    await user.click(screen.getByRole("button", { name: /^Units/ }));
    expect(decliners).toHaveAttribute("aria-pressed", "false");
  });

  it("filters by search across SKU and title", async () => {
    const user = userEvent.setup();
    render(<MetricsTrackerPage storeId={STORE_ID} />);
    await screen.findByText("Alpine Daypack 18L");

    await user.type(screen.getByLabelText("Search the table"), "granite");
    expect(skuOrder()).toEqual(["BBB-2"]);
    expect(screen.getByText(/Showing 1 of 3 tracked SKUs/)).toBeInTheDocument();
  });

  it("filters with a rule, and says so honestly when nothing matches", async () => {
    const user = userEvent.setup();
    render(<MetricsTrackerPage storeId={STORE_ID} />);
    await screen.findByText("Alpine Daypack 18L");

    await user.click(screen.getByRole("button", { name: /^Filter/ }));
    await user.click(screen.getByRole("button", { name: "+ Add rule" }));
    await user.selectOptions(screen.getByLabelText("Rule 1 field"), "d_revenue");
    await user.selectOptions(screen.getByLabelText("Rule 1 operator"), "is negative");
    expect(skuOrder()).toEqual(["BBB-2"]);

    await user.selectOptions(screen.getByLabelText("Rule 1 field"), "title");
    await user.type(screen.getByLabelText("Rule 1 value"), "zzz");
    expect(screen.getByText(copy.EMPTY_FILTERED)).toBeInTheDocument();
  });

  it("switches windows by re-reading the platform's own report for that window", async () => {
    const user = userEvent.setup();
    render(<MetricsTrackerPage storeId={STORE_ID} />);
    await screen.findByText("Alpine Daypack 18L");
    expect(screen.getByText(/Window: past 30 days/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Past 90 days" }));
    await waitFor(() => expect(server.requestedWindows).toContain("90d"));
    expect(await screen.findByText(/Window: past 90 days/)).toBeInTheDocument();
    await waitFor(() => expect(skuOrder()).toEqual(["AAA-1"]));
  });

  it("offers the sketch's 2-year window but refuses to invent it", async () => {
    render(<MetricsTrackerPage storeId={STORE_ID} />);
    await screen.findByText("Alpine Daypack 18L");
    const twoYear = screen.getByRole("button", { name: copy.WINDOW_2Y_LABEL });
    expect(twoYear).toBeDisabled();
    expect(twoYear).toHaveAttribute("title", copy.WINDOW_2Y_UNAVAILABLE);
  });

  it("shows and hides identity columns", async () => {
    const user = userEvent.setup();
    render(<MetricsTrackerPage storeId={STORE_ID} />);
    await screen.findByText("Alpine Daypack 18L");

    expect(screen.queryByRole("button", { name: /Tracked because/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Columns" }));
    await user.click(screen.getByLabelText("Tracked because"));
    expect(screen.getByRole("button", { name: /Tracked because/ })).toBeInTheDocument();
    expect(screen.getAllByText("published through pdpd").length).toBeGreaterThan(0);
  });
});

describe("honest empty and partial states", () => {
  it("says 'not enough data yet' for a tracked SKU with nothing mirrored — never 0%", async () => {
    render(<MetricsTrackerPage storeId={STORE_ID} />);
    const body = await screen.findByText("CCC-3");
    const rowEl = body.closest("tr") as HTMLElement;
    const cells = within(rowEl).getAllByRole("cell");
    const text = cells.map((c) => c.textContent).join(" ");
    expect(text).toContain(copy.NOT_ENOUGH_DATA);
    expect(text).not.toMatch(/0(\.0)?%/);
    expect(text).not.toMatch(/\$0/);
  });

  it("marks a platform-missing KPI unavailable with its reason, not as a zero", async () => {
    render(<MetricsTrackerPage storeId={STORE_ID} />);
    const skuCell = await screen.findByText("BBB-2");
    const rowEl = skuCell.closest("tr") as HTMLElement;
    const gaps = within(rowEl)
      .getAllByText(copy.UNAVAILABLE)
      .map((el) => el.getAttribute("title"));
    // Visitors and its Δ both explain themselves.
    expect(gaps.length).toBeGreaterThanOrEqual(2);
    expect(gaps[0]).toContain("Visitors");
  });

  it("declines a Δ when there is no baseline, while still showing the mirrored figure", async () => {
    const user = userEvent.setup();
    render(<MetricsTrackerPage storeId={STORE_ID} />);
    await screen.findByText("Alpine Daypack 18L");
    await user.click(screen.getByRole("button", { name: "Past 90 days" }));

    const unitsCell = await screen.findByText("90");
    const rowEl = unitsCell.closest("tr") as HTMLElement;
    expect(within(rowEl).getAllByText(copy.NOT_ENOUGH_DATA).length).toBeGreaterThan(0);
  });

  it("shows the tracked-population empty state rather than a table of zeros", async () => {
    render(<MetricsTrackerPage storeId={STORE_ID} />);
    const user = userEvent.setup();
    await screen.findByText("Alpine Daypack 18L");
    await user.click(screen.getByRole("button", { name: "Past 1 year" }));

    expect(await screen.findByText(copy.EMPTY_POPULATION_TITLE)).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("never states a population it did not measure — a store bigger than one page", async () => {
    // The regression for issue #71 F1. The 40-SKU acceptance fixture and the 3-row fixture above
    // are both smaller than one API page, so neither can catch a surface that reports the page it
    // holds as the merchant's catalog. This store is 1,240 tracked SKUs against a 200-row page:
    // before the fix the footer read "Showing 200 of 200 tracked SKUs" — a confident, wrong
    // statement about a catalog pdpd never counted, which is the fabricated-0% defect in a count.
    vi.unstubAllGlobals();
    const bigStore = Array.from({ length: 1240 }, (_, i) =>
      row({
        pdp_id: `pdp-${i}`,
        sku: `BIG-${String(i).padStart(4, "0")}`,
        deltas: { revenue: moneyDelta("revenue", String(1000 + i), "1000") },
      }),
    );
    server = installMetricsServer({ byWindow: { "30d": bigStore } });
    render(<MetricsTrackerPage storeId={STORE_ID} />);
    await screen.findByText("BIG-0000");

    // The server really did page: pdpd is holding 200 rows, not 1,240.
    expect(server.requestedPages[0]).toEqual({ window: "30d", limit: 200, offset: 0 });
    const body = screen.getAllByRole("rowgroup")[1];
    expect(within(body).getAllByRole("row")).toHaveLength(200);

    // The population it states is the SERVER's count, and the page count is named as a page.
    expect(screen.getByText(copy.FOOTER_PARTIAL(200, 200, 1240))).toBeInTheDocument();
    expect(screen.queryByText(/Showing 200 of 200 tracked SKUs/)).not.toBeInTheDocument();
    expect(screen.getByText(copy.PARTIAL_LOAD_NOTE(200, 1240))).toBeInTheDocument();
  });

  it("does not warn about a partial load when the whole population is on screen", async () => {
    render(<MetricsTrackerPage storeId={STORE_ID} />);
    await screen.findByText("Alpine Daypack 18L");
    expect(screen.getByText(copy.FOOTER_ALL_LOADED(3, 3))).toBeInTheDocument();
    expect(screen.queryByText(/loaded rows/)).not.toBeInTheDocument();
  });

  it("relays the server's 403 as a permission answer, not a broken screen", async () => {
    vi.unstubAllGlobals();
    installMetricsServer({ forbidden: true });
    render(<MetricsTrackerPage storeId={STORE_ID} />);
    expect(await screen.findByText(copy.FORBIDDEN_TITLE)).toBeInTheDocument();
    expect(screen.getByText(copy.FORBIDDEN_BODY)).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
});

// --- the reverse hand-off arrives focused (issue #72) --------------------------------------
//
// "See this page's numbers" in the Version Manager used to call `() => setWorkspace("metrics")`,
// dropping the pdp id, so the merchant landed on the catalog-wide table and had to find the SKU
// again. The tracker already held the `selected` state that opens the detail panel; these tests
// assert the identifier actually reaches it.
describe("the tracker — a hand-off lands on the SKU it named (#72)", () => {
  const PDP_METRICS: PdpMetrics = {
    store_id: STORE_ID,
    pdp_id: "pdp-b",
    sku: "BBB-2",
    title: "Granite Rain Shell",
    url: "https://shop.example/products/BBB-2",
    tracked: true,
    tracked_reason: "pdpd_published",
    tracked_since: "2026-06-01T00:00:00+00:00",
    baseline: {
      captured: true,
      captured_at: "2026-06-01T00:00:00+00:00",
      sku: "BBB-2",
      windows: ["30d"],
    },
    windows: [],
  };

  beforeEach(() => {
    vi.unstubAllGlobals();
    server = installMetricsServer({
      byWindow: { "30d": ROWS_30D },
      pdpMetrics: { "pdp-b": PDP_METRICS },
    });
  });

  it("opens the detail panel on the handed SKU, without a click", async () => {
    render(<MetricsTrackerPage storeId={STORE_ID} focusPdpId="pdp-b" />);

    const panel = await screen.findByRole("complementary", { name: /SKU metrics detail/i });
    await waitFor(() =>
      expect(within(panel).getByRole("heading", { level: 2 })).toHaveTextContent("BBB-2"),
    );
    // That heading can only come from `pdpMetrics["pdp-b"]`, which the mock serves by pdp id —
    // so the identifier reached the network, not just a piece of component state.
    expect(within(panel).getByText("Granite Rain Shell")).toBeInTheDocument();
  });

  it("opens on the table with no panel when nothing was handed over", async () => {
    render(<MetricsTrackerPage storeId={STORE_ID} />);

    await screen.findByText("Alpine Daypack 18L");
    expect(
      screen.queryByRole("complementary", { name: /SKU metrics detail/i }),
    ).not.toBeInTheDocument();
  });
});
