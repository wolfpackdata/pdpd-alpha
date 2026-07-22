import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { RolloutProgress } from "./RolloutProgress";
import { forbiddenWordsIn } from "./copy";
import { JUDGE_FAILED_PAGE, report, review, sample, SERVER_REVIEW_DETAILS } from "../test/bulkServer";
import type { BulkRun } from "../api/bulk";

function run(overrides: Partial<BulkRun> = {}): BulkRun {
  return {
    id: "run-1",
    state: "paused_between_buckets",
    saved_bulk_action_id: "action-1",
    evidence: {
      complete: true,
      stale: false,
      exemplar_version_id: "v",
      exemplar_pdp_id: "p",
      verified_at: "2026-07-20T11:00:00Z",
      approved_by: "u",
      live_version_id: "v",
      reason: null,
      reason_code: null,
    },
    resolution: null,
    can_fan_out: true,
    blocked_reason: null,
    blocked_reasons: [],
    blocked_codes: [],
    scope_confirmation_required: false,
    bucket_derivation_required: false,
    scope_confirmed_at: null,
    stopped_by_user: false,
    job_id: null,
    ...overrides,
  };
}

function renderProgress(props: Partial<Parameters<typeof RolloutProgress>[0]> = {}) {
  return render(
    <RolloutProgress
      run={run()}
      report={report()}
      review={review()}
      sample={sample()}
      onContinue={vi.fn()}
      onStop={vi.fn()}
      {...props}
    />,
  );
}

describe("the staged rollout stops between ranges, and says so", () => {
  it("offers the merchant a look before carrying on", async () => {
    const user = userEvent.setup();
    const onContinue = vi.fn();
    renderProgress({ onContinue });

    expect(screen.getByText(/paused for your look/i, { selector: "h4" })).toBeInTheDocument();
    expect(screen.getByText(/before you carry on/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /i've looked — carry on/i }));
    expect(onContinue).toHaveBeenCalledOnce();
  });

  it("never reports a page it has not reached as a page that passed", () => {
    // **Counterfactual:** render `size − published` in the "Not reached yet" column instead of the
    // counted `remaining`. The row that catches it is the **settled** one, and only that one:
    //
    // * Air Filters is 180 / published 0 / remaining 180 — the counted number and the inferred
    //   number are the same, so this row cannot tell the two apart on its own;
    // * Brake Rotors is 200 / published 198 / skipped 2 / remaining **0** — every page reached.
    //   The inference renders **2** there, telling a merchant two pages were never reached when
    //   all 200 were, and pdpd would be stating a figure it never counted.
    //
    // So both rows are read by column, not by "is this number on the row somewhere".
    renderProgress();
    const cellsOf = (range: string) => {
      const row = screen
        .getAllByRole("row")
        .find((r) => r.textContent?.includes(range)) as HTMLElement;
      return within(row)
        .getAllByRole("cell")
        .map((c) => c.textContent);
    };
    // Status, Published, Left for you, Couldn't finish, Not reached yet.
    expect(cellsOf("Air Filters")).toEqual(["Not started", "0", "0", "0", "180"]);
    expect(cellsOf("Brake Rotors")).toEqual(["Done", "198", "2", "0", "0"]);
    expect(screen.getByText(/not checked and passed, just untouched/i)).toBeInTheDocument();
  });

  it("labels a range the run ended inside as stopped partway, not as working (carried, unit 2)", () => {
    // **Counterfactual:** revert `_park_bucket` on the backend so the row comes back `running` —
    // this surface then reports "Working now" on a run that is over. The label mapping is the
    // client half of that fix; the row state is the server half.
    const stopped = report({
      state: "done",
      buckets: report().buckets.map((b, i) =>
        i === 1 ? { ...b, state: "paused", published: 40, remaining: 140 } : b,
      ),
    });
    renderProgress({ run: run({ state: "done" }), report: stopped });
    const rows = screen.getAllByRole("row");
    const partway = rows.find((r) => r.textContent?.includes("Air Filters")) as HTMLElement;
    expect(within(partway).getByText("Stopped partway")).toBeInTheDocument();
    expect(within(partway).queryByText("Working now")).toBeNull();
    expect(within(partway).queryByText("Done")).toBeNull();
  });

  it("tells the merchant they stopped it even when the stop settled every range", () => {
    // **Counterfactual:** restore the inference —
    // `run.state === "done" && report.buckets.some((b) => b.remaining > 0)` — and this fails with
    // the banner absent. That is the case the verifier proved and the one that matters: a Stop on
    // the last page of the last range settles every range, so `remaining` is 0 everywhere, and the
    // merchant who stopped the run is shown a clean finish with nothing saying that what published
    // before they stopped is live and charged for. The server measures the stop; this reads it.
    const settled = report({
      state: "done",
      buckets: report().buckets.map((b) => ({
        ...b,
        state: "done",
        published: b.size,
        skipped: 0,
        failed: 0,
        remaining: 0,
      })),
    });
    renderProgress({ run: run({ state: "done", stopped_by_user: true }), report: settled });
    expect(settled.buckets.every((b) => b.remaining === 0)).toBe(true);
    expect(screen.getByText(/you stopped this run/i, { selector: "h4" })).toBeVisible();
    expect(screen.getByText(/live and charged for/i)).toBeVisible();
  });

  it("does not claim the merchant stopped a run they let finish", () => {
    // The inference's other end, pinned so it cannot come back as a false positive: a run that
    // ended by itself with pages it never reached (a cap halt's remainder, a plan short of its
    // approval) is not a run someone stopped.
    renderProgress({
      run: run({ state: "done", stopped_by_user: false }),
      report: report({ state: "done" }),
    });
    expect(report().buckets.some((b) => b.remaining > 0)).toBe(true);
    expect(screen.queryByText(/you stopped this run/i)).toBeNull();
  });

  it("explains a halt at the spending limit as a halt, with the remainder saved", () => {
    renderProgress({ run: run({ state: "stopped_at_cap" }), report: report({ state: "stopped_at_cap" }) });
    expect(screen.getByText(/stopped at your spending limit/i, { selector: "h4" })).toBeVisible();
    expect(screen.getByText(/stopped one page before it would have gone over/i)).toBeVisible();
    expect(screen.getByText(/saved as their own setup/i)).toBeVisible();
  });
});

describe("the spot-check is presented as a sample, never as coverage", () => {
  it("states how many of how many, why each page is there, and what it does not tell you", () => {
    // **Counterfactual:** replace `SAMPLE_NOT_A_GUARANTEE` with "pdpd checked these pages and
    // they're good" and this fails — the sample would be claiming to be the safety net §12.8
    // explicitly says it is not.
    renderProgress();
    expect(screen.getByRole("heading", { name: /a spot-check, free/i })).toBeInTheDocument();
    expect(screen.getByText(/picked 3 pages out of the 198 it published/i)).toBeInTheDocument();
    expect(screen.getByText(/does not tell you that every other page is right/i)).toBeVisible();
    expect(screen.getByText(/Picked because: this page changed the most/i)).toBeInTheDocument();
  });

  it("names the strata that contributed nothing without saying why", () => {
    renderProgress();
    const absent = screen.getByText(/No page was picked for:/i);
    expect(absent.textContent).toContain("one of your best sellers");
    // pdpd does not record which of the three reasons applied, so the copy declines to pick one.
    expect(absent.textContent).toContain("doesn't record");
  });

  it("says a run was too small for a sample rather than showing an empty list", () => {
    renderProgress({ sample: sample({ size: 0, pages: [], strata_represented: [] }) });
    expect(screen.getByText(/too small for a spot-check sample/i)).toBeInTheDocument();
  });
});

describe("the review bucket is a to-do list, with a reason per page", () => {
  it("lists each page pdpd left alone and why, and links to it on the store", () => {
    renderProgress();
    expect(screen.getByRole("heading", { name: /pages pdpd left for you/i })).toBeInTheDocument();
    expect(screen.getByText(/exactly as you left them/i)).toBeVisible();
    expect(screen.getByText("2 pages to look at")).toBeInTheDocument();
    expect(screen.getByText(/nothing like the page you checked/i)).toBeInTheDocument();
    expect(screen.getByText(/built with a different page template/i)).toBeInTheDocument();
    // The reason, one sentence further — written here from the outcome **code**, not passed
    // through from the server's own sentence for the same decision.
    expect(screen.getByText(/too differently from the page you checked/i)).toBeInTheDocument();
    expect(screen.getByText(/built on a different page template, so what you approved/i)).toBeVisible();
    expect(screen.getAllByRole("link", { name: /open on your store/i })).toHaveLength(2);
  });

  it("says nothing needed a look rather than rendering an empty list", () => {
    renderProgress({ review: review({ size: 0, pages: [] }) });
    expect(screen.getByText(/didn't have to leave any pages for you/i)).toBeInTheDocument();
  });

  it("never puts the server's own reason on the merchant's screen", () => {
    // THE SWEEP OVER THE RENDERED DOM, not over `copy.ts`'s exports (issue #78, B-1).
    //
    // The review list is driven with what the **real** server sends: `SERVER_REVIEW_DETAILS` is
    // `bulk_page_outcome.detail` copied character for character from `bulk_pipeline`, pinned on
    // that side by `test_the_reason_recorded_for_a_review_page_is_pdpds_own_words`. All three
    // review outcomes are here, including the judge-blocked one whose detail literally reads
    // `judge_blocked: …`.
    //
    // **Counterfactual:** put `{page.detail && <span className="review-detail">{page.detail}</span>}`
    // back into `ReviewBucketBlock` — the shipped line — and this fails, naming `judge`, `bucket`
    // and `commit` back. `copy.test.ts` cannot catch that: `detail` never passes through `copy`.
    const full = review({
      size: 3,
      pages: [...review().pages, JUDGE_FAILED_PAGE],
    });
    const { container } = renderProgress({ review: full });
    const block = container.querySelector(".review-block") as HTMLElement;
    const said = block.textContent ?? "";

    expect(forbiddenWordsIn(said)).toEqual([]);
    for (const [outcome, detail] of Object.entries(SERVER_REVIEW_DETAILS)) {
      expect(said, outcome).not.toContain(detail);
    }
    // And the merchant is not simply told less: each page still carries a reason and a way in.
    expect(screen.getByText(/couldn't satisfy itself that everything on this page/i)).toBeVisible();
    expect(screen.getAllByRole("link", { name: /open on your store/i })).toHaveLength(3);
  });

  it("says outright that it has no wording for an outcome it does not know", () => {
    // The other half of the same rule: an outcome code this build has never seen must not be
    // rendered raw — `judge_failed` alone reads "judge" on a merchant's screen.
    //
    // **Counterfactual:** `REVIEW_OUTCOME_LABELS[outcome] ?? outcome` (the shipped fallback) and
    // this fails on the sweep, with the raw code on screen.
    const unknown = review({
      size: 1,
      pages: [{ ...JUDGE_FAILED_PAGE, outcome: "judge_escalation_pending" }],
    });
    const { container } = renderProgress({ review: unknown });
    const block = container.querySelector(".review-block") as HTMLElement;
    expect(forbiddenWordsIn(block.textContent ?? "")).toEqual([]);
    expect(within(block).getByText(/pdpd left this one alone/i)).toBeVisible();
    expect(within(block).getByText(/in words this screen can't show you/i)).toBeVisible();
  });
});

describe("the whole rollout screen speaks merchant, in the DOM", () => {
  it("renders not one word from pdpd's own machinery, across every block on it", () => {
    // The sweep `copy.test.ts` cannot do: it reads the module's exports, so anything that reaches
    // the screen from the *server* — a review detail, a stratum name, a bucket state — is outside
    // it. This reads what was actually painted.
    const { container } = renderProgress({
      review: review({ size: 3, pages: [...review().pages, JUDGE_FAILED_PAGE] }),
      sample: sample({
        // A stratum this build has no wording for, alongside the ones it has.
        pages: [...sample().pages, { ...sample().pages[0], pdp_id: "pdp-s4", stratum: "judge_tier2" }],
        size: 4,
      }),
    });
    expect(forbiddenWordsIn(container.textContent ?? "")).toEqual([]);
  });
});

describe("the run's own quality figure", () => {
  it("reports a measured rate in merchant words", () => {
    renderProgress();
    expect(screen.getByText(/took a second look at 2% of the 200 pages/i)).toBeInTheDocument();
  });

  it("declines to state a rate over zero checked pages", () => {
    // **Counterfactual:** render `1 - (tier1_only_rate ?? 1)` and an unchecked run reports a
    // reassuring 0%. This asserts the absence is a sentence instead.
    renderProgress({
      report: report({
        judge: { judged: 0, tier1: 0, tier2: 0, unjudged: 0, tier1_only_rate: null },
      }),
    });
    const said = screen.getByText(/nothing to report here/i);
    expect(said.textContent).not.toMatch(/\d+%/);
  });
});
