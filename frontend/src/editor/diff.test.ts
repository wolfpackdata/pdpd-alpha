import { describe, expect, it } from "vitest";

import { isUnchanged, textDiff, visibleText } from "./diff";

describe("text diff (design 03 §6 — a conversation artifact)", () => {
  it("strips markup to the reading text", () => {
    expect(visibleText('<p class="prose">Nordic <a href="#">throw</a>.</p>')).toBe("Nordic throw.");
  });

  it("marks added and removed words, keeping the shared run", () => {
    const before = "<p>Nordic wool throw — warm and honest.</p>";
    const after = "<p>Nordic wool throw — warm, heavy, honest. Built to last.</p>";
    const segs = textDiff(before, after);
    const added = segs
      .filter((s) => s.op === "add")
      .map((s) => s.text)
      .join("");
    const removed = segs
      .filter((s) => s.op === "remove")
      .map((s) => s.text)
      .join("");
    expect(added).toMatch(/heavy/);
    expect(added).toMatch(/Built to last/);
    expect(removed).toMatch(/and/);
    // The unchanged opening survives as a shared segment.
    expect(segs.some((s) => s.op === "same" && /Nordic wool throw/.test(s.text))).toBe(true);
  });

  it("reports no change when only the markup differs, not the text", () => {
    expect(isUnchanged('<p class="a">Same words.</p>', "<div>Same words.</div>")).toBe(true);
    expect(textDiff("<p>Same words.</p>", "<div>Same words.</div>").every((s) => s.op === "same")).toBe(
      true,
    );
  });
});
