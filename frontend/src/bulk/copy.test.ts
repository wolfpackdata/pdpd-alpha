import { describe, expect, it } from "vitest";

import * as copy from "./copy";
import type { CapWindow } from "../api/bulk";

// The copy rules of spec 01 §12, as tests. On this surface the wording *is* the feature, so the
// rules that keep it honest are pinned here rather than left to review.

/** Every exported string on the module, and the output of every exported string-returning fn. */
function everySentence(): string[] {
  const out: string[] = [];
  for (const [name, value] of Object.entries(copy)) {
    // The vocabulary list is the rule, not an example of it — it necessarily contains the words
    // it bans, so it is the one export exempt from the check.
    if (name === "FORBIDDEN_WORDS" || name === "forbiddenWordsIn") continue;
    if (typeof value === "string") out.push(value);
    else if (Array.isArray(value)) out.push(...value.filter((v) => typeof v === "string"));
    else if (value && typeof value === "object") {
      out.push(...Object.values(value).filter((v): v is string => typeof v === "string"));
    }
  }
  // The sentence-producing functions, exercised across the branches that change what they say.
  const window: CapWindow = {
    window: "daily",
    cap_micros: 2_000_000,
    cap_display: "$2.00",
    spent_micros: 4_000_000,
    spent_display: "$4.00",
    funded_micros: 2_000_000,
    funded_display: "$2.00",
    headroom_micros: 0,
  };
  out.push(
    copy.spendAgainstLimit(window),
    copy.spendAgainstLimit({ ...window, funded_micros: 0, spent_micros: 100_000 }),
    copy.spendAgainstLimit({ ...window, window: "monthly" }),
    copy.qualityLine(0.98, 200),
    copy.qualityLine(null, 0),
    copy.SAMPLE_BODY(25, 480),
    copy.SAMPLE_STRATA_ABSENT(["one of your best sellers"]),
    copy.REVIEW_COUNT(3),
    copy.BLOCKED_INTRO(2),
    copy.BREACH_BODY("daily", 200),
    copy.FORECAST_AT_MOST("$4.79", 479),
    copy.FORECAST_ALREADY_DONE(12),
    copy.MATCHED_PAGES(480, "2026-07-20T10:00:00Z"),
    copy.MATCHED_PAGES(480, null),
    copy.PAGES_AFFORDABLE(200),
    copy.USAGE_BALANCE("$0.50"),
    copy.EVIDENCE_DONE("2026-07-20T11:00:00Z"),
    copy.COVERAGE("tag", 12, 480),
    copy.SCOPE_GREW(480, 512, 32),
    copy.blockedReason("scope_grew", { snapshot_size: 480, size: 512, added: 32 }),
    copy.blockedReason("scope_grew", null),
    copy.blockedReason("a_refusal_this_build_has_never_heard_of"),
    copy.bucketConfidence({
      id: "b",
      derivation: "tag",
      value: "brakes",
      user_order: 0,
      size: 4,
      uncertainty: null,
      state: "pending",
    }),
  );
  return out;
}

describe("the bulk surface speaks merchant, not pdpd", () => {
  it("never uses a word from pdpd's own machinery, or a coverage claim", () => {
    // **Counterfactual:** put "the judge escalated 2% of pages" into any exported string — or
    // rename `COL_SKIPPED` to "Bucketed" — and this fails, naming the export's own words back.
    const offenders = everySentence()
      .map((sentence) => [sentence, copy.forbiddenWordsIn(sentence)] as const)
      .filter(([, words]) => words.length > 0);
    expect(offenders).toEqual([]);
  });

  it("presents the spot-check as a sample and never as coverage", () => {
    const said = [copy.SAMPLE_TITLE, copy.SAMPLE_BODY(25, 480), copy.SAMPLE_NOT_A_GUARANTEE]
      .join(" ")
      .toLowerCase();
    expect(said).toContain("sample");
    // The claim §12.8 forbids, in the shapes it would actually be written in.
    for (const claim of ["every page", "all pages", "we checked", "verified", "guarantee"]) {
      expect(said).not.toContain(claim);
    }
    // And it states outright what it does NOT tell the merchant.
    expect(copy.SAMPLE_NOT_A_GUARANTEE.toLowerCase()).toContain("does not");
  });
});

describe("the server's refusals, said in the merchant's words", () => {
  /**
   * Every refusal code the bulk API can send, from the server's own constants:
   * `bulk_evidence.EVIDENCE_MISSING`/`_NO_LIVE_VERSION`/`_CHANGED`/`RUN_NOT_RUNNABLE` and
   * `bulk_setup.SELECTION_UNRESOLVABLE`/`SCOPE_GREW`/`PLAN_COVERS_UNAPPROVED`/`PLAN_STALE`/
   * `PLAN_ABSENT`/`CHECKED_PAGE_OUT_OF_SCOPE`, plus `bulk_buckets.BucketPlanLocked.code` and
   * `bulk_progress.RunControlError.code`.
   */
  const CODES = [
    "evidence_missing",
    "evidence_no_live_version",
    "evidence_changed",
    "run_not_runnable",
    "selection_unresolvable",
    "scope_grew",
    "plan_covers_unapproved_pages",
    "plan_stale",
    "plan_absent",
    "checked_page_out_of_scope",
    "plan_locked",
    "run_control_not_applicable",
  ];

  it("has a sentence of its own for every gate the server can refuse with", () => {
    // **Counterfactual:** drop one of these from `BLOCKED_REASONS` and the merchant meets
    // `BLOCKED_UNKNOWN` on a refusal pdpd knows perfectly well how to explain.
    for (const code of CODES) {
      const said = copy.blockedReason(code, { snapshot_size: 480, size: 512, added: 32 });
      expect(said, code).not.toBe(copy.BLOCKED_UNKNOWN);
      expect(copy.forbiddenWordsIn(said), code).toEqual([]);
    }
  });

  it("says outright that it has no wording, rather than falling back to pdpd's own", () => {
    // The rule this mechanism exists for: no path renders the server's sentence to a person, and
    // no path invents a reason pdpd did not give.
    expect(copy.blockedReason("something_new")).toBe(copy.BLOCKED_UNKNOWN);
    expect(copy.BLOCKED_UNKNOWN.toLowerCase()).toContain("doesn't have the reason");
  });

  it("carries the server's measured counts into the scope sentence, or none at all", () => {
    const counted = copy.blockedReason("scope_grew", {
      snapshot_size: 480,
      size: 512,
      added: 32,
    });
    expect(counted).toContain("32 pages");
    expect(counted).toContain("480 pages");
    expect(counted).toContain("512");
    // With nothing measured to hand, the sentence is shorter — never filled in with an estimate.
    expect(copy.blockedReason("scope_grew", null)).not.toMatch(/\d/);
  });
});

describe("spend against a limit (D-022 — the pre-buy sentence)", () => {
  const funded: CapWindow = {
    window: "daily",
    cap_micros: 2_000_000,
    cap_display: "$2.00",
    spent_micros: 4_000_000,
    spent_display: "$4.00",
    funded_micros: 2_000_000,
    funded_display: "$2.00",
    headroom_micros: 0,
  };

  it("states both measured numbers plainly when there is no credit to explain", () => {
    const plain = copy.spendAgainstLimit({
      ...funded,
      spent_micros: 500_000,
      spent_display: "$0.50",
      funded_micros: 0,
      funded_display: "$0.00",
    });
    expect(plain).toContain("$0.50");
    expect(plain).toContain("$2.00");
    // Nothing about credit — most stores have none, and an explanation of a thing that did not
    // happen is noise a merchant learns to skip past.
    expect(plain.toLowerCase()).not.toContain("credit");
    expect(copy.needsFundedExplanation({ ...funded, funded_micros: 0 })).toBe(false);
  });

  it("names the funded part as its own measured thing when spend is above the limit", () => {
    // **Counterfactual:** return only `plain` from `spendAgainstLimit` — the pre-fix behaviour,
    // which renders "spent $4.00, against your $2.00 limit" and stops — and this fails on every
    // assertion below: the surface would be showing a merchant a pair of numbers that looks like
    // a broken limit, with nothing on screen accounting for the difference.
    const said = copy.spendAgainstLimit(funded);
    expect(said).toContain("$4.00");
    expect(said).toContain("$2.00");
    expect(said.toLowerCase()).toContain("credit you bought");
    expect(copy.needsFundedExplanation(funded)).toBe(true);
  });

  it("never implies the pre-buy raised the limit — it says the limit comes back", () => {
    const said = copy.spendAgainstLimit(funded).toLowerCase();
    // The reading that must be impossible: "my limit is now higher".
    for (const wrong of ["raised your limit", "new limit", "your limit is now", "increased"]) {
      expect(said).not.toContain(wrong);
    }
    // And the reading that must be unavoidable: tomorrow it is the merchant's own number again.
    expect(said).toContain("tomorrow the limit is back to your own $2.00");
    expect(copy.spendAgainstLimit({ ...funded, window: "monthly" }).toLowerCase()).toContain(
      "next month the limit is back to your own $2.00",
    );
  });

  it("explains the limit by what it brakes, not by what pdpd did", () => {
    expect(copy.spendAgainstLimit(funded)).toContain("haven't paid for yet");
  });
});

describe("a gap is a sentence, never a number", () => {
  it("says nothing has been checked rather than reporting 0% or 100%", () => {
    // **Counterfactual:** return `"pdpd took a second look at 0% of pages"` for an unmeasured
    // rate and this fails — a rate over zero checked pages is unmeasured, not perfect.
    const said = copy.qualityLine(null, 0);
    expect(said).not.toMatch(/\d+%/);
    expect(said.toLowerCase()).toContain("nothing to report");
  });

  it("reports a measured rate as a percentage of the pages it actually checked", () => {
    expect(copy.qualityLine(0.98, 200)).toContain("2%");
    expect(copy.qualityLine(0.98, 200)).toContain("200 pages");
  });

  it("dates a count it took earlier rather than claiming it holds now", () => {
    // **Counterfactual:** `${pages(n)} match right now` — the shipped sentence — and both
    // assertions fail. `snapshot_size` is counted when the setup is saved and the read
    // re-resolves nothing, so "right now" is a present-tense claim about a past measurement.
    const dated = copy.MATCHED_PAGES(480, "2026-07-20T10:00:00Z");
    expect(dated).not.toMatch(/right now/i);
    expect(dated).toContain(new Date("2026-07-20T10:00:00Z").toLocaleString());
    // And with no measured-at to name, it still refuses the present tense.
    expect(copy.MATCHED_PAGES(480, null)).toMatch(/matched when pdpd last counted/i);
  });

  it("says a range's resemblance is unknown rather than drawing a reassuring zero", () => {
    const unmeasured = copy.bucketConfidence({
      id: "b",
      derivation: "tag",
      value: "brakes",
      user_order: 0,
      size: 4,
      uncertainty: null,
      state: "pending",
    });
    expect(unmeasured).not.toMatch(/\d+%/);
    expect(unmeasured.toLowerCase()).toContain("couldn't tell");
  });
});

describe("a range the run ended inside is labelled as what it is (carried from unit 2)", () => {
  it("does not call a stopped range 'working now' or 'done'", () => {
    expect(copy.bucketStateLabel("paused")).toBe("Stopped partway");
    expect(copy.bucketStateLabel("running")).toBe("Working now");
    expect(copy.bucketStateLabel("done")).toBe("Done");
    // An unknown state is shown as itself rather than guessed at.
    expect(copy.bucketStateLabel("some_new_state")).toBe("some_new_state");
  });
});

describe("the anti-abuse guardrail message is honest, and never a spend cap (issue #90)", () => {
  it("pauses without impersonating the merchant's own spending limit", () => {
    // The guardrail is a backstop against abuse — a different mechanism from the spend cap, and it
    // must never read as one (spec 06 §5). So its copy names neither a limit, nor a charge, nor a
    // balance: it says pdpd paused for a moment and nothing was charged, and that is all.
    // **Counterfactual:** reword the body to "you've reached your spending limit" and this fails on
    // both the forbidden phrase and the "nothing was charged" it must keep.
    const said = (copy.GUARDRAIL_PAUSE_TITLE + " " + copy.GUARDRAIL_PAUSE_BODY).toLowerCase();
    for (const capWord of [
      "spending limit",
      "spend limit",
      "your limit",
      "out of credit",
      "balance",
    ]) {
      expect(said, capWord).not.toContain(capWord);
    }
    expect(said).toContain("nothing was charged");
    expect(copy.forbiddenWordsIn(said)).toEqual([]);
  });
});
