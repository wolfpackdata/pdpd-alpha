import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { STORE_ID, installMetricsServer, type MetricsServer } from "../test/metricsServer";
import { MetricsVisibilityPanel } from "./MetricsVisibilityPanel";

let server: MetricsServer;

beforeEach(() => {
  vi.unstubAllGlobals();
  server = installMetricsServer({
    seats: [
      { user_id: "u-1", email: "admin@example.com", role: "admin", metrics_visibility: false },
      { user_id: "u-2", email: "rep@example.com", role: "regular", metrics_visibility: false },
    ],
  });
});

describe("the metrics-access grant in team settings", () => {
  it("does not offer a toggle for an admin — role already opens the surface", async () => {
    render(<MetricsVisibilityPanel storeId={STORE_ID} />);
    expect(await screen.findByText("admin@example.com")).toBeInTheDocument();
    expect(screen.getByText("Admins always see metrics.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Metrics access for admin@example.com")).not.toBeInTheDocument();
  });

  it("writes the server-enforced flag when an admin grants a regular member access", async () => {
    const user = userEvent.setup();
    render(<MetricsVisibilityPanel storeId={STORE_ID} />);
    const box = await screen.findByLabelText("Metrics access for rep@example.com");
    expect(box).not.toBeChecked();

    await user.click(box);
    expect(server.visibilityCalls).toEqual([{ userId: "u-2", visible: true }]);
    expect(await screen.findByLabelText("Metrics access for rep@example.com")).toBeChecked();
  });

  it("revokes the grant just as directly", async () => {
    const user = userEvent.setup();
    server.seats[1].metrics_visibility = true;
    render(<MetricsVisibilityPanel storeId={STORE_ID} />);
    const box = await screen.findByLabelText("Metrics access for rep@example.com");
    expect(box).toBeChecked();

    await user.click(box);
    expect(server.visibilityCalls).toEqual([{ userId: "u-2", visible: false }]);
  });
});
