import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SpendToday } from "./SpendToday";
import { UsageSection } from "./UsageSection";
import { installBulkServer, STORE_ID } from "../test/bulkServer";

// Spec 01 §15 — "today's spend always visible; a Usage section in settings (spend today /
// month-to-date, against which caps, on what)" — and the carried D-022 problem underneath it.
//
// The fixture store has spent $4.00 against a $2.00 limit, because it pre-bought $2.00 of credit
// inside the same window. That pair of numbers is correct and, shown bare, reads as a broken
// product. These tests pin the sentence that makes it legible without pdpd claiming anything it
// did not measure.

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("today's spend is always visible", () => {
  it("shows the measured figure against the limit it is measured against", async () => {
    installBulkServer();
    render(<SpendToday storeId={STORE_ID} />);
    expect(await screen.findByText("$4.00 of $2.00 today")).toBeInTheDocument();
  });

  it("flags that the figure includes bought credit, and routes to the explanation", async () => {
    // **Counterfactual:** drop the badge and the indicator shows "$4.00 of $2.00" with nothing at
    // all accounting for it — the exact reading D-022 warns about. The badge is deliberately not
    // the explanation; it is the signpost to the sentence in Usage.
    installBulkServer();
    render(<SpendToday storeId={STORE_ID} onOpenUsage={vi.fn()} />);
    expect(await screen.findByText(/includes credit you bought/i)).toBeInTheDocument();
  });

  it("says a limit is off rather than showing spend against a number that is not there", async () => {
    installBulkServer({ usageOverrides: { caps_removed: true } });
    render(<SpendToday storeId={STORE_ID} />);
    expect(await screen.findByText("$4.00 spent today — no limit set")).toBeInTheDocument();
  });

  it("renders nothing at all when the read fails — a spend figure is never guessed", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("nope", { status: 500 })),
    );
    const { container } = render(<SpendToday storeId={STORE_ID} />);
    await Promise.resolve();
    expect(container.querySelector(".spend-today")).toBeNull();
  });
});

describe("the Usage section, and the pre-buy sentence (D-022)", () => {
  it("shows spend today and month to date against the limits they are measured against", async () => {
    installBulkServer();
    render(<UsageSection storeId={STORE_ID} />);
    await screen.findByRole("heading", { name: /^usage$/i });
    expect(screen.getByText("Today")).toBeInTheDocument();
    expect(screen.getByText("This month")).toBeInTheDocument();
    expect(screen.getAllByText("$4.00").length).toBeGreaterThan(0);
    expect(screen.getAllByText("$2.00").length).toBeGreaterThan(0);
    expect(screen.getAllByText("$50.00").length).toBeGreaterThan(0);
  });

  it("names the funded portion as its own measured thing", async () => {
    // **Counterfactual:** render only `spent_display` and `cap_display` — the pre-fix shape — and
    // both assertions fail: the surface would show "$4.00 of $2.00" with nothing on screen that
    // explains it, which is the reading that makes pdpd look broken or dishonest.
    installBulkServer();
    render(<UsageSection storeId={STORE_ID} />);
    await screen.findByRole("heading", { name: /^usage$/i });
    expect(screen.getAllByText(/includes credit you bought/i).length).toBe(2);
    expect(
      screen.getAllByText(/\$2\.00 of that is covered by credit you bought today/i).length,
    ).toBe(1);
  });

  it("never implies the pre-buy raised the limit — it says the limit comes back", async () => {
    installBulkServer();
    render(<UsageSection storeId={STORE_ID} />);
    await screen.findByRole("heading", { name: /^usage$/i });
    expect(screen.getByText(/tomorrow the limit is back to your own \$2\.00/i)).toBeVisible();
    expect(screen.getByText(/next month the limit is back to your own \$50\.00/i)).toBeVisible();
    expect(screen.queryByText(/raised your limit/i)).toBeNull();
    expect(screen.queryByText(/your new limit/i)).toBeNull();
  });

  it("says nothing about credit when there is none to explain", async () => {
    installBulkServer({
      usageOverrides: {
        daily: {
          window: "daily",
          cap_micros: 2_000_000,
          cap_display: "$2.00",
          spent_micros: 500_000,
          spent_display: "$0.50",
          funded_micros: 0,
          funded_display: "$0.00",
          headroom_micros: 1_500_000,
        },
        monthly: {
          window: "monthly",
          cap_micros: 50_000_000,
          cap_display: "$50.00",
          spent_micros: 500_000,
          spent_display: "$0.50",
          funded_micros: 0,
          funded_display: "$0.00",
          headroom_micros: 49_500_000,
        },
      },
    });
    render(<UsageSection storeId={STORE_ID} />);
    await screen.findByRole("heading", { name: /^usage$/i });
    expect(screen.queryByText(/includes credit you bought/i)).toBeNull();
    expect(screen.getByText(/\$0\.50 spent today, against your \$2\.00 limit\./)).toBeVisible();
  });

  it("states what pdpd charges for, and that hand publishes and skipped pages do not", async () => {
    installBulkServer();
    render(<UsageSection storeId={STORE_ID} />);
    await screen.findByRole("heading", { name: /^usage$/i });
    expect(screen.getByText(/published for you in a bulk run/i)).toBeVisible();
    expect(screen.getByText(/spot-check cost nothing/i)).toBeVisible();
  });

  it("says a removed limit was a deliberate act rather than showing a missing number", async () => {
    installBulkServer({ usageOverrides: { caps_removed: true, pages_affordable: null } });
    render(<UsageSection storeId={STORE_ID} />);
    await screen.findByText(/your spending limit is switched off/i);
    expect(screen.getByText(/turned it off deliberately/i)).toBeVisible();
    // No invented "pages you can still afford" when there is no limit to measure against.
    expect(screen.queryByText(/enough for about/i)).toBeNull();
  });
});
