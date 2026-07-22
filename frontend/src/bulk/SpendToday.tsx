import { useCallback, useEffect, useState } from "react";

import { fetchUsage, type Usage } from "../api/bulk";
import * as copy from "./copy";
import "./bulk.css";

interface Props {
  storeId: string;
  /** Bumped by the surfaces that spend money, so the indicator re-reads without polling. */
  refreshKey?: number;
  onOpenUsage?: () => void;
}

/**
 * *"Today's spend always visible"* (spec 01 §15) — the topbar indicator.
 *
 * It shows one measured figure and the limit it is measured against. When the store has pre-bought
 * credit inside the window, the pair *"spent $4.00 of $2.00"* is legitimate but reads as broken, so
 * the indicator carries a short flag ({@link copy.FUNDED_BADGE}) and routes to Usage, where the
 * full sentence lives. The badge deliberately does not try to be the explanation — a tooltip-sized
 * version of that sentence would either be wrong or be a tooltip nobody reads.
 *
 * If the read fails the indicator renders nothing. A spend figure is the last thing that should be
 * guessed at, and "—" beside a limit is a number a merchant would take for zero.
 */
export function SpendToday({ storeId, refreshKey = 0, onOpenUsage }: Props) {
  const [usage, setUsage] = useState<Usage | null>(null);

  const load = useCallback(async () => {
    try {
      setUsage(await fetchUsage(storeId));
    } catch {
      setUsage(null);
    }
  }, [storeId]);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  if (!usage) return null;

  const funded = copy.needsFundedExplanation(usage.daily);
  const body = (
    <>
      <span className="spend-today-label">{copy.SPEND_TODAY_LABEL}</span>
      <span className="spend-today-figure">{copy.spendTodaySummary(usage)}</span>
      {funded && <span className="spend-today-badge">{copy.FUNDED_BADGE}</span>}
    </>
  );

  if (!onOpenUsage) {
    return (
      <div className="spend-today" aria-label={copy.SPEND_TODAY_LABEL}>
        {body}
      </div>
    );
  }
  return (
    <button
      type="button"
      className="spend-today spend-today-button"
      onClick={onOpenUsage}
      aria-label={copy.SPEND_TODAY_LABEL}
    >
      {body}
    </button>
  );
}
