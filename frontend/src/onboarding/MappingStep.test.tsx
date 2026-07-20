import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { MappingStep } from "./MappingStep";
import { installOnboardingServer, STORE_ID } from "../test/onboardingServer";

describe("MappingStep", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("offers discovered fields, maps nothing by default, and gates finish on the Title", async () => {
    installOnboardingServer();
    const onFinish = vi.fn();
    const user = userEvent.setup();
    render(<MappingStep storeId={STORE_ID} csrfToken="csrf-1" onFinish={onFinish} />);

    // Every slot renders; nothing is prefilled (no defaults, ever).
    const titleInput = (await screen.findByLabelText(/title store field/i)) as HTMLInputElement;
    expect(titleInput.value).toBe("");
    expect((screen.getByLabelText(/^description store field$/i) as HTMLInputElement).value).toBe("");

    // Discovered metafields are offered as datalist options (offered, never applied).
    const options = document.querySelectorAll("datalist option");
    const values = Array.from(options).map((o) => (o as HTMLOptionElement).value);
    expect(values).toContain("specs.material");
    expect(values).toContain("custom.long_description");

    // Finish is gated on the required Title mapping.
    expect(screen.getByRole("button", { name: /finish setup/i })).toBeDisabled();

    // Mapping a writable field alone does NOT satisfy the Title requirement.
    await user.type(screen.getByLabelText(/^description store field$/i), "descriptionHtml");
    await user.click(screen.getAllByRole("button", { name: /^map$/i })[1]!); // description row
    await waitFor(() => expect(screen.getByText(/Mapped to/i)).toBeInTheDocument());
    expect(screen.getByRole("button", { name: /finish setup/i })).toBeDisabled();

    // Mapping the Title flips the gate and lets the wizard finish.
    await user.type(titleInput, "title");
    await user.click(screen.getAllByRole("button", { name: /^map$/i })[0]!); // title row
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /finish setup/i })).toBeEnabled(),
    );
    await user.click(screen.getByRole("button", { name: /finish setup/i }));
    expect(onFinish).toHaveBeenCalled();
  });
});
