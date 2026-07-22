import { useCallback, useEffect, useState } from "react";

import { fetchUsage, type CapWindow, type Usage } from "../api/bulk";
import * as copy from "./copy";
import "./bulk.css";

interface Props {
  storeId: string;
  refreshKey?: number;
}

/**
 * One window's row: spent, the limit it is measured against, and — when there is one — the funded
 * part that accounts for the difference.
 *
 * The three figures are laid out so the sentence is readable **without** the merchant doing
 * arithmetic: `spent_display`, `cap_display` and `funded_display` all arrive from the server as
 * formatted strings, and nothing in this component subtracts, adds or compares them. That is the
 * point — a client-side "remaining" would be a second source of truth for money.
 */
function Window({ win, label }: { win: CapWindow; label: string }) {
  const funded = copy.needsFundedExplanation(win);
  return (
    <section className={funded ? "usage-window usage-window-funded" : "usage-window"}>
      <h4 className="usage-window-title">{label}</h4>
      <p className="usage-figure">
        <strong>{win.spent_display}</strong>
        <span className="usage-of"> of </span>
        <strong>{win.cap_display}</strong>
      </p>
      {funded && (
        <p className="usage-funded">
          <span className="usage-funded-badge">{copy.FUNDED_BADGE}</span>
          <span className="usage-funded-figure">{win.funded_display}</span>
        </p>
      )}
      {/* The whole explanation, in one place. It is rendered for every window — with no funding it
          is the plain sentence, so the merchant never learns a layout that only appears when
          something looks odd. */}
      <p className="usage-explanation">{copy.spendAgainstLimit(win)}</p>
    </section>
  );
}

/**
 * The Usage section of settings (spec 01 §15): *"spend today / month-to-date, against which caps,
 * on what"*.
 *
 * "On what" is a fixed sentence rather than a breakdown, because a breakdown would have to be
 * derived here and pdpd's meter has exactly one unit: one product page published in a bulk run.
 * Saying that plainly is more honest than a pie chart of one slice.
 */
export function UsageSection({ storeId, refreshKey = 0 }: Props) {
  const [usage, setUsage] = useState<Usage | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setUsage(await fetchUsage(storeId));
      setError(null);
    } catch {
      setError(copy.LOAD_ERROR);
    }
  }, [storeId]);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  if (error) return <p className="bulk-error">{error}</p>;
  if (!usage) return <p className="bulk-loading">{copy.LOADING}</p>;

  return (
    <div className="usage-section">
      <header className="usage-header">
        <h3>{copy.USAGE_TITLE}</h3>
        <p className="usage-subtitle">{copy.USAGE_SUBTITLE}</p>
      </header>

      {usage.caps_removed ? (
        <div className="usage-no-limit" role="status">
          <h4>{copy.USAGE_NO_LIMIT_TITLE}</h4>
          <p>{copy.USAGE_NO_LIMIT_BODY}</p>
        </div>
      ) : (
        <div className="usage-windows">
          <Window win={usage.daily} label={copy.USAGE_TODAY} />
          <Window win={usage.monthly} label={copy.USAGE_MONTH} />
        </div>
      )}

      <p className="usage-balance">
        {copy.USAGE_BALANCE(usage.balance_display)}{" "}
        <span className="usage-balance-help">{copy.USAGE_BALANCE_HELP}</span>
      </p>
      {/* `pages_affordable` is null when the limit is off. Absent, never a large invented number. */}
      {usage.pages_affordable != null && (
        <p className="usage-affordable">{copy.PAGES_AFFORDABLE(usage.pages_affordable)}</p>
      )}
      <p className="usage-on-what">{copy.USAGE_ON_WHAT}</p>
    </div>
  );
}
