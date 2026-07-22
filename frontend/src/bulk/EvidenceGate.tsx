import { useState } from "react";

import type { BulkRun } from "../api/bulk";
import * as copy from "./copy";
import "./bulk.css";

interface Props {
  run: BulkRun;
  /** Versions the merchant has already published through pdpd — the pickable checked pages. */
  candidates: { version_id: string; pdp_id: string; title: string | null; url: string | null }[];
  onApprove: (exemplarVersionId: string) => Promise<void>;
  busy?: boolean;
}

/**
 * The evidence gate (spec 01 §12.3) — *"one representative PDP taken to the live site, verified by
 * the user by hand, then supplied and approved."*
 *
 * **The UI cannot let a merchant past this, and the UI is not what stops them.** The submit button
 * is disabled until a page is picked and the attestation ticked, but the server refuses
 * `approved: false` with a 400 and refuses any route toward a page until the run's evidence triple
 * is complete — and a database CHECK refuses it under that. So this component is the first of
 * three refusals, not the only one, which is why it can afford to be a plain form.
 *
 * The attestation is worded as something the merchant *did*, not something they agree to. "I
 * opened this page on my live store and it looks the way I want the rest to look" is a statement
 * of fact they can be wrong about; "I agree pdpd may proceed" would be a permission slip, and a
 * permission slip is exactly what §12.3 is not.
 */
export function EvidenceGate({ run, candidates, onApprove, busy = false }: Props) {
  const [picked, setPicked] = useState<string>(run.evidence.exemplar_version_id ?? "");
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const settled = run.evidence.complete && !run.evidence.stale;

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      await onApprove(picked);
    } catch (err) {
      setError(err instanceof Error ? err.message : copy.LOAD_ERROR);
    }
  }

  return (
    <section className="bulk-step" aria-labelledby="evidence-title">
      <h3 id="evidence-title">{copy.EVIDENCE_TITLE}</h3>
      <p className="bulk-step-body">{copy.EVIDENCE_BODY}</p>

      {run.evidence.stale && (
        <div className="bulk-warning" role="alert">
          <h4>{copy.EVIDENCE_STALE_TITLE}</h4>
          <p>{copy.EVIDENCE_STALE_BODY}</p>
        </div>
      )}

      {settled ? (
        <p className="bulk-settled" role="status">
          {copy.EVIDENCE_DONE(run.evidence.verified_at)}
        </p>
      ) : candidates.length === 0 ? (
        // No page in this selection has anything pdpd published still live on it, so there is
        // nothing the gate could take. Rendering the form anyway is what made this step a dead
        // end: a control with one blank option and a submit that can never enable. The way out
        // is stated instead.
        <p className="bulk-empty" role="status">
          {copy.EVIDENCE_NO_CANDIDATES}
        </p>
      ) : (
        <form className="evidence-form" onSubmit={submit}>
          <label className="bulk-label" htmlFor="evidence-page">
            {copy.EVIDENCE_PICK}
          </label>
          <p className="bulk-help">{copy.EVIDENCE_PASTE_HELP}</p>
          <select
            id="evidence-page"
            className="bulk-select"
            value={picked}
            onChange={(e) => setPicked(e.target.value)}
          >
            <option value="">—</option>
            {candidates.map((c) => (
              <option key={c.version_id} value={c.version_id}>
                {c.title ?? c.url ?? c.pdp_id}
              </option>
            ))}
          </select>

          <label className="bulk-check">
            <input
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
            />
            <span>{copy.EVIDENCE_CONFIRM}</span>
          </label>
          <p className="bulk-help">{copy.EVIDENCE_CONFIRM_HELP}</p>

          <button
            type="submit"
            className="btn btn-primary"
            disabled={!picked || !confirmed || busy}
          >
            {copy.EVIDENCE_SUBMIT}
          </button>
        </form>
      )}

      {error && (
        <p className="bulk-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

/**
 * Every gate currently refusing the run, listed (issue #82, NB-2).
 *
 * The server sends the whole list because the gates are independent: an evidence page that has gone
 * stale and a selection that has grown are two separate things to fix, and showing only the first
 * sends the merchant round the loop twice.
 *
 * **What is rendered is `blocked_codes`, not `blocked_reasons`.** The reasons are the server's own
 * sentences and they are written for a log: *"this run has no verified exemplar … before anything
 * fans out"*, *"derive its buckets before starting it"*. Rendering them verbatim — which is what
 * this component used to do — put pdpd's machinery vocabulary on the one screen a *stuck* merchant
 * reads, and named a control ("derive") the interface does not have. The code says which refusal
 * it is; `copy.blockedReason` says it in the words the rest of this surface uses.
 *
 * The list length still comes from the codes, so a refusal pdpd sends is a refusal the merchant is
 * told about, even when this build has no sentence for it (`copy.BLOCKED_UNKNOWN` says so outright
 * rather than inventing one).
 */
export function BlockedReasons({ run }: { run: BulkRun }) {
  const codes = run.blocked_codes ?? [];
  if (run.can_fan_out || codes.length === 0) return null;
  return (
    <div className="bulk-blocked" role="status">
      <h4>{copy.BLOCKED_TITLE}</h4>
      <p>{copy.BLOCKED_INTRO(codes.length)}</p>
      <ul>
        {codes.map((code, index) => (
          <li key={`${code}-${index}`}>{copy.blockedReason(code, run.resolution)}</li>
        ))}
      </ul>
    </div>
  );
}
