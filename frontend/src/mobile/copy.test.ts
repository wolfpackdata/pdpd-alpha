import { describe, expect, it } from "vitest";

import {
  jobStateCopy,
  MOBILE_SCOPE_FORBIDDEN,
  notificationSummaryCopy,
  revertOutcomeCopy,
  scopeRefusalCopy,
  seatRoleCopy,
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

  it("maps seat-role codes to labels, never echoing the raw token", () => {
    expect(seatRoleCopy("admin")).toBe("Admin");
    expect(seatRoleCopy("regular")).toBe("Member");
    // "Member" shares no substring with the code, so a raw leak is detectable in the DOM sweep.
    expect(seatRoleCopy("regular")).not.toContain("regular");
    // An unknown role still yields a safe, non-code word.
    expect(seatRoleCopy("some_new_role")).not.toContain("some_new_role");
  });

  it("authors the digest summary from measured counts, never the raw kind or a placeholder zero", () => {
    const summary = notificationSummaryCopy("watch_digest", { detections: 3, checked: 12 });
    expect(summary).toBe("3 changes found across 12 checked");
    // Singular is handled, and one detection is not "1 changes".
    expect(notificationSummaryCopy("watch_digest", { detections: 1, checked: 4 })).toContain(
      "1 change found",
    );
    // With no measured `checked`, the clause is dropped rather than rendered as "across 0 checked".
    expect(notificationSummaryCopy("watch_digest", { detections: 2 })).toBe("2 changes found");
    expect(notificationSummaryCopy("watch_digest", { detections: 2 })).not.toContain("checked");
    // An unrecognised kind never renders its raw token.
    expect(notificationSummaryCopy("watch_digest", {})).not.toContain("watch_digest");
    expect(notificationSummaryCopy("mystery_kind", {})).not.toContain("mystery_kind");
  });
});
