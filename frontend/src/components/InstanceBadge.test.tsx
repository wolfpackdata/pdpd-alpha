import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { InstanceBadge } from "./InstanceBadge";
import { isTestInstance, instanceAddress } from "../api/health";
import { productionInstance, testInstance } from "../test/fixtures";

describe("badge logic (isTestInstance)", () => {
  it("treats the production-default instance as NOT a test instance", () => {
    expect(isTestInstance(productionInstance)).toBe(false);
  });

  it("treats a non-production-default instance as a test instance", () => {
    expect(isTestInstance(testInstance)).toBe(true);
  });

  it("renders the human-facing host:port address", () => {
    expect(instanceAddress(testInstance)).toBe("127.0.0.1:8777");
  });
});

describe("InstanceBadge rendering", () => {
  it("shows the visible test badge on the test instance", () => {
    render(<InstanceBadge instance={testInstance} />);
    expect(screen.getByText(/test instance/i)).toBeInTheDocument();
    // the address is always shown too (spec 07 §3 / §6 caution)
    expect(screen.getByText("127.0.0.1:8777")).toBeInTheDocument();
  });

  it("does NOT show the test badge on the production instance", () => {
    render(<InstanceBadge instance={productionInstance} />);
    expect(screen.queryByText(/test instance/i)).not.toBeInTheDocument();
    // but the address is still shown on every page
    expect(screen.getByText("127.0.0.1:8776")).toBeInTheDocument();
  });

  it("shows a connecting state before health resolves", () => {
    render(<InstanceBadge instance={null} />);
    expect(screen.getByText(/connecting/i)).toBeInTheDocument();
    expect(screen.queryByText(/test instance/i)).not.toBeInTheDocument();
  });
});
