import { describe, expect, it, vi } from "vitest";

import { openVersionPreview, versionPreviewDocument } from "./versionPreview";

const LIVE_META = {
  label: "Published by pdpd",
  when: "Jul 14, 2026, 3:42 PM",
  isLive: true,
  productTitle: "Nordic wool throw",
};
const OLD_META = { ...LIVE_META, label: "Before pdpd (original)", isLive: false };

describe("the version preview document", () => {
  it("renders the version's own markup in the merchant's own CSS", () => {
    const doc = versionPreviewDocument("<p>The original wording.</p>", ".pdp{color:red}", OLD_META);
    expect(doc).toContain("<p>The original wording.</p>");
    expect(doc).toContain("<style>.pdp{color:red}</style>");
  });

  it("says plainly that an older version is NOT what the store is showing", () => {
    const doc = versionPreviewDocument("<p>old</p>", "", OLD_META);
    expect(doc).toContain("NOT what your store is showing right now");
    expect(doc).toContain("Before pdpd (original)");
  });

  it("says the live version IS the live page, without the warning", () => {
    const doc = versionPreviewDocument("<p>now</p>", "", LIVE_META);
    expect(doc).toContain("This is what is on your store right now.");
    expect(doc).not.toContain("NOT what your store is showing");
  });

  it("escapes the chrome it writes, so a product title can never inject markup", () => {
    const doc = versionPreviewDocument("<p>body</p>", "", {
      ...OLD_META,
      productTitle: '<script>alert("x")</script>',
    });
    expect(doc).not.toContain("<script>alert");
    expect(doc).toContain("&lt;script&gt;");
    // The merchant's own body markup is still rendered as markup — that is the whole point.
    expect(doc).toContain("<p>body</p>");
  });

  it("emits the merchant stylesheet after pdpd's banner styles so theirs wins", () => {
    const doc = versionPreviewDocument("<p>b</p>", ".x{color:blue}", OLD_META);
    expect(doc.indexOf("#pdpd-preview-banner")).toBeLessThan(doc.indexOf(".x{color:blue}"));
  });
});

describe("opening the preview tab", () => {
  it("writes the document into a new tab", () => {
    const write = vi.fn();
    const close = vi.fn();
    const open = vi.fn(() => ({ document: { write, close } })) as unknown as typeof window.open;

    expect(openVersionPreview("<p>old</p>", ".x{}", OLD_META, open)).toBe(true);
    expect(write).toHaveBeenCalledOnce();
    expect(write.mock.calls[0][0]).toContain("<p>old</p>");
    expect(close).toHaveBeenCalledOnce();
  });

  it("reports a blocked pop-up instead of failing silently", () => {
    const open = vi.fn(() => null) as unknown as typeof window.open;
    expect(openVersionPreview("<p>old</p>", "", OLD_META, open)).toBe(false);
  });
});
