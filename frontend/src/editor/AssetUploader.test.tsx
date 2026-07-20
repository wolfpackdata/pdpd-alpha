import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { AssetUploader } from "./AssetUploader";
import { installEditorServer } from "../test/editorServer";

describe("AssetUploader — additive media, video refusal, placement prompt (spec 01 §5)", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("refuses a video file and points to the YouTube alternative — no placement prompt", async () => {
    installEditorServer();
    const user = userEvent.setup();
    render(<AssetUploader storeId="store-1" pdpId="pdp-1" csrfToken="csrf-1" />);

    const video = new File(["x"], "promo.mp4", { type: "video/mp4" });
    await user.upload(screen.getByLabelText(/Upload an image or file/i), video);

    expect(screen.getByText(/doesn't take video files/i)).toBeInTheDocument();
    expect(screen.getByText(/YouTube link/i)).toBeInTheDocument();
    // A refused file never reaches the placement prompt.
    expect(screen.queryByRole("group", { name: /where should this go/i })).not.toBeInTheDocument();
  });

  it("an image asks the placement question, then adds it additively to the page", async () => {
    installEditorServer();
    const user = userEvent.setup();
    render(<AssetUploader storeId="store-1" pdpId="pdp-1" csrfToken="csrf-1" />);

    const photo = new File(["x"], "photo.png", { type: "image/png" });
    await user.upload(screen.getByLabelText(/Upload an image or file/i), photo);

    // The conversational placement prompt — and it states the primary image is untouched.
    const prompt = await screen.findByRole("group", { name: /where should this go/i });
    expect(prompt).toHaveTextContent(/main image stays exactly where it is/i);

    await user.click(screen.getByRole("button", { name: /add it to this page/i }));
    await waitFor(() => expect(screen.getByText(/Media added to this page/i)).toBeInTheDocument());
  });

  it("adds a YouTube link through the placement prompt", async () => {
    installEditorServer();
    const user = userEvent.setup();
    render(<AssetUploader storeId="store-1" pdpId="pdp-1" csrfToken="csrf-1" />);

    await user.type(screen.getByLabelText(/YouTube link/i), "https://youtube.com/watch?v=abc");
    await user.click(screen.getByRole("button", { name: /add video link/i }));

    await screen.findByRole("group", { name: /where should this go/i });
    await user.click(screen.getByRole("button", { name: /store it for later/i }));
    await waitFor(() =>
      expect(screen.getByText(/Video link added — stored for later/i)).toBeInTheDocument(),
    );
  });
});
