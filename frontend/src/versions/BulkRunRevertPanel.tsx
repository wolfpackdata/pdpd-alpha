import { useCallback, useEffect, useRef, useState } from "react";

import {
  fetchBulkRevertJob,
  fetchBulkRun,
  isJobFinished,
  revertBulkRun,
  type BulkRevertJob,
  type BulkRunVersions,
} from "../api/versions";
import { RevertConfirm } from "./RevertConfirm";
import * as copy from "./copy";

interface Props {
  storeId: string;
  bulkRunId: string;
  csrfToken: string;
  /** Poll interval, ms. Overridable so tests drive the job without waiting on wall-clock. */
  pollMs?: number;
  onFinished?: (job: BulkRevertJob) => void;
}

/**
 * The bulk-run revert entry point and its progress (spec 01 §11, design 04 §D/§E4).
 *
 * `bulk_run_id` is a first-class grouping precisely so a run is **one revertable unit** (ADR
 * 0002), and that shows up here in two ways. The confirmation is *one* confirmation for the whole
 * batch, not one per page — a merchant who ran a batch thinks of it as one thing they did, and
 * asking fifty times would be both hostile and less safe. And the revert is a **job**: the POST
 * answers 202 with a job id and this panel polls for progress, because a fifty-page revert cannot
 * honestly be reported as done the moment it is requested.
 *
 * Partial failure is a normal ending, not an error. Pages the safety check stops are left exactly
 * as they were and reported per page; the rest of the batch still goes back. The done-state copy
 * says which is which rather than collapsing to "some pages failed".
 */
export function BulkRunRevertPanel({
  storeId,
  bulkRunId,
  csrfToken,
  pollMs = 1000,
  onFinished,
}: Props) {
  const [run, setRun] = useState<BulkRunVersions | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [job, setJob] = useState<BulkRevertJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const notified = useRef(false);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const summary = await fetchBulkRun(storeId, bulkRunId);
        if (!cancelled) setRun(summary);
      } catch {
        /* the batch's page count is a nicety; the revert entry point works without it */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [storeId, bulkRunId]);

  // Poll while the job is moving. The effect keys on the job's state rather than the job object
  // so a progress update doesn't tear down and re-create the timer on every tick.
  const finished = job != null && isJobFinished(job);
  useEffect(() => {
    if (!job || finished) return;
    const timer = setInterval(() => {
      void (async () => {
        try {
          const next = await fetchBulkRevertJob(storeId, bulkRunId);
          setJob(next);
        } catch {
          /* a missed poll is not a failure — the next one reports the truth */
        }
      })();
    }, pollMs);
    return () => clearInterval(timer);
  }, [job, finished, storeId, bulkRunId, pollMs]);

  useEffect(() => {
    if (job && finished && !notified.current) {
      notified.current = true;
      onFinished?.(job);
    }
  }, [job, finished, onFinished]);

  const start = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const started = await revertBulkRun(storeId, bulkRunId, csrfToken);
      setJob(started);
      setConfirming(false);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Your live site is untouched — that batch didn't start.",
      );
    } finally {
      setBusy(false);
    }
  }, [storeId, bulkRunId, csrfToken]);

  if (job) {
    return (
      <section className="vm-bulk-job" aria-label={copy.REVERT_RUN_PROGRESS}>
        <h4 className="vm-outcome-title">
          {finished ? copy.REVERT_RUN_DONE : copy.REVERT_RUN_RUNNING}
        </h4>
        <p className="vm-outcome-body" role="status">
          {finished ? copy.revertRunDoneBody(job) : copy.revertRunProgress(job)}
        </p>
        <progress
          className="vm-progress"
          max={job.pages || 1}
          value={job.reverted + job.already_reverted + job.failed}
          aria-label={copy.REVERT_RUN_PROGRESS}
        />
        {finished && job.failed > 0 && (
          <ul className="vm-bulk-items">
            {job.items
              .filter((item) => !item.settled)
              .map((item) => (
                <li key={item.pdp_id} className="vm-bulk-item">
                  {item.message}
                </li>
              ))}
          </ul>
        )}
      </section>
    );
  }

  if (confirming) {
    return (
      <RevertConfirm
        title={copy.REVERT_RUN_CONFIRM_TITLE}
        body={copy.revertRunConfirmBody(run?.pdp_count ?? 0)}
        cta={copy.REVERT_RUN_CTA}
        busy={busy}
        busyLabel={copy.REVERT_RUN_RUNNING}
        onConfirm={() => void start()}
        onCancel={() => setConfirming(false)}
      />
    );
  }

  return (
    <div className="vm-bulk-entry">
      <button type="button" className="btn btn-secondary" onClick={() => setConfirming(true)}>
        {copy.REVERT_RUN}
      </button>
      {error && (
        <p className="vm-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
