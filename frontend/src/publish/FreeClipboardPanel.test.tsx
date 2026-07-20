import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { FreeClipboardPanel } from "./FreeClipboardPanel";
import {
  CLEAN_BODY,
  HARD_FAIL_REPORT,
  PDP_ID,
  STORE_ID,
  checkResult,
  installPublishServer,
} from "../test/publishServer";

describe("FreeClipboardPanel — the free path (spec 01 §8b, design 04 §B5)", () => {
  // Note the ordering inside each test: `userEvent.setup()` installs its own
  // `navigator.clipboard` stub, so the server's clipboard stub has to go in after it.
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.unstubAllGlobals());

  it("copies the platform-format package and greys the preview with the two buttons", async () => {
    const user = userEvent.setup();
    const server = installPublishServer();
    const greyed: boolean[] = [];
    render(
      <FreeClipboardPanel
        storeId={STORE_ID}
        pdpId={PDP_ID}
        csrfToken="csrf-1"
        onGreyedChange={(v) => greyed.push(v)}
      />,
    );

    await user.click(screen.getByRole("button", { name: /copy my description/i }));

    // The HTML source went to the clipboard — not the rendered rich text.
    await waitFor(() => expect(server.clipboardText).toBe(CLEAN_BODY));
    // The ruled greyed-preview copy and its two buttons.
    expect(
      await screen.findByText(/Description copied to clipboard, ready to paste into your admin/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/Upgrade to a paid subscription/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /keep working on this option/i })).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /i pasted and launched, now check/i }),
    ).toBeInTheDocument();
    // The preview greys out while the hand-off is up.
    expect(greyed).toEqual([true]);
    // Platform-specific paste instructions came along with it.
    expect(screen.getByText(/Shopify admin/i)).toBeInTheDocument();
  });

  it("shows the safety-check findings BEFORE the copy, as a warning that never blocks", async () => {
    const user = userEvent.setup();
    installPublishServer({ freeReport: HARD_FAIL_REPORT });
    render(<FreeClipboardPanel storeId={STORE_ID} pdpId={PDP_ID} csrfToken="csrf-1" />);

    await user.click(screen.getByRole("button", { name: /copy my description/i }));

    // The business consequence is named...
    expect(await screen.findByText(/Judge\.me reviews widget/i)).toBeInTheDocument();
    // ...framed as something to weigh before pasting, not as a block...
    expect(screen.getByText(/before you paste/i)).toBeInTheDocument();
    expect(screen.queryByText(/pdpd won't publish a page/i)).not.toBeInTheDocument();
    // ...and the copy went out anyway: pdpd can't refuse a publish it isn't performing.
    expect(screen.getByRole("button", { name: /i pasted and launched, now check/i })).toBeInTheDocument();
  });

  it("keep working un-greys the preview and records nothing", async () => {
    installPublishServer();
    const greyed: boolean[] = [];
    const user = userEvent.setup();
    render(
      <FreeClipboardPanel
        storeId={STORE_ID}
        pdpId={PDP_ID}
        csrfToken="csrf-1"
        onGreyedChange={(v) => greyed.push(v)}
      />,
    );

    await user.click(screen.getByRole("button", { name: /copy my description/i }));
    await screen.findByRole("button", { name: /keep working on this option/i });
    await user.click(screen.getByRole("button", { name: /keep working on this option/i }));

    expect(greyed).toEqual([true, false]);
    expect(screen.getByRole("button", { name: /copy my description/i })).toBeInTheDocument();
  });

  it('"now check" verifying the paste reports the version and starts tracking', async () => {
    installPublishServer();
    const verified: string[] = [];
    const user = userEvent.setup();
    render(
      <FreeClipboardPanel
        storeId={STORE_ID}
        pdpId={PDP_ID}
        csrfToken="csrf-1"
        onVerified={(r) => verified.push(r.version_id ?? "")}
      />,
    );

    await user.click(screen.getByRole("button", { name: /copy my description/i }));
    await user.click(await screen.findByRole("button", { name: /i pasted and launched, now check/i }));

    expect(await screen.findByText(/Found it — your live page is showing/i)).toBeInTheDocument();
    expect(screen.getByText(/tracking starts from now/i)).toBeInTheDocument();
    expect(verified).toEqual(["version-2"]);
  });

  it("a repeat check reads as settled, not as an alert with a retry button", async () => {
    // The server records nothing on a second check, so the panel must not present it as a
    // failure to try again — `settled` is the branch, not `verified`.
    const user = userEvent.setup();
    const verified: string[] = [];
    installPublishServer({
      checkOutcomes: [
        checkResult({
          status: "already_published",
          verified: false,
          version_id: null,
          diff_ref: null,
          message:
            "This description is already recorded as your page's current published version — " +
            "pdpd checked it before, so there's nothing new to record.",
        }),
      ],
    });
    render(
      <FreeClipboardPanel
        storeId={STORE_ID}
        pdpId={PDP_ID}
        csrfToken="csrf-1"
        onVerified={(r) => verified.push(r.version_id ?? "")}
      />,
    );

    await user.click(screen.getByRole("button", { name: /copy my description/i }));
    await user.click(await screen.findByRole("button", { name: /i pasted and launched, now check/i }));

    expect(await screen.findByText(/already recorded/i)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /i pasted and launched, now check/i }),
    ).not.toBeInTheDocument();
    // ...but the way back to editing survives: settled removes the retry, never the exit.
    expect(screen.getByRole("button", { name: /keep working on this option/i })).toBeInTheDocument();
    expect(verified).toEqual([]); // nothing new was recorded, so nothing to react to
  });

  it("an unchanged version tells the merchant to change something and leaves them able to", async () => {
    // `already_published` against a live *baseline* — a version never published — says "change
    // something first, then copy it across". Hiding every button on the settled branch removed
    // the only control that un-greys the preview, so the panel gave an instruction and then took
    // away the means to follow it: a dead end that needed a page reload to escape.
    const user = userEvent.setup();
    installPublishServer({
      checkOutcomes: [
        checkResult({
          status: "already_published",
          verified: false,
          version_id: null,
          diff_ref: null,
          message:
            "This is already the description pdpd has on file for your live page, so there's " +
            "nothing new to record. Change something first, then copy it across.",
        }),
      ],
    });
    const greyed: boolean[] = [];
    render(
      <FreeClipboardPanel
        storeId={STORE_ID}
        pdpId={PDP_ID}
        csrfToken="csrf-1"
        onGreyedChange={(g) => greyed.push(g)}
      />,
    );

    await user.click(screen.getByRole("button", { name: /copy my description/i }));
    await user.click(await screen.findByRole("button", { name: /i pasted and launched, now check/i }));
    expect(await screen.findByText(/change something first/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /keep working on this option/i }));

    expect(greyed.at(-1)).toBe(false); // the preview is editable again
    expect(screen.getByRole("button", { name: /copy my description/i })).toBeInTheDocument();
  });

  it("a paste that didn't land fails honestly and offers another go", async () => {
    const user = userEvent.setup();
    installPublishServer({
      checkOutcomes: [
        checkResult({
          status: "not_found_on_page",
          verified: false,
          version_id: null,
          diff_ref: null,
          message:
            "pdpd read your live page and couldn't find the new description on it. Nothing has " +
            "been recorded — this option is still saved here, unpublished.",
        }),
      ],
    });
    render(<FreeClipboardPanel storeId={STORE_ID} pdpId={PDP_ID} csrfToken="csrf-1" />);

    await user.click(screen.getByRole("button", { name: /copy my description/i }));
    await user.click(await screen.findByRole("button", { name: /i pasted and launched, now check/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/couldn't find the new description/i);
    expect(alert).toHaveTextContent(/Nothing has been recorded/i);
    // It offers a retry rather than dead-ending.
    expect(screen.getByRole("button", { name: /i pasted and launched, now check/i })).toBeInTheDocument();
  });

  it("a page pdpd can't read says so — never dressed up as a failed paste", async () => {
    const user = userEvent.setup();
    installPublishServer({
      checkOutcomes: [
        checkResult({
          status: "cannot_verify",
          verified: false,
          version_id: null,
          diff_ref: null,
          message:
            "We can't verify this page. Its content is rendered in the browser, so pdpd can't " +
            "read what your customers actually see. Your paste may well have worked.",
        }),
      ],
    });
    render(<FreeClipboardPanel storeId={STORE_ID} pdpId={PDP_ID} csrfToken="csrf-1" />);

    await user.click(screen.getByRole("button", { name: /copy my description/i }));
    await user.click(await screen.findByRole("button", { name: /i pasted and launched, now check/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/can't verify this page/i);
    expect(alert).toHaveTextContent(/may well have worked/i);
    expect(alert).not.toHaveTextContent(/couldn't find/i);
  });

  it("a blocked clipboard falls back to text the merchant can copy by hand", async () => {
    const user = userEvent.setup();
    installPublishServer({ clipboardBlocked: true });
    render(<FreeClipboardPanel storeId={STORE_ID} pdpId={PDP_ID} csrfToken="csrf-1" />);

    await user.click(screen.getByRole("button", { name: /copy my description/i }));

    expect(await screen.findByText(/copy it yourself/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/your description/i)).toHaveValue(CLEAN_BODY);
  });
});
