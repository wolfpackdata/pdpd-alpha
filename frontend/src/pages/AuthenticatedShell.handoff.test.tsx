import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { AuthenticatedShell } from "./AuthenticatedShell";
import { installOnboardingServer } from "../test/onboardingServer";
import { testInstance } from "../test/fixtures";

// The shell is the only place that sees both the tracker and the Version Manager, so it is the
// only place a cross-milestone identifier can be lost — and it was: `openVersionManager` threw
// away its `pdpId` and carried the version id as a React `key`, and `onOpenMetrics` was wired as
// `() => setWorkspace("metrics")` (issue #72).
//
// Both surfaces are stubbed here on purpose. What is under test is the *wiring* — that the shell
// hands each page the identifier it was given — and a stub renders that as a fact a test can read,
// instead of inferring it from a rendered table three components deep. The pages' own tests
// (`VersionManagerPage.test.tsx`, `MetricsTrackerPage.test.tsx`) cover what they do with it.

let versionFocusSeen: unknown = "unset";
let metricsFocusSeen: unknown = "unset";

vi.mock("../versions/VersionManagerPage", () => ({
  VersionManagerPage: (props: {
    focus?: { pdpId: string; versionId?: string | null } | null;
    onOpenMetrics?: (pdpId: string) => void;
  }) => {
    versionFocusSeen = props.focus ?? null;
    return (
      <div data-testid="vm-stub">
        <span data-testid="vm-focus">{JSON.stringify(props.focus ?? null)}</span>
        <button type="button" onClick={() => props.onOpenMetrics?.("pdp-77")}>
          stub: see this page&apos;s numbers
        </button>
      </div>
    );
  },
}));

vi.mock("../metrics/MetricsTrackerPage", () => ({
  MetricsTrackerPage: (props: {
    focusPdpId?: string | null;
    onOpenVersionManager?: (pdpId: string, versionId?: string) => void;
  }) => {
    metricsFocusSeen = props.focusPdpId ?? null;
    return (
      <div data-testid="mt-stub">
        <span data-testid="mt-focus">{JSON.stringify(props.focusPdpId ?? null)}</span>
        <button type="button" onClick={() => props.onOpenVersionManager?.("pdp-42", "ver-9")}>
          stub: open in Version Manager
        </button>
      </div>
    );
  },
}));

describe("AuthenticatedShell — hand-offs carry their identifier (#72)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    versionFocusSeen = "unset";
    metricsFocusSeen = "unset";
    installOnboardingServer({
      initialStores: [
        { store_id: "store-1", name: "Fixture Auto Parts", platform: "shopify", role: "admin" },
      ],
    });
  });
  afterEach(() => vi.restoreAllMocks());

  async function workspace() {
    const user = userEvent.setup();
    render(<AuthenticatedShell instance={testInstance} />);
    await screen.findByRole("navigation", { name: /workspace/i });
    return user;
  }

  it("carries BOTH the pdp id and the version id into the Version Manager", async () => {
    const user = await workspace();

    await user.click(screen.getByRole("button", { name: /^metrics$/i }));
    await user.click(await screen.findByRole("button", { name: /open in Version Manager/i }));

    await screen.findByTestId("vm-stub");
    expect(versionFocusSeen).toEqual({ pdpId: "pdp-42", versionId: "ver-9" });
    expect(screen.getByTestId("vm-focus")).toHaveTextContent(
      JSON.stringify({ pdpId: "pdp-42", versionId: "ver-9" }),
    );
  });

  it("carries the pdp id into the metrics tracker", async () => {
    const user = await workspace();

    await user.click(screen.getByRole("button", { name: /version history/i }));
    await user.click(await screen.findByRole("button", { name: /see this page's numbers/i }));

    await screen.findByTestId("mt-stub");
    expect(metricsFocusSeen).toBe("pdp-77");
    expect(screen.getByTestId("mt-focus")).toHaveTextContent('"pdp-77"');
  });

  it("plain tab navigation hands over no focus at all", async () => {
    const user = await workspace();

    await user.click(screen.getByRole("button", { name: /version history/i }));
    await screen.findByTestId("vm-stub");
    expect(versionFocusSeen).toBeNull();

    await user.click(screen.getByRole("button", { name: /^metrics$/i }));
    await screen.findByTestId("mt-stub");
    expect(metricsFocusSeen).toBeNull();
  });

  // Focus is a one-shot instruction, not a setting. Held, it re-applies on every later visit —
  // the shell renders one workspace at a time, so each visit is a fresh mount that would re-open
  // a page the merchant never asked for, on a version that is by then stale and not live.
  it("a hand-off's focus does not survive plain tab navigation afterwards", async () => {
    const user = await workspace();

    await user.click(screen.getByRole("button", { name: /^metrics$/i }));
    await user.click(await screen.findByRole("button", { name: /open in Version Manager/i }));
    await screen.findByTestId("vm-stub");
    expect(versionFocusSeen).toEqual({ pdpId: "pdp-42", versionId: "ver-9" });

    await user.click(screen.getByRole("button", { name: /^editor$/i }));
    await user.click(screen.getByRole("button", { name: /version history/i }));

    await screen.findByTestId("vm-stub");
    expect(versionFocusSeen).toBeNull();
    expect(screen.getByTestId("vm-focus")).toHaveTextContent("null");
  });

  it("the metrics focus likewise does not survive plain tab navigation", async () => {
    const user = await workspace();

    await user.click(screen.getByRole("button", { name: /version history/i }));
    await user.click(await screen.findByRole("button", { name: /see this page's numbers/i }));
    await screen.findByTestId("mt-stub");
    expect(metricsFocusSeen).toBe("pdp-77");

    await user.click(screen.getByRole("button", { name: /^editor$/i }));
    await user.click(screen.getByRole("button", { name: /^metrics$/i }));

    await screen.findByTestId("mt-stub");
    expect(metricsFocusSeen).toBeNull();
    expect(screen.getByTestId("mt-focus")).toHaveTextContent("null");
  });
});
