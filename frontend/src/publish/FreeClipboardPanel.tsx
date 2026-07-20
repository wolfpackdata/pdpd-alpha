import { useCallback, useState } from "react";

import {
  checkPaste,
  copyPackage,
  fetchClipboardHandoff,
  type CheckResult,
  type ClipboardHandoff,
} from "../api/publish";
import * as copy from "./copy";
import { PreservationReport } from "./PreservationReport";

interface Props {
  storeId: string;
  pdpId: string;
  csrfToken: string;
  /** Grey the preview out while the hand-off is on screen; un-grey on "keep working". */
  onGreyedChange?: (greyed: boolean) => void;
  onVerified?: (result: CheckResult) => void;
}

/**
 * The free clipboard path (spec 01 §8b, design 04 §B5) — where **the merchant is the publish
 * mechanism**.
 *
 * pdpd writes nothing here, so it has nothing to refuse: the safety check's findings arrive
 * first, as a warning, and the copy goes out regardless. What pdpd *can* do is check afterwards,
 * and that check is the only thing that puts a version into history. So the flow is:
 *
 *   findings → copy (platform format + paste steps) → the preview greys out with two buttons
 *   → *Keep working on this option* (un-greys, nothing recorded)
 *   → *"I pasted and launched, now check"* → pdpd reads the live page and answers honestly.
 *
 * A failed check is stated plainly and records nothing. Never a false success, and never the
 * headless "we can't verify this page" case dressed up as a failed paste — those are different
 * things and the merchant is owed the difference.
 */
export function FreeClipboardPanel({
  storeId,
  pdpId,
  csrfToken,
  onGreyedChange,
  onVerified,
}: Props) {
  const [handoff, setHandoff] = useState<ClipboardHandoff | null>(null);
  const [copied, setCopied] = useState<boolean | null>(null);
  const [check, setCheck] = useState<CheckResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const start = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const h = await fetchClipboardHandoff(storeId, pdpId, csrfToken);
      setHandoff(h);
      setCopied(await copyPackage(h.clipboard));
      onGreyedChange?.(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't get this version ready to copy.");
    } finally {
      setBusy(false);
    }
  }, [storeId, pdpId, csrfToken, onGreyedChange]);

  const keepWorking = useCallback(() => {
    setHandoff(null);
    setCheck(null);
    setCopied(null);
    onGreyedChange?.(false);
  }, [onGreyedChange]);

  const runCheck = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await checkPaste(storeId, pdpId, csrfToken);
      setCheck(r);
      if (r.verified) onVerified?.(r);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't check your live page just now.");
    } finally {
      setBusy(false);
    }
  }, [storeId, pdpId, csrfToken, onVerified]);

  if (!handoff) {
    return (
      <section className="free-publish" aria-label="Use this version on my store">
        <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void start()}>
          {copy.FREE_COPY_CTA}
        </button>
        {error && (
          <p className="publish-error" role="alert">
            {error}
          </p>
        )}
      </section>
    );
  }

  const pkg = handoff.clipboard;

  return (
    <section className="free-publish free-handoff" aria-label="Use this version on my store">
      {/* Findings first — the merchant decides with them in front of them, not after. */}
      <PreservationReport report={handoff.report} warningOnly />

      <p className="free-headline">{handoff.headline}</p>

      {copied === false && (
        <>
          <p className="publish-body" role="alert">
            {copy.FREE_COPY_FAILED}
          </p>
          <textarea className="free-fallback" readOnly value={pkg.content} aria-label="Your description" />
        </>
      )}

      <div className="free-instructions">
        <h4 className="publish-title">{copy.FREE_INSTRUCTIONS_TITLE}</h4>
        <ol>
          {pkg.instructions.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      </div>

      {!check && (
        <div className="free-actions">
          <button type="button" className="btn btn-secondary" onClick={keepWorking}>
            {handoff.keep_working_label}
          </button>
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void runCheck()}>
            {busy ? copy.FREE_CHECKING : handoff.check_label}
          </button>
        </div>
      )}
      {!check && <p className="free-hint">{copy.FREE_KEEP_WORKING_HINT}</p>}

      {check && (
        <div
          className={`free-check free-check-${check.status}`}
          role={check.settled ? undefined : "alert"}
        >
          <p className="publish-body">{check.message}</p>
          <div className="free-actions">
            {/* Always the way back to editing. It is not a retry — it is the only control that
                un-greys the preview, so removing it on a settled check strands the merchant:
                an unchanged version reads "change something first, then copy it across" while
                the control that lets them go and change something is gone. */}
            <button type="button" className="btn btn-secondary" onClick={keepWorking}>
              {handoff.keep_working_label}
            </button>
            {/* Retry only where retrying could change the answer. A settled check — the paste
                landed, or it had already landed and been recorded — is done, not an alert. */}
            {!check.settled && (
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy}
                onClick={() => void runCheck()}
              >
                {handoff.check_label}
              </button>
            )}
          </div>
        </div>
      )}

      {error && (
        <p className="publish-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
