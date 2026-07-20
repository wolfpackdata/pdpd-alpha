import { describe, expect, it } from "vitest";

import * as copy from "./copy";

/**
 * The Version Manager's copy, checked mechanically (design 01 §4).
 *
 * This surface is the likeliest place in the product for version-control vocabulary to leak onto
 * a merchant's screen — the thing underneath genuinely *is* an append-only content-addressed
 * store, and its words are right there in the developer's head. So the rule is a test, not a
 * review note.
 */
describe("version manager copy — merchant-native vocabulary (design 01 §4)", () => {
  const strings = Object.entries(copy).filter(
    (entry): entry is [string, string] => typeof entry[1] === "string",
  );

  it("exports strings to check", () => {
    expect(strings.length).toBeGreaterThan(20);
  });

  it.each(strings)("%s carries no dev/AI jargon", (_name, text) => {
    expect(copy.findJargon(text)).toEqual([]);
  });

  it("the generated strings are checked too, not just the constants", () => {
    expect(copy.findJargon(copy.versionLabel("baseline", "pdpd_push"))).toEqual([]);
    expect(copy.findJargon(copy.versionLabel("published", "revert_of"))).toEqual([]);
    expect(copy.findJargon(copy.versionLabel("published", "verified_paste"))).toEqual([]);
    expect(copy.findJargon(copy.versionLabel("draft", "pdpd_push"))).toEqual([]);
    expect(copy.findJargon(copy.bulkRunLabel("0f3c1a22-dead-beef"))).toEqual([]);
    expect(copy.findJargon(copy.revertRunConfirmBody(12))).toEqual([]);
    expect(copy.findJargon(copy.revertRunDoneBody({ reverted: 10, failed: 2 }))).toEqual([]);
  });

  it("bad news leads with the state of the store, not the failure (design 01 §6)", () => {
    expect(copy.REVERT_BLOCKED_TITLE).toMatch(/^Your live page is untouched/);
    expect(copy.REVERT_FAILED_TITLE).toMatch(/^Your live site is untouched/);
    expect(copy.PAGE_CHANGED_BODY).toMatch(/Nothing has been changed/);
  });

  it("never implies a revert erases anything — history is append-only", () => {
    expect(copy.REVERT_CONFIRM_BODY).toMatch(/nothing in the list is removed/i);
    expect(copy.REVERT_SUCCESS_BODY).toMatch(/nothing was deleted/i);
    expect(copy.PAGE_SUBTITLE).toMatch(/adds it to the top/i);
  });

  it("states the two guarantees a revert carries: no credits, and media stays", () => {
    expect(copy.REVERT_CONFIRM_BODY).toMatch(/costs no credits/i);
    expect(copy.REVERT_CONFIRM_BODY).toMatch(/images or video pdpd added stay/i);
    expect(copy.revertRunConfirmBody(3)).toMatch(/costs no credits/i);
  });

  it("the baseline is described as the merchant's own page, not as a version-control term", () => {
    expect(copy.BASELINE_LABEL).toMatch(/before pdpd/i);
    expect(copy.versionLabel("baseline", "pdpd_push")).toBe(copy.BASELINE_LABEL);
  });

  it("the batch label speaks of a batch, never of a run id the merchant cannot use", () => {
    expect(copy.bulkRunLabel("abcdef01-2345-6789")).toMatch(/^Part of a batch/);
  });

  it("the empty state invites rather than dead-ends (design 04 §D)", () => {
    expect(copy.EMPTY_TITLE).toMatch(/hasn't changed anything on this store yet/i);
    expect(copy.EMPTY_CTA).toMatch(/editor/i);
  });

  it("the batch progress reports what settled, not a raw job state", () => {
    expect(copy.revertRunProgress({ pages: 5, reverted: 2, already_reverted: 1, failed: 0 })).toBe(
      "3 of 5 pages put back",
    );
    expect(copy.revertRunDoneBody({ reverted: 5, failed: 0 })).toMatch(/Every page/);
    expect(copy.revertRunDoneBody({ reverted: 3, failed: 1 })).toMatch(/1 page needs your/);
  });

  it("formats stamps for a merchant, never as an ISO string", () => {
    expect(copy.formatStamp("2026-07-19T15:04:05Z")).not.toContain("T");
    // An unparseable stamp is passed through rather than rendered as "Invalid Date".
    expect(copy.formatStamp("not-a-date")).toBe("not-a-date");
    expect(copy.formatDay("not-a-date")).toBe("not-a-date");
  });
});
