import type { RevertResult } from "../api/versions";
import { PreservationReport } from "../publish/PreservationReport";
import * as copy from "./copy";

interface Props {
  result: RevertResult;
  /** Re-read the live page after a your-page-changed refusal. */
  onReloadLive?: () => void;
  onDismiss?: () => void;
}

/**
 * What came back from a revert.
 *
 * Every one of these is an *outcome the merchant acts on*, not an error to swallow — which is why
 * the API layer resolves them rather than throwing. The ordering of each message is design 01 §6's
 * two-register rule: on anything that didn't work, the state of the store comes first and the
 * explanation second, because "is my storefront broken right now" is the only question a merchant
 * has in that moment.
 *
 * The success case says the quiet part out loud: the older wording is live **and** it was added to
 * the top of the history. A merchant who thinks reverting deleted the versions in between will not
 * trust the surface with anything else.
 */
export function RevertOutcome({ result, onReloadLive, onDismiss }: Props) {
  if (result.status === "published") {
    return (
      <section className="vm-outcome vm-outcome-ok" aria-label={copy.REVERT_SUCCESS_TITLE}>
        <h4 className="vm-outcome-title">{copy.REVERT_SUCCESS_TITLE}</h4>
        <p className="vm-outcome-body">{copy.REVERT_SUCCESS_BODY}</p>
        {onDismiss && (
          <button type="button" className="btn btn-secondary" onClick={onDismiss}>
            Close
          </button>
        )}
      </section>
    );
  }

  if (result.status === "already_reverted") {
    return (
      <section className="vm-outcome vm-outcome-ok" aria-label={copy.ALREADY_REVERTED_TITLE}>
        <h4 className="vm-outcome-title">{copy.ALREADY_REVERTED_TITLE}</h4>
        <p className="vm-outcome-body">{copy.ALREADY_REVERTED_BODY}</p>
      </section>
    );
  }

  if (result.status === "your_page_changed") {
    return (
      <section className="vm-outcome vm-outcome-warn" aria-label={copy.PAGE_CHANGED_TITLE}>
        <h4 className="vm-outcome-title">{copy.PAGE_CHANGED_TITLE}</h4>
        <p className="vm-outcome-body">{copy.PAGE_CHANGED_BODY}</p>
        {onReloadLive && (
          <button type="button" className="btn btn-secondary" onClick={onReloadLive}>
            Show me what&apos;s live now
          </button>
        )}
      </section>
    );
  }

  if (result.status === "write_consent_required") {
    return (
      <section className="vm-outcome vm-outcome-warn" aria-label={copy.CONSENT_REQUIRED_TITLE}>
        <h4 className="vm-outcome-title">{copy.CONSENT_REQUIRED_TITLE}</h4>
        <p className="vm-outcome-body">{copy.CONSENT_REQUIRED_BODY}</p>
      </section>
    );
  }

  // Everything left is a refusal: a safety block, a builder/headless refusal, an auto-revert
  // after a bad read-back, or a failed push. All of them share one fact worth leading with —
  // the live page was not changed.
  const blocked = result.status === "judge_blocked";
  return (
    <section
      className="vm-outcome vm-outcome-blocked"
      aria-label={blocked ? copy.REVERT_BLOCKED_TITLE : copy.REVERT_FAILED_TITLE}
    >
      <h4 className="vm-outcome-title">
        {blocked ? copy.REVERT_BLOCKED_TITLE : copy.REVERT_FAILED_TITLE}
      </h4>
      <p className="vm-outcome-body">{blocked ? copy.REVERT_BLOCKED_BODY : result.message}</p>
      {result.report && <PreservationReport report={result.report} />}
    </section>
  );
}
