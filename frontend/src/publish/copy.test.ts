import { describe, expect, it } from "vitest";

import * as copy from "./copy";

/**
 * Design 01 §4 as a test rather than a review note: every string the publish surfaces can put on
 * a merchant's screen is checked for dev/AI jargon. The rule is easy to state and easy to
 * violate — a helpful-sounding "we'll deploy this for you" reads fine to whoever writes it — so
 * it is enforced mechanically.
 */
describe("publish copy — merchant-native vocabulary (design 01 §4)", () => {
  const strings = Object.entries(copy).filter(
    (entry): entry is [string, string] => typeof entry[1] === "string",
  );

  it("exports strings to check", () => {
    expect(strings.length).toBeGreaterThan(10);
  });

  it.each(strings)("%s carries no dev/AI jargon", (_name, text) => {
    expect(copy.findJargon(text)).toEqual([]);
  });

  it("findJargon catches the terms it is meant to catch", () => {
    expect(copy.findJargon("we'll deploy this")).toEqual(["deploy"]);
    expect(copy.findJargon("the judge blocked your commit")).toEqual(["judge", "commit"]);
    expect(copy.findJargon("Publish to my store")).toEqual([]);
  });

  it("bad news leads with the state of the store, not the failure (design 01 §6)", () => {
    expect(copy.YOUR_PAGE_CHANGED_BODY).toMatch(/Nothing has been published/);
    expect(copy.FREE_KEEP_WORKING_HINT).toMatch(/Nothing has been recorded/);
  });

  it("the override phrase is a full phrase, typed exactly — never a checkbox", () => {
    expect(copy.OVERRIDE_PHRASE).toBe("PUBLISH ANYWAY");
    expect(copy.OVERRIDE_PROMPT).toContain(copy.OVERRIDE_PHRASE);
    expect(copy.OVERRIDE_PROMPT).toMatch(/this one product only/i);
  });
});
