import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Omnibox } from "./Omnibox";
import { installEditorServer, PDP_URL } from "../test/editorServer";

describe("Omnibox — paste-to-load, typed search, the plagiarism gate (spec 01 §3)", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("a pasted in-store URL is no-click straight-to-load", async () => {
    installEditorServer();
    const onLoad = vi.fn();
    const user = userEvent.setup();
    render(<Omnibox storeId="store-1" onLoad={onLoad} />);

    await user.click(screen.getByLabelText(/Load a product page/i));
    await user.paste(PDP_URL);

    await waitFor(() => expect(onLoad).toHaveBeenCalledTimes(1));
    expect(onLoad.mock.calls[0]![0].pdp_id).toBe("pdp-1");
  });

  it("a URL on an unconnected store is refused — the plagiarism gate, stated", async () => {
    installEditorServer();
    const onLoad = vi.fn();
    const user = userEvent.setup();
    render(<Omnibox storeId="store-1" onLoad={onLoad} />);

    await user.click(screen.getByLabelText(/Load a product page/i));
    await user.paste("https://someone-elses-store.example.com/products/x");

    expect(await screen.findByText(/proven is yours/i)).toBeInTheDocument();
    expect(onLoad).not.toHaveBeenCalled();
  });

  it("typed text searches the identifier index and loads a picked match", async () => {
    installEditorServer();
    const onLoad = vi.fn();
    const user = userEvent.setup();
    render(<Omnibox storeId="store-1" onLoad={onLoad} />);

    await user.type(screen.getByLabelText(/Load a product page/i), "Nordic");
    const option = await screen.findByRole("option", { name: /Nordic Wool Throw/i });
    await user.click(within(option).getByRole("button"));
    expect(onLoad).toHaveBeenCalledTimes(1);
  });
});
