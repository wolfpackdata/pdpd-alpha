import { useEffect, useMemo, useState } from "react";

import {
  fetchStoreMetrics,
  MetricsForbiddenError,
  TRACKER_KPIS,
  WINDOWS,
  type StoreMetricsPage,
} from "../../api/metrics";
import {
  formatDelta,
  formatValue,
  kpiLabel,
  resolveRowCells,
  windowLabel,
  type KpiCell,
} from "../../metrics/cells";
import { trackedReasonCopy } from "../copy";

interface Props {
  storeId: string;
}

/**
 * The reporting viewer (ADR 0005): catalog metrics over the tier's tracked-SKU population (R8),
 * a trailing window with Δ% vs baseline, and per-SKU detail on tap. Reuses the desktop metrics
 * client and the honest cell formatters — a missing figure is *never* a fabricated 0% (issue #71),
 * and a 403 is the admin-visibility split (spec 08 §6), rendered as "ask an admin", not an error.
 */
export function MobileReporting({ storeId }: Props) {
  const [window, setWindow] = useState<string>(WINDOWS[0]);
  const [page, setPage] = useState<StoreMetricsPage | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [openPdp, setOpenPdp] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setPage(null);
    setForbidden(false);
    setError(null);
    fetchStoreMetrics(storeId, { window, limit: 50 })
      .then((p) => live && setPage(p))
      .catch((err: unknown) => {
        if (!live) return;
        if (err instanceof MetricsForbiddenError) setForbidden(true);
        else setError("Couldn't load your reporting just now.");
      });
    return () => {
      live = false;
    };
  }, [storeId, window]);

  if (forbidden) {
    return (
      <div className="m-pad">
        <p className="m-muted">
          Reporting is an admin view. Ask an admin on this store to grant you access.
        </p>
      </div>
    );
  }

  return (
    <div className="m-screen">
      <div className="m-windowpicker" role="tablist" aria-label="Trailing window">
        {WINDOWS.map((w) => (
          <button
            key={w}
            type="button"
            role="tab"
            aria-selected={w === window}
            className={`m-chip${w === window ? " m-chip--active" : ""}`}
            onClick={() => setWindow(w)}
          >
            {windowLabel(w)}
          </button>
        ))}
      </div>

      {error && (
        <p className="m-error m-pad" role="alert">
          {error}
        </p>
      )}

      {page && (
        <p className="m-muted m-pad" data-testid="population">
          {page.total.toLocaleString()} tracked {page.total === 1 ? "product" : "products"} ·
          showing {page.rows.length}
        </p>
      )}

      <ul className="m-list" aria-label="Tracked products">
        {page?.rows.map((row) => {
          const cells = resolveRowCells(row, TRACKER_KPIS);
          return (
            <li key={row.pdp_id} className="m-card">
              <button
                type="button"
                className="m-card__head"
                aria-expanded={openPdp === row.pdp_id}
                onClick={() => setOpenPdp((cur) => (cur === row.pdp_id ? null : row.pdp_id))}
              >
                <span className="m-card__title">{row.title ?? row.sku ?? row.pdp_id}</span>
                <span className="m-tagline">{trackedReasonCopy(row.tracked_reason)}</span>
              </button>
              <div className="m-kpis">
                {cells.map((cell) => (
                  <MetricCell key={cell.kpi} cell={cell} />
                ))}
              </div>
              {openPdp === row.pdp_id && <PerSkuDetail row={row} cells={cells} />}
            </li>
          );
        })}
      </ul>

      {page && page.rows.length === 0 && (
        <p className="m-muted m-pad">No tracked products in this window yet.</p>
      )}
    </div>
  );
}

function MetricCell({ cell }: { cell: KpiCell }) {
  const value = formatValue(cell.current, cell.kpi);
  return (
    <div className="m-kpi">
      <span className="m-kpi__label">{kpiLabel(cell.kpi)}</span>
      <span className="m-kpi__value">{value ?? "—"}</span>
      <span
        className={`m-kpi__delta m-kpi__delta--${cell.state === "ok" ? "ok" : "gap"}`}
        title={cell.reason ?? undefined}
      >
        {cell.state === "ok" && cell.deltaPct !== null ? formatDelta(cell.deltaPct) : "—"}
      </span>
    </div>
  );
}

function PerSkuDetail({
  row,
  cells,
}: {
  row: StoreMetricsPage["rows"][number];
  cells: KpiCell[];
}) {
  const liveUrl = row.url;
  const gaps = useMemo(() => cells.filter((c) => c.state !== "ok"), [cells]);
  return (
    <div className="m-detail">
      <dl className="m-detail__grid">
        {cells.map((cell) => (
          <div key={cell.kpi} className="m-detail__row">
            <dt>{kpiLabel(cell.kpi)} vs baseline</dt>
            <dd>
              {cell.state === "ok" && cell.deltaPct !== null ? (
                formatDelta(cell.deltaPct)
              ) : (
                <span className="m-muted">{cell.reason ?? "not enough data"}</span>
              )}
            </dd>
          </div>
        ))}
      </dl>
      {gaps.length > 0 && (
        <p className="m-muted m-tiny">
          Blank figures are gaps in what the platform reported — never counted as zero.
        </p>
      )}
      {liveUrl && (
        <a className="m-btn m-btn--secondary m-btn--sm" href={liveUrl} target="_blank" rel="noreferrer">
          Open live page
        </a>
      )}
    </div>
  );
}
