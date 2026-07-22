import type { BulkRun, ConfidenceSample, ReviewBucket, RunReport } from "../api/bulk";
import * as copy from "./copy";
import "./bulk.css";

interface Props {
  run: BulkRun;
  report: RunReport;
  review: ReviewBucket | null;
  sample: ConfidenceSample | null;
  onContinue: () => void;
  onStop: () => void;
  busy?: boolean;
}

/**
 * The staged-rollout progress surface (spec 01 §12.6/§12.9) — per-range counts, the stop between
 * ranges, and where the merchant goes next.
 *
 * Every number on this screen is counted from the run's per-page record, and the one that matters
 * most is the one that is easiest to get wrong: **"not reached yet"**. A page pdpd has not touched
 * is not a page that passed. Rendering `size − published` as some kind of "remaining OK" figure
 * would tell a merchant their catalog had been looked at when it had not, so `remaining` gets its
 * own column and its own sentence.
 *
 * The other carried decision (unit 2) is visible here too: a range the run ended inside comes back
 * `paused`, and this surface labels it *"Stopped partway"*. Before that fix the row said
 * `running` — work in flight — on a run that had been over for hours.
 */
export function RolloutProgress({
  run,
  report,
  review,
  sample,
  onContinue,
  onStop,
  busy = false,
}: Props) {
  const paused = run.state === "paused_between_buckets";
  const running = run.state === "running";
  const stoppedAtCap = run.state === "stopped_at_cap";
  // THE HUMAN'S OWN FACT, READ — not worked out from the counts.
  //
  // This was `run.state === "done" && report.buckets.some((b) => b.remaining > 0)`, and it is
  // false whenever the Stop lands on the last page of the last bucket: every bucket settles, so
  // `remaining` is 0 everywhere and a run the merchant stopped reports itself as a clean finish.
  // The banner below is the only place the surface says "everything published before you stopped
  // is live and charged for", and the guess dropped it exactly when it was owed. The server
  // records the fact at the transition (`bulk_progress.stop_run`) and now sends it, so this reads
  // it. Whether a person pressed Stop is that person's fact; pdpd does not infer it.
  const stoppedByUser = run.stopped_by_user;

  return (
    <section className="bulk-step" aria-labelledby="rollout-title">
      <header className="rollout-header">
        <h3 id="rollout-title">{copy.RUN_TITLE}</h3>
        <p className="rollout-state" role="status">
          {copy.RUN_STATE_LABELS[run.state] ?? run.state}
        </p>
      </header>

      {stoppedAtCap && (
        <div className="bulk-warning" role="status">
          <h4>{copy.CAP_HALT_TITLE}</h4>
          <p>{copy.CAP_HALT_BODY}</p>
        </div>
      )}
      {stoppedByUser && (
        <div className="bulk-warning" role="status">
          <h4>{copy.STOPPED_BY_YOU_TITLE}</h4>
          <p>{copy.STOPPED_BY_YOU_BODY}</p>
        </div>
      )}
      {paused && (
        <div className="rollout-pause" role="status">
          <h4>{copy.RUN_WAITING_TITLE}</h4>
          <p>{copy.RUN_WAITING_BODY}</p>
        </div>
      )}

      <table className="rollout-table">
        <caption className="rollout-caption">
          {copy.pages(report.planned_pages)} in this run
        </caption>
        <thead>
          <tr>
            <th scope="col">Range</th>
            <th scope="col">Status</th>
            <th scope="col">{copy.COL_PUBLISHED}</th>
            <th scope="col">{copy.COL_SKIPPED}</th>
            <th scope="col">{copy.COL_FAILED}</th>
            <th scope="col">{copy.COL_REMAINING}</th>
          </tr>
        </thead>
        <tbody>
          {report.buckets.map((bucket) => (
            <tr key={bucket.bucket_id}>
              <th scope="row">{bucket.value}</th>
              <td>{copy.bucketStateLabel(bucket.state)}</td>
              <td>{copy.formatCount(bucket.published)}</td>
              <td>{copy.formatCount(bucket.skipped)}</td>
              <td>{copy.formatCount(bucket.failed)}</td>
              <td>{copy.formatCount(bucket.remaining)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="bulk-help">{copy.REMAINING_HELP}</p>

      {(paused || running) && (
        <div className="rollout-controls">
          {paused && (
            <button type="button" className="btn btn-primary" onClick={onContinue} disabled={busy}>
              {copy.RUN_CONTINUE}
            </button>
          )}
          <button type="button" className="btn btn-secondary" onClick={onStop} disabled={busy}>
            {copy.RUN_STOP}
          </button>
          <p className="bulk-help">{copy.RUN_STOP_HELP}</p>
        </div>
      )}

      {/* The run's own quality figure, in merchant words — or an honest absence. A rate over zero
          checked pages is not 100%; it is unmeasured, and the sentence says so. */}
      <section className="rollout-quality">
        <h4>{copy.QUALITY_TITLE}</h4>
        <p>{copy.qualityLine(report.judge.tier1_only_rate, report.judge.judged)}</p>
      </section>

      {sample && <ConfidenceSampleBlock sample={sample} />}
      {review && <ReviewBucketBlock review={review} />}
    </section>
  );
}

/**
 * The confidence sample (§12.8), presented as a sample.
 *
 * The failure this block is written against is a merchant reading it as "pdpd checked these, so
 * the rest are fine". So: the heading says spot-check, the body states the two counts side by side
 * (picked, out of published) so the ratio is visible rather than implied, and a standing sentence
 * says outright that the other pages were not checked. The strata that contributed nothing are
 * named as *absent* only — pdpd does not record whether nothing qualified or the sample filled
 * first, so the copy does not say which.
 */
function ConfidenceSampleBlock({ sample }: { sample: ConfidenceSample }) {
  return (
    <section className="sample-block" aria-labelledby="sample-title">
      <h4 id="sample-title">{copy.SAMPLE_TITLE}</h4>
      {sample.size === 0 ? (
        <p>{copy.SAMPLE_EMPTY}</p>
      ) : (
        <>
          <p>{copy.SAMPLE_BODY(sample.size, sample.published_pages)}</p>
          <p className="sample-caveat">{copy.SAMPLE_NOT_A_GUARANTEE}</p>
          <ul className="sample-list">
            {sample.pages.map((page) => (
              <li key={page.pdp_id}>
                <span className="sample-page">{page.pdp_id}</span>
                <span className="sample-why">
                  {copy.SAMPLE_WHY}: {copy.stratumLabel(page.stratum)}
                </span>
              </li>
            ))}
          </ul>
          {sample.strata_absent.length > 0 && (
            <p className="sample-absent">
              {copy.SAMPLE_STRATA_ABSENT(sample.strata_absent.map(copy.stratumLabel))}
            </p>
          )}
        </>
      )}
    </section>
  );
}

/** The review bucket (§12.9): the pages pdpd left alone, each with the reason it left them. */
function ReviewBucketBlock({ review }: { review: ReviewBucket }) {
  return (
    <section className="review-block" aria-labelledby="review-title">
      <h4 id="review-title">{copy.REVIEW_TITLE}</h4>
      <p>{copy.REVIEW_BODY}</p>
      {review.size === 0 ? (
        <p className="review-empty">{copy.REVIEW_EMPTY}</p>
      ) : (
        <>
          <p className="review-count">{copy.REVIEW_COUNT(review.size)}</p>
          <ul className="review-list">
            {review.pages.map((page) => (
              <li key={page.pdp_id}>
                <span className="review-page">{page.title ?? page.url ?? page.pdp_id}</span>
                {/* Both lines are written from `outcome` — the server's **code** — and never from
                    `page.detail`, which is pdpd's own sentence for a log: it says "so pdpd
                    bucketed it instead of publishing to it", "it shares 0.00 of its element
                    profile", "judge_blocked: …". Rendering that here is what put three words off
                    this surface's own forbidden list onto a merchant's screen. */}
                <span className="review-reason">{copy.reviewOutcomeLabel(page.outcome)}</span>
                <span className="review-detail">{copy.reviewOutcomeDetail(page.outcome)}</span>
                {page.url && (
                  <a className="review-link" href={page.url} target="_blank" rel="noreferrer">
                    Open on your store
                  </a>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
