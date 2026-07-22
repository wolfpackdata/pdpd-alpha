import { useCallback, useEffect, useState } from "react";

import { fetchAuthSession } from "../api/editor";
import {
  approveEvidence,
  continueRun,
  deriveBuckets,
  fetchAutosave,
  fetchEvidenceCandidates,
  fetchForecast,
  fetchReport,
  fetchReviewBucket,
  fetchRun,
  fetchSample,
  nameCurrentSetup,
  openRun,
  reorderBuckets,
  saveAutosave,
  startCreditCheckout,
  startRun,
  stopRun,
  SELECTION_KINDS,
  type BucketPlan,
  type BulkRun,
  type ConfidenceSample,
  type EvidenceCandidate,
  type ReviewBucket,
  type RunForecast,
  type RunReport,
  type SavedAction,
  type SelectionRule,
} from "../api/bulk";
import { BlockedReasons, EvidenceGate } from "./EvidenceGate";
import { BucketOrder } from "./BucketOrder";
import { ForecastDoors } from "./ForecastDoors";
import { RolloutProgress } from "./RolloutProgress";
import { UsageSection } from "./UsageSection";
import * as copy from "./copy";
import "./bulk.css";

interface Props {
  storeId: string;
  /** Told when money moved, so the always-visible spend indicator re-reads. */
  onSpendChanged?: () => void;
}

type Step = "select" | "evidence" | "buckets" | "forecast" | "run";

/** The setup a store starts on: every product page. It is a rule, so it is saveable as it stands. */
const DEFAULT_RULE: SelectionRule = { kind: "catalog", value: null };

/**
 * The bulk-actions surface: setup → the evidence gate → ordering → cost → the staged rollout.
 *
 * The steps are a **reading order, not a permission system.** Which step is showing is local
 * state; what the merchant may actually do is `run.can_fan_out` and `run.blocked_reasons`, which
 * come from the server on every read. So navigating back to a finished step never un-does a gate,
 * and skipping forward never gets past one — the screen and the server can only disagree about
 * what is *convenient*, never about what is *allowed*.
 *
 * Progress is polled rather than pushed. A staged rollout is a queued job (spec 01 §13) and the
 * SPA has no socket, so this re-reads while a run is in flight and stops when it is not. Every
 * number it shows is the server's count from the per-page record — nothing here accumulates a
 * tally between polls, which is what keeps the screen from drifting away from what happened.
 */
export function BulkActionsPage({ storeId, onSpendChanged }: Props) {
  const [csrf, setCsrf] = useState<string>("");
  const [step, setStep] = useState<Step>("select");
  const [rule, setRule] = useState<SelectionRule>(DEFAULT_RULE);
  const [autosave, setAutosave] = useState<SavedAction | null>(null);
  const [run, setRun] = useState<BulkRun | null>(null);
  const [candidates, setCandidates] = useState<EvidenceCandidate[]>([]);
  const [plan, setPlan] = useState<BucketPlan | null>(null);
  const [forecast, setForecast] = useState<RunForecast | null>(null);
  const [report, setReport] = useState<RunReport | null>(null);
  const [review, setReview] = useState<ReviewBucket | null>(null);
  const [sample, setSample] = useState<ConfidenceSample | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void fetchAuthSession()
      .then((s) => setCsrf(s.csrf_token))
      .catch(() => setCsrf(""));
  }, []);

  const fail = useCallback((err: unknown) => {
    setError(err instanceof Error ? err.message : copy.LOAD_ERROR);
  }, []);

  // "There is always a *last bulk action setup*" (spec 01 §12.2). The merchant comes back to what
  // they were building, not to an empty form — so the autosave is read on arrival and its rule
  // becomes the form's state.
  //
  // **A first visit reads `null`, and that used to be the end of the tab.** Both step-1 buttons are
  // disabled on `!autosave`, and the only writer was `save()`, which fires on a *change* of the
  // selection — so a merchant who accepted "Every product page", the default and the obvious
  // choice, sat on step 1 of 5 with two greyed buttons, no matched count and no other control. The
  // always-present setup is now actually always present: when the read comes back empty this
  // writes the default rule, which is the same PUT the first change would have made.
  useEffect(() => {
    if (!csrf) return;
    let live = true;
    void fetchAutosave(storeId)
      .then((saved) => saved ?? saveAutosave(storeId, DEFAULT_RULE, csrf))
      .then((saved) => {
        if (!live) return;
        setAutosave(saved);
        setRule(saved.rule);
      })
      .catch(fail);
    return () => {
      live = false;
    };
  }, [csrf, fail, storeId]);


  // The gate's question needs answers, and the server is the only thing that knows which pages
  // would be accepted. Read once per run — the list is a fact about what has been published, and
  // nothing on this screen publishes. A failed read leaves the list empty, which the gate states
  // as "nothing to point at yet" rather than pretending to a choice it does not have.
  const runId = run?.id ?? null;
  useEffect(() => {
    if (!runId) return;
    let live = true;
    void fetchEvidenceCandidates(storeId, runId)
      .then((rows) => {
        if (live) setCandidates(rows);
      })
      .catch(fail);
    return () => {
      live = false;
    };
  }, [fail, runId, storeId]);

  async function guard<T>(work: () => Promise<T>): Promise<T | null> {
    setBusy(true);
    setError(null);
    try {
      return await work();
    } catch (err) {
      fail(err);
      return null;
    } finally {
      setBusy(false);
    }
  }

  // --- setup ------------------------------------------------------------------------------------
  async function save(next: SelectionRule) {
    setRule(next);
    const saved = await guard(() => saveAutosave(storeId, next, csrf));
    if (saved) setAutosave(saved);
  }

  /**
   * A kind change: saved when the rule is complete, held locally when it still needs a value.
   *
   * Every kind but `catalog` needs one, and the server refuses a rule without it — so sending the
   * half-built rule handed the merchant a 422 for using the form in the order the form asks. The
   * value input's `onBlur` saves those kinds, once there is a value to save.
   */
  function pickKind(kind: string) {
    const next: SelectionRule = { kind, value: null };
    if (kind === "catalog") return void save(next);
    setRule(next);
  }

  async function nameIt(label: string) {
    await guard(() => nameCurrentSetup(storeId, label, csrf));
  }

  async function begin() {
    if (!autosave) return;
    const opened = await guard(() => openRun(storeId, autosave.id, csrf));
    if (opened) {
      setRun(opened);
      setStep("evidence");
    }
  }

  // --- the gates --------------------------------------------------------------------------------
  async function approve(exemplarVersionId: string) {
    if (!run) return;
    const next = await guard(() => approveEvidence(storeId, run.id, exemplarVersionId, csrf));
    if (next) {
      setRun(next);
      setStep("buckets");
    }
  }

  const loadPlan = useCallback(async () => {
    if (!run) return;
    setBusy(true);
    try {
      const derived = await deriveBuckets(storeId, run.id, csrf);
      setPlan(derived);
      setRun(await fetchRun(storeId, run.id));
      setError(null);
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }, [csrf, fail, run, storeId]);

  useEffect(() => {
    if (step === "buckets" && run && !plan && csrf) void loadPlan();
  }, [csrf, loadPlan, plan, run, step]);

  async function order(bucketIds: string[]) {
    if (!run || !plan) return;
    const rows = await reorderBuckets(storeId, run.id, bucketIds, csrf);
    setPlan({ ...plan, buckets: rows });
  }

  async function toForecast() {
    if (!run) return;
    const next = await guard(() => fetchForecast(storeId, run.id));
    if (next) {
      setForecast(next);
      setStep("forecast");
    }
  }

  // --- running ----------------------------------------------------------------------------------
  const refreshRun = useCallback(async () => {
    if (!run) return;
    try {
      const [nextRun, nextReport] = await Promise.all([
        fetchRun(storeId, run.id),
        fetchReport(storeId, run.id),
      ]);
      setRun(nextRun);
      setReport(nextReport);
      // The review bucket and the spot-check are worth reading once there is something in them;
      // both are cheap reads over the same rows the report counted, so they cannot disagree.
      const [nextReview, nextSample] = await Promise.all([
        fetchReviewBucket(storeId, run.id).catch(() => null),
        fetchSample(storeId, run.id).catch(() => null),
      ]);
      setReview(nextReview);
      setSample(nextSample);
      onSpendChanged?.();
    } catch (err) {
      fail(err);
    }
  }, [fail, onSpendChanged, run, storeId]);

  async function start() {
    if (!run) return;
    const next = await guard(() => startRun(storeId, run.id, csrf));
    if (next) {
      setRun(next);
      setStep("run");
      await refreshRun();
    }
  }

  async function carryOn() {
    if (!run) return;
    const next = await guard(() => continueRun(storeId, run.id, csrf));
    if (next) {
      setRun(next);
      await refreshRun();
    }
  }

  async function halt() {
    if (!run) return;
    const next = await guard(() => stopRun(storeId, run.id, csrf));
    if (next) {
      setRun(next);
      await refreshRun();
    }
  }

  async function preBuy(creditMicros: number) {
    const checkout = await guard(() => startCreditCheckout(storeId, creditMicros, csrf));
    // Nothing is credited yet — the provider tells pdpd when the money moved. Sending the merchant
    // to the checkout is the whole of this step; the balance moves on the webhook, not here.
    if (checkout?.checkout_url) window.open(checkout.checkout_url, "_blank", "noreferrer");
  }

  // Poll only while the run is actually in flight. A finished run's numbers do not change, and a
  // screen that keeps asking would be spending platform budget to learn nothing.
  useEffect(() => {
    if (step !== "run" || !run) return;
    if (run.state !== "running") return;
    const timer = window.setInterval(() => void refreshRun(), 2000);
    return () => window.clearInterval(timer);
  }, [refreshRun, run, step]);

  return (
    <div className="bulk-page">
      <header className="bulk-header">
        <h2>{copy.PAGE_TITLE}</h2>
        <p className="bulk-subtitle">{copy.PAGE_SUBTITLE}</p>
      </header>

      <nav className="bulk-steps" aria-label="Steps">
        {(Object.keys(copy.STEP_LABELS) as Step[]).map((key) => (
          <span key={key} className={step === key ? "bulk-stepchip is-active" : "bulk-stepchip"}>
            {copy.STEP_LABELS[key]}
          </span>
        ))}
      </nav>

      {error && (
        <p className="bulk-error" role="alert">
          {error}
        </p>
      )}
      {run && <BlockedReasons run={run} />}

      {step === "select" && (
        <section className="bulk-step" aria-labelledby="select-title">
          <h3 id="select-title">{copy.SELECT_TITLE}</h3>
          <p className="bulk-step-body">{copy.SELECT_HELP}</p>
          <label className="bulk-label" htmlFor="selection-kind">
            {copy.SELECT_TITLE}
          </label>
          <select
            id="selection-kind"
            className="bulk-select"
            value={rule.kind}
            onChange={(e) => pickKind(e.target.value)}
          >
            {SELECTION_KINDS.map((kind) => (
              <option key={kind} value={kind}>
                {copy.SELECTION_LABELS[kind]}
              </option>
            ))}
          </select>
          {rule.kind !== "catalog" && (
            <>
              <label className="bulk-label" htmlFor="selection-value">
                {copy.SELECTION_VALUE_LABEL[rule.kind] ?? "Value"}
              </label>
              <input
                id="selection-value"
                className="bulk-input"
                value={rule.value ?? ""}
                onChange={(e) => setRule({ ...rule, value: e.target.value })}
                // Only once there is something to save. An empty value is a rule the server
                // refuses, and a refusal for typing is not a thing to teach a merchant.
                onBlur={() => {
                  if (rule.value) void save(rule);
                }}
              />
            </>
          )}
          <p className="bulk-help">{copy.AUTOSAVED_NOTE}</p>
          {/* The count and the moment pdpd took it. This read re-resolves nothing, so the number
              describes the catalog as it was when the setup was saved — the sentence says so. */}
          {autosave && (
            <p className="bulk-matched">
              {copy.MATCHED_PAGES(autosave.snapshot_size, autosave.snapshot_resolved_at)}
            </p>
          )}
          <div className="bulk-actions">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => void nameIt("Saved setup")}
              disabled={!autosave || busy}
            >
              {copy.NAME_THIS_SETUP}
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void begin()}
              disabled={!autosave || busy}
            >
              {copy.STEP_LABELS.evidence}
            </button>
          </div>
        </section>
      )}

      {step === "evidence" && run && (
        <>
          <EvidenceGate run={run} candidates={candidates} onApprove={approve} busy={busy} />
          {/* A run whose check is already good — the merchant came back to it — still needs a way
              forward. Approving again is not it: the approval is a statement about a page they
              looked at, and asking for it twice would teach them to click through it. */}
          {run.evidence.complete && !run.evidence.stale && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => setStep("buckets")}
              disabled={busy}
            >
              {copy.STEP_LABELS.buckets}
            </button>
          )}
        </>
      )}

      {step === "buckets" && plan && (
        <>
          <BucketOrder plan={plan} onReorder={order} />
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void toForecast()}
            disabled={busy}
          >
            {copy.STEP_LABELS.forecast}
          </button>
        </>
      )}

      {step === "forecast" && forecast && (
        <ForecastDoors
          forecast={forecast}
          onStart={() => void start()}
          onPreBuy={(micros) => void preBuy(micros)}
          onSaveForLater={() => setStep("select")}
          busy={busy}
        />
      )}

      {step === "run" && run && report && (
        <RolloutProgress
          run={run}
          report={report}
          review={review}
          sample={sample}
          onContinue={() => void carryOn()}
          onStop={() => void halt()}
          busy={busy}
        />
      )}

      <UsageSection storeId={storeId} />
    </div>
  );
}
