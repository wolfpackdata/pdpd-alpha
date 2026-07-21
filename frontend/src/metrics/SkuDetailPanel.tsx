import { useEffect, useState } from "react";

import {
  MetricsForbiddenError,
  TRACKER_KPIS,
  fetchPdpMetrics,
  type PdpMetrics,
  type WindowDelta,
} from "../api/metrics";
import { fetchVersions, type Version } from "../api/versions";
import { formatDelta, formatValue, resolveWindowCells, windowLabel } from "./cells";
import * as copy from "./copy";

interface Props {
  storeId: string;
  pdpId: string;
  /** The window the tracker is showing — the detail opens on the same one. */
  window: string;
  onClose: () => void;
  /** The M4 hand-off: open this page (or a specific version) in the Version Manager. */
  onOpenVersionManager?: (pdpId: string, versionId?: string) => void;
  /** Test seams. */
  initialMetrics?: PdpMetrics;
  initialVersions?: Version[];
}

/**
 * The per-SKU detail (issue #66): the **baseline** every Δ% on the tracker is measured against,
 * each window's mirrored figures beside it, and the **version timeline** that says which version
 * was live while those numbers were earned — linking straight into the Version Manager (M4).
 *
 * The attribution section is where this surface earns its keep. pdpd cannot split a platform's
 * single window aggregate across versions, so when a window's trailing interval spans a publish it
 * says **mixed** and shows how long each version was live, rather than crediting one of them. That
 * refusal is the honest answer, and it is stated in words, not implied by a missing row.
 */
export function SkuDetailPanel({
  storeId,
  pdpId,
  window,
  onClose,
  onOpenVersionManager,
  initialMetrics,
  initialVersions,
}: Props) {
  const [metrics, setMetrics] = useState<PdpMetrics | null>(initialMetrics ?? null);
  const [versions, setVersions] = useState<Version[]>(initialVersions ?? []);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (initialMetrics) return;
    let cancelled = false;
    void (async () => {
      try {
        const m = await fetchPdpMetrics(storeId, pdpId);
        if (!cancelled) setMetrics(m);
      } catch (err) {
        if (!cancelled) {
          setError(
            err instanceof MetricsForbiddenError ? copy.FORBIDDEN_BODY : copy.LOAD_ERROR,
          );
        }
      }
      try {
        const v = await fetchVersions(storeId, pdpId);
        if (!cancelled) setVersions(v);
      } catch {
        /* the timeline degrades to the attribution segments alone — never to a guess */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [storeId, pdpId, initialMetrics]);

  return (
    <aside className="mt-detail" aria-label="SKU metrics detail">
      <div className="mt-detail-head">
        <div>
          <h2>{metrics?.sku ?? "SKU"}</h2>
          {metrics?.title && <p className="mt-detail-title">{metrics.title}</p>}
        </div>
        <button type="button" onClick={onClose} aria-label="Close SKU detail">
          ×
        </button>
      </div>

      {error && (
        <p className="mt-error" role="alert">
          {error}
        </p>
      )}
      {!metrics && !error && <p className="mt-muted">{copy.LOADING}</p>}

      {metrics && (
        <>
          <section aria-label="Baseline">
            <h3>Baseline</h3>
            {metrics.baseline.captured ? (
              <p className="mt-muted">
                Captured {metrics.baseline.captured_at?.slice(0, 10)} — the pre-edit numbers every
                Δ% below is measured against.
              </p>
            ) : (
              <div className="mt-gap-block" role="status">
                <strong>{copy.NO_BASELINE_TITLE}</strong>
                <p>{copy.NO_BASELINE_BODY}</p>
              </div>
            )}
            {metrics.tracked ? (
              <p className="mt-muted">
                Tracked since {metrics.tracked_since?.slice(0, 10)} (
                {metrics.tracked_reason === "pdpd_published"
                  ? "published through pdpd"
                  : "sold in window"}
                ).
              </p>
            ) : (
              <p className="mt-muted">Not in the measured population right now.</p>
            )}
          </section>

          {metrics.windows.map((wd) => (
            <WindowSection
              key={wd.window}
              wd={wd}
              versions={versions}
              highlight={wd.window === window}
              onOpenVersionManager={
                onOpenVersionManager
                  ? (versionId) => onOpenVersionManager(pdpId, versionId)
                  : undefined
              }
            />
          ))}
        </>
      )}
    </aside>
  );
}

function WindowSection({
  wd,
  versions,
  highlight,
  onOpenVersionManager,
}: {
  wd: WindowDelta;
  versions: Version[];
  highlight: boolean;
  onOpenVersionManager?: (versionId: string) => void;
}) {
  const cells = resolveWindowCells(wd, [...TRACKER_KPIS, "conversion_rate"]);
  const byId = new Map(versions.map((v) => [v.version_id, v]));

  return (
    <section
      aria-label={`Window ${wd.window}`}
      className={highlight ? "mt-window is-current" : "mt-window"}
    >
      <h3>{windowLabel(wd.window)}</h3>
      {wd.has_observation ? (
        <p className="mt-muted">
          {copy.SOURCE_REPORT(wd.source_report_id ?? "—", wd.observed_at?.slice(0, 10) ?? "—")}
        </p>
      ) : (
        <p className="mt-gap">
          {copy.NOT_ENOUGH_DATA} — {copy.NO_OBSERVATION_REASON}
        </p>
      )}

      <table className="mt-detail-table">
        <thead>
          <tr>
            <th scope="col">KPI</th>
            <th scope="col">Now</th>
            <th scope="col">Baseline</th>
            <th scope="col">Δ%</th>
          </tr>
        </thead>
        <tbody>
          {cells.map((cell) => {
            const now = formatValue(cell.current, cell.kpi);
            const base = formatValue(cell.baseline, cell.kpi);
            return (
              <tr key={cell.kpi}>
                <th scope="row">{cell.label}</th>
                <td>{now ?? <span className="mt-gap">{copy.UNAVAILABLE}</span>}</td>
                <td>{base ?? <span className="mt-gap">{copy.UNAVAILABLE}</span>}</td>
                <td>
                  {cell.state === "ok" && cell.deltaPct !== null ? (
                    formatDelta(cell.deltaPct)
                  ) : (
                    <span className="mt-gap">{cell.reason}</span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>

      <h4>Version timeline</h4>
      {wd.attribution.segments.length === 0 ? (
        <p className="mt-gap">{copy.UNKNOWN_ATTRIBUTION}</p>
      ) : (
        <>
          {wd.attribution.mixed && (
            <p className="mt-gap" role="note">
              {copy.MIXED_WINDOW}
            </p>
          )}
          <ol className="mt-timeline">
            {wd.attribution.segments.map((seg) => {
              const version = byId.get(seg.version_id);
              return (
                <li key={seg.version_id}>
                  <span className="mt-timeline-kind">{seg.kind}</span>
                  <span className="mt-timeline-span">
                    {seg.overlap_start.slice(0, 10)} → {seg.overlap_end.slice(0, 10)} (
                    {Math.round(seg.fraction * 100)}% of the window)
                  </span>
                  {version?.is_live && <span className="mt-timeline-live">live now</span>}
                  {onOpenVersionManager && (
                    <button type="button" onClick={() => onOpenVersionManager(seg.version_id)}>
                      Open in Version Manager
                    </button>
                  )}
                </li>
              );
            })}
          </ol>
        </>
      )}
    </section>
  );
}
