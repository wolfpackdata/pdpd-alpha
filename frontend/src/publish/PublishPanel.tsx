import { useCallback, useEffect, useState } from "react";

import {
  fetchPreflight,
  grantWriteConsent,
  publishPdp,
  type PublishPreflight,
  type PublishResult,
} from "../api/publish";
import * as copy from "./copy";
import { PreservationReport } from "./PreservationReport";

interface Props {
  storeId: string;
  pdpId: string;
  csrfToken: string;
  /** The store-account email the write authorization must match (the identity check, spec 01 §1). */
  storeEmail: string;
  onPublished?: (result: PublishResult) => void;
  /** Open the field-mapping screen — the route out of the precondition block. */
  onOpenMapping?: (mappingPath: string) => void;
  /** Re-read the live page after a your-page-changed refusal. */
  onReloadLive?: () => void;
}

/**
 * The paid publish surface (spec 01 §8a, design 04 §B4/§B5).
 *
 * Ordered the way the decisions actually gate each other:
 *
 * 1. **The mapping precondition.** pdpd never assumes where a field lives, so an unmapped write
 *    target blocks the button and routes to the mapping screen — a block with a way out, not a
 *    disabled control with no explanation.
 * 2. **Write authorization** (D-013), asked at the first publish attempt and framed as the
 *    deliberate act it is.
 * 3. **The safety check.** A pass publishes. A soft finding warns and publishes — it is a
 *    warning, not a veto — and clears in one click. A hard fail **blocks**, and the only way
 *    past it is a per-product override that makes the user type the phrase out and say why.
 *    That hostility is the design: it must never become a reflex, and it is never bulk.
 * 4. **The outcomes.** your-page-changed re-presents rather than erroring; a success shows the
 *    filed record of what changed.
 */
export function PublishPanel({
  storeId,
  pdpId,
  csrfToken,
  storeEmail,
  onPublished,
  onOpenMapping,
  onReloadLive,
}: Props) {
  const [preflight, setPreflight] = useState<PublishPreflight | null>(null);
  const [result, setResult] = useState<PublishResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showConsent, setShowConsent] = useState(false);
  const [overrideOpen, setOverrideOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [reason, setReason] = useState("");
  const [showDiff, setShowDiff] = useState(false);
  const [softAccepted, setSoftAccepted] = useState(false);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const pf = await fetchPreflight(storeId);
        if (!cancelled) setPreflight(pf);
      } catch {
        /* the publish attempt surfaces its own precondition error */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [storeId]);

  const run = useCallback(
    async (override?: { reason: string; typed_confirmation: string }) => {
      setBusy(true);
      setError(null);
      try {
        const r = await publishPdp(storeId, pdpId, csrfToken, override);
        setResult(r);
        if (r.status === "write_consent_required") setShowConsent(true);
        if (r.status === "published") {
          setOverrideOpen(false);
          onPublished?.(r);
        }
      } catch (e) {
        setError(
          e instanceof Error
            ? e.message
            : "Your live site is untouched — that request didn't complete.",
        );
      } finally {
        setBusy(false);
      }
    },
    [storeId, pdpId, csrfToken, onPublished],
  );

  async function onAuthorize() {
    setBusy(true);
    setError(null);
    try {
      await grantWriteConsent(storeId, csrfToken, storeEmail);
      setShowConsent(false);
      setPreflight((p) => (p ? { ...p, write_consent_granted: true } : p));
      await run();
    } catch (e) {
      setError(e instanceof Error ? e.message : "That authorization didn't go through.");
    } finally {
      setBusy(false);
    }
  }

  // --- the precondition block ------------------------------------------------------------------
  if (preflight && !preflight.can_publish) {
    return (
      <section className="publish-panel publish-blocked" aria-label="Publish">
        <h3 className="publish-title">{copy.MAPPING_BLOCK_TITLE}</h3>
        <p className="publish-body">{preflight.blocked_reason}</p>
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => onOpenMapping?.(preflight.mapping_path)}
        >
          {copy.MAPPING_BLOCK_CTA}
        </button>
      </section>
    );
  }

  const report = result?.report ?? null;
  const softFail = report?.outcome === "soft_fail";
  const hardFail = result?.status === "judge_blocked";
  const published = result?.status === "published";

  return (
    <section className="publish-panel" aria-label="Publish">
      {!published && (
        <button type="button" className="btn btn-primary publish-cta" disabled={busy} onClick={() => void run()}>
          {busy ? copy.PUBLISHING : copy.PUBLISH_CTA}
        </button>
      )}

      {/* Write authorization — its own moment, never folded into the publish click. */}
      {showConsent && (
        <div className="publish-consent" role="alertdialog" aria-label="Authorize publishing">
          <h3 className="publish-title">{copy.CONSENT_TITLE}</h3>
          <p className="publish-body">{copy.CONSENT_BODY}</p>
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void onAuthorize()}>
            {copy.CONSENT_CTA}
          </button>
        </div>
      )}

      {report && !softAccepted && <PreservationReport report={report} />}

      {/* Soft fail: warned, and cleared in one click.
          The publish pipeline does not stop on a soft fail — a soft finding is a warning, not a
          veto, so the page is already live by the time this renders. Presenting the click as a
          gate would be exactly the reassurance theater design principle 2 forbids, so it reads
          as what it is: an acknowledgement, one click, nothing further written. */}
      {softFail && !softAccepted && (
        <button
          type="button"
          className="btn btn-secondary"
          disabled={busy}
          onClick={() => setSoftAccepted(true)}
        >
          {copy.SOFT_ACCEPT_CTA}
        </button>
      )}

      {/* Hard fail: blocked. The override is per-product, typed out, and reasoned. */}
      {hardFail && report?.allow_publish_anyway && (
        <div className="publish-override">
          {!overrideOpen ? (
            <button type="button" className="btn btn-quiet" onClick={() => setOverrideOpen(true)}>
              {copy.OVERRIDE_CTA}
            </button>
          ) : (
            <div className="publish-override-form">
              <p className="publish-body">{copy.OVERRIDE_PROMPT}</p>
              <label className="publish-label" htmlFor="override-reason">
                {copy.OVERRIDE_REASON_LABEL}
              </label>
              <input
                id="override-reason"
                className="publish-input"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
              <label className="publish-label" htmlFor="override-typed">
                Type {copy.OVERRIDE_PHRASE}
              </label>
              <input
                id="override-typed"
                className="publish-input"
                value={typed}
                onChange={(e) => setTyped(e.target.value)}
              />
              <button
                type="button"
                className="btn btn-danger"
                disabled={busy || typed !== copy.OVERRIDE_PHRASE || reason.trim().length === 0}
                onClick={() => void run({ reason, typed_confirmation: typed })}
              >
                {copy.OVERRIDE_CTA}
              </button>
            </div>
          )}
        </div>
      )}

      {/* Your page changed — re-present, never an error. */}
      {result?.status === "your_page_changed" && (
        <div className="publish-conflict" role="alert">
          <h3 className="publish-title">{copy.YOUR_PAGE_CHANGED_TITLE}</h3>
          <p className="publish-body">{result.conflict_reason ?? copy.YOUR_PAGE_CHANGED_BODY}</p>
          <button type="button" className="btn btn-secondary" onClick={() => onReloadLive?.()}>
            {copy.YOUR_PAGE_CHANGED_RELOAD}
          </button>
        </div>
      )}

      {/* Everything else the sequence can return: the message already leads with the store's state. */}
      {result &&
        ["auto_reverted", "push_failed", "refused_builder", "refused_headless"].includes(
          result.status,
        ) && (
          <p className="publish-refusal" role="alert">
            {result.message}
          </p>
        )}

      {/* Success: the filed record of what changed — shown on request (the user opts into it). */}
      {published && (
        <div className="publish-success">
          <h3 className="publish-title">{copy.SUCCESS_TITLE}</h3>
          <p className="publish-body">{copy.SUCCESS_BODY}</p>
          {result?.diff_ref && (
            <>
              <button type="button" className="btn btn-quiet" onClick={() => setShowDiff((v) => !v)}>
                {copy.SHOW_CHANGES}
              </button>
              {showDiff && (
                <p className="publish-diff-ref" data-testid="filed-diff">
                  Saved with this version: {result.diff_ref}
                </p>
              )}
            </>
          )}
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
