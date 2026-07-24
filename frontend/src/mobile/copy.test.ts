import { describe, expect, it } from "vitest";

import {
  jobStateCopy,
  MOBILE_SCOPE_FORBIDDEN,
  revertOutcomeCopy,
  scopeRefusalCopy,
  trackedReasonCopy,
} from "./copy";

// D-023: the server sends codes, the client authors the sentences. These pin that the client owns
// the words — and that the words the merchant reads are never the server's machine-readable code.

describe("mobile copy (D-023)", () => {
  it("keeps the scope-refusal code and the sentence distinct", () => {
    expect(MOBILE_SCOPE_FORBIDDEN).toBe("mobile_scope_forbidden");
    const sentence = scopeRefusalCopy();
    expect(sentence).not.toContain(MOBILE_SCOPE_FORBIDDEN);
    expect(sentence.toLowerCase()).toContain("desktop");
  });

  it("authors a distinct sentence for each revert outcome code", () => {
    // A successful revert says so; a blocked one explains the live page is unchanged — and neither
    // renders the raw status code to the merchant.
    expect(revertOutcomeCopy("published").toLowerCase()).toContain("revert");
    expect(revertOutcomeCopy("published")).not.toContain("published");
    expect(revertOutcomeCopy("judge_blocked")).not.toContain("judge_blocked");
    expect(revertOutcomeCopy("your_page_changed").toLowerCase()).toContain("changed");
    // An unknown code still yields a safe, non-code sentence.
    expect(revertOutcomeCopy("weird_new_code")).not.toContain("weird_new_code");
  });

  it("maps tracked-reason codes (R8) to human phrases", () => {
    expect(trackedReasonCopy("sold_window")).not.toContain("sold_window");
    expect(trackedReasonCopy("pdpd_published").toLowerCase()).toContain("pdpd");
  });

  it("maps job-state codes to labels", () => {
    expect(jobStateCopy("succeeded")).toBe("Done");
    expect(jobStateCopy("running")).toBe("Running");
  });
});
