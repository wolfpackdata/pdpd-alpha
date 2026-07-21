import {
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type SortingState,
  type VisibilityState,
} from "@tanstack/react-table";
import { useCallback, useEffect, useMemo, useState } from "react";

import {
  MetricsForbiddenError,
  TRACKER_KPIS,
  fetchStoreMetrics,
  type Attribution,
  type StoreMetricsRow,
} from "../api/metrics";
import {
  WINDOW_BUTTONS,
  deltaArrow,
  deltaDirection,
  formatDelta,
  formatValue,
  kpiLabel,
  resolveRowCells,
  sortValue,
  windowLabel,
  type KpiCell,
} from "./cells";
import * as copy from "./copy";
import { SkuDetailPanel } from "./SkuDetailPanel";
import {
  HOT_FILTERS,
  OPS,
  RULE_FIELDS,
  TRACKED_REASONS,
  applyRules,
  fieldType,
  matchesSearch,
  ruleActive,
  type HotFilter,
  type Rule,
  type RuleField,
} from "./rules";
import "./metrics.css";

/** One table row: identity, the resolved KPI cells, and the provenance of the numbers. */
export interface TrackerRow {
  pdpId: string;
  sku: string | null;
  title: string | null;
  url: string | null;
  trackedReason: string | null;
  hasObservation: boolean;
  observedAt: string | null;
  sourceReportId: string | null;
  attribution: Attribution;
  cells: Record<string, KpiCell | undefined>;
}

function toTrackerRow(row: StoreMetricsRow): TrackerRow {
  const cells: Record<string, KpiCell> = {};
  for (const cell of resolveRowCells(row, TRACKER_KPIS)) cells[cell.kpi] = cell;
  return {
    pdpId: row.pdp_id,
    sku: row.sku,
    title: row.title,
    url: row.url,
    trackedReason: row.tracked_reason,
    hasObservation: row.current_observed_at != null,
    observedAt: row.current_observed_at,
    sourceReportId: row.current_source_report_id,
    attribution: row.attribution,
    cells,
  };
}

const IDENTITY_COLUMNS: { id: string; label: string; defaultOn: boolean }[] = [
  { id: "sku", label: "SKU", defaultOn: true },
  { id: "title", label: "Item title", defaultOn: true },
  { id: "live", label: "Live listing", defaultOn: true },
  { id: "tracked_reason", label: "Tracked because", defaultOn: false },
  { id: "observed_at", label: "Last mirrored", defaultOn: false },
];

/**
 * How many rolled-up rows one load pulls down — the API's own ceiling.
 *
 * Build 1 loads a single page and does its sorting/filtering in the browser, which is honest only
 * as long as the surface says so: past this many tracked SKUs the footer stops claiming the page is
 * the catalog and states the measured population separately (issue #71). Real paging is a later
 * unit, and it is a bigger change than a count — client-side sort over a server-paged population
 * would silently turn "biggest decliners" into "biggest decliners on this page".
 */
const PAGE_LIMIT = 200;

interface Props {
  storeId: string;
  /** Open the Version Manager on a page (optionally on a specific version) — the M4 hand-off. */
  onOpenVersionManager?: (pdpId: string, versionId?: string) => void;
  /**
   * The PDP a hand-off arrived pointing at (the M4 → M5 direction): the detail panel opens on
   * that SKU rather than dropping the merchant on the catalog-wide table (issue #72).
   *
   * Read **at mount only** — the shell renders one workspace at a time, so a hand-off always
   * arrives with this page freshly mounted. It is deliberately not re-applied while mounted: an
   * effect that did would have been unreachable code claiming a behaviour nothing could exercise.
   */
  focusPdpId?: string | null;
}

/**
 * The **metrics tracker** (FR-7, spec 01 §12, design 05 §E1; issue #66) — the sortable, filterable,
 * windowed table over everything pdpd measures, following the ruled sketch
 * `docs/design/references/sketches/metrics-tracker.html`.
 *
 * The screen's whole job is to be *trustworthy*, which mostly means being willing to say nothing.
 * pdpd mirrors the platform's own reports and is never the system of record for them (FR-7), so
 * every cell here is one of two things: a figure the platform actually reported, or a stated gap
 * with its reason. There is no branch in this file that produces `0%`, `—`, or a blank where a
 * number is unknown — "not enough data yet" is a real state and it is spelled out.
 *
 * Sorting inherits the same rule via `sortUndefined: "last"`: a SKU with no figure sinks to the
 * bottom **in both directions**, because an absence is not a small number.
 */
export function MetricsTrackerPage({
  storeId,
  onOpenVersionManager,
  focusPdpId = null,
}: Props) {
  const [window, setWindow] = useState("30d");
  const [rows, setRows] = useState<StoreMetricsRow[] | null>(null);
  /** The server's measured population for the window — never inferred from `rows.length`. */
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);

  const [sorting, setSorting] = useState<SortingState>([{ id: "revenue", desc: true }]);
  const [search, setSearch] = useState("");
  const [hot, setHot] = useState<HotFilter | null>(null);
  const [rules, setRules] = useState<Rule[]>([]);
  const [filterOpen, setFilterOpen] = useState(false);
  const [columnsOpen, setColumnsOpen] = useState(false);
  const [selected, setSelected] = useState<string | null>(focusPdpId);
  const [columnVisibility, setColumnVisibility] = useState<VisibilityState>(() =>
    Object.fromEntries(IDENTITY_COLUMNS.map((c) => [c.id, c.defaultOn])),
  );

  const load = useCallback(async () => {
    setError(null);
    setForbidden(false);
    try {
      const page = await fetchStoreMetrics(storeId, { window, limit: PAGE_LIMIT });
      setRows(page.rows);
      // The population comes from the server's count. `page.rows.length` is how much pdpd is
      // holding, which is a different fact and is never allowed to stand in for this one.
      setTotal(page.total);
    } catch (err) {
      if (err instanceof MetricsForbiddenError) {
        setForbidden(true);
        setRows([]);
        setTotal(0);
        return;
      }
      setRows([]);
      setTotal(0);
      setError(copy.LOAD_ERROR);
    }
  }, [storeId, window]);

  useEffect(() => {
    void load();
  }, [load]);

  const allRows = useMemo(() => (rows ?? []).map(toTrackerRow), [rows]);

  const filtered = useMemo(() => {
    const bySearch = allRows.filter((r) => matchesSearch(r, search));
    return applyRules(bySearch, rules) as TrackerRow[];
  }, [allRows, search, rules]);

  const columns = useMemo<ColumnDef<TrackerRow>[]>(() => {
    const identity: ColumnDef<TrackerRow>[] = [
      {
        id: "sku",
        header: "SKU",
        accessorFn: (r) => r.sku ?? "",
        cell: (ctx) => (
          <button
            type="button"
            className="mt-sku-btn"
            onClick={() => setSelected(ctx.row.original.pdpId)}
          >
            {ctx.row.original.sku ?? "(no SKU)"}
          </button>
        ),
      },
      {
        id: "title",
        header: "Item title",
        accessorFn: (r) => r.title ?? "",
        cell: (ctx) => <span className="mt-title">{ctx.row.original.title ?? "—"}</span>,
      },
      {
        id: "live",
        header: "Live",
        enableSorting: false,
        cell: (ctx) =>
          ctx.row.original.url ? (
            <a
              className="mt-live-link"
              href={ctx.row.original.url}
              target="_blank"
              rel="noreferrer"
              aria-label={`View live listing for ${ctx.row.original.title ?? ctx.row.original.sku ?? "this SKU"}`}
            >
              ↗
            </a>
          ) : null,
      },
      {
        id: "tracked_reason",
        header: "Tracked because",
        accessorFn: (r) => r.trackedReason ?? "",
        cell: (ctx) =>
          ctx.row.original.trackedReason === "pdpd_published"
            ? "published through pdpd"
            : ctx.row.original.trackedReason === "sold_window"
              ? "sold in window"
              : "—",
      },
      {
        id: "observed_at",
        header: "Last mirrored",
        accessorFn: (r) => r.observedAt ?? undefined,
        sortUndefined: "last",
        cell: (ctx) =>
          ctx.row.original.observedAt ? (
            ctx.row.original.observedAt.slice(0, 10)
          ) : (
            <span className="mt-gap">{copy.NOT_ENOUGH_DATA}</span>
          ),
      },
    ];

    const metric: ColumnDef<TrackerRow>[] = [];
    for (const kpi of TRACKER_KPIS) {
      metric.push({
        id: kpi,
        header: kpiLabel(kpi),
        // `undefined` — not 0 — is what an absent figure sorts as, so it lands last either way.
        accessorFn: (r) => sortValue(r.cells[kpi], "value") ?? undefined,
        sortUndefined: "last",
        meta: { numeric: true, group: true },
        cell: (ctx) => <ValueCell cell={ctx.row.original.cells[kpi]} kpi={kpi} />,
      });
      metric.push({
        id: `d_${kpi}`,
        header: "Δ%",
        accessorFn: (r) => sortValue(r.cells[kpi], "delta") ?? undefined,
        sortUndefined: "last",
        meta: { numeric: true },
        cell: (ctx) => <DeltaCell cell={ctx.row.original.cells[kpi]} />,
      });
    }
    return [...identity, ...metric];
  }, []);

  const table = useReactTable({
    data: filtered,
    columns,
    state: { sorting, columnVisibility },
    onSortingChange: (updater) => {
      setSorting(updater);
      setHot(null); // a manual sort releases a hot filter's sort, exactly as the sketch rules
    },
    onColumnVisibilityChange: setColumnVisibility,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  const sorted = table.getRowModel().rows;
  const visible = hot === "top50" ? sorted.slice(0, 50) : sorted;

  const toggleHot = (name: HotFilter) => {
    if (hot === name) {
      setHot(null);
      return;
    }
    setHot(name);
    const { sort } = HOT_FILTERS[name];
    setSorting([sort]);
  };

  const activeRuleCount = rules.filter(ruleActive).length;
  /** The store is bigger than what pdpd is holding — the footer must not conflate the two. */
  const partial = total > allRows.length;

  if (rows === null) {
    return (
      <div className="metrics-tracker">
        <p className="mt-muted">{copy.LOADING}</p>
      </div>
    );
  }

  if (forbidden) {
    return (
      <div className="metrics-tracker">
        <div className="mt-empty" role="status">
          <h2>{copy.FORBIDDEN_TITLE}</h2>
          <p>{copy.FORBIDDEN_BODY}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="metrics-tracker">
      <div className="mt-head">
        <h1>{copy.PAGE_TITLE}</h1>
        <span className="mt-sub">{copy.DELTA_NOTE(windowLabel(window))}</span>
        <span className="mt-spacer" />
        <span className="mt-win-label">Window</span>
        <div className="mt-win-toggle" role="group" aria-label="Metric window">
          {Object.entries(WINDOW_BUTTONS).map(([key, label]) => (
            <button
              key={key}
              type="button"
              className={key === window ? "is-active" : undefined}
              aria-pressed={key === window}
              onClick={() => setWindow(key)}
            >
              {label}
            </button>
          ))}
          {/* The sketch offers a 2-year window; the platform's reports do not go that wide, and
              pdpd will not extrapolate one. Offered, disabled, and explained. */}
          <button type="button" disabled title={copy.WINDOW_2Y_UNAVAILABLE}>
            {copy.WINDOW_2Y_LABEL}
          </button>
        </div>
      </div>

      <div className="mt-toolbar">
        {(Object.keys(HOT_FILTERS) as HotFilter[]).map((key) => (
          <button
            key={key}
            type="button"
            className={hot === key ? "mt-chip is-active" : "mt-chip"}
            aria-pressed={hot === key}
            onClick={() => toggleHot(key)}
          >
            {HOT_FILTERS[key].label}
          </button>
        ))}
        <span className="mt-spacer" />
        <label className="mt-search">
          <span className="visually-hidden">Search the table</span>
          <input
            type="text"
            placeholder="Find SKU or title…"
            aria-label="Search the table"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
        <button
          type="button"
          className="mt-tool-btn"
          aria-expanded={filterOpen}
          onClick={() => setFilterOpen((v) => !v)}
        >
          Filter{activeRuleCount > 0 ? <span className="mt-badge">{activeRuleCount}</span> : null}
        </button>
        <button
          type="button"
          className="mt-tool-btn"
          aria-expanded={columnsOpen}
          onClick={() => setColumnsOpen((v) => !v)}
        >
          Columns
        </button>
      </div>

      {columnsOpen && (
        <div className="mt-panel" aria-label="Identity columns">
          <p className="mt-panel-title">Identity columns</p>
          {IDENTITY_COLUMNS.map((c) => (
            <label key={c.id} className="mt-col-opt">
              <input
                type="checkbox"
                checked={columnVisibility[c.id] !== false}
                onChange={(e) =>
                  setColumnVisibility((prev) => ({ ...prev, [c.id]: e.target.checked }))
                }
              />
              {c.label}
            </label>
          ))}
          <p className="mt-panel-note">
            Metric columns (Revenue · Units · Visitors, each with Δ%) always show and follow the
            window above.
          </p>
        </div>
      )}

      {filterOpen && (
        <div className="mt-panel" aria-label="Filter rules">
          <p className="mt-panel-title">Filter rules — all must match</p>
          {rules.length === 0 && <p className="mt-panel-note">No rules yet — add one below.</p>}
          {rules.map((rule, idx) => (
            <RuleRow
              key={idx}
              rule={rule}
              index={idx}
              onChange={(next) =>
                setRules((prev) => prev.map((r, i) => (i === idx ? next : r)))
              }
              onRemove={() => setRules((prev) => prev.filter((_, i) => i !== idx))}
            />
          ))}
          <div className="mt-panel-actions">
            <button
              type="button"
              onClick={() =>
                setRules((prev) => [...prev, { field: "title", op: "contains", value: "" }])
              }
            >
              + Add rule
            </button>
            <button type="button" onClick={() => setRules([])}>
              Clear all
            </button>
          </div>
        </div>
      )}

      {error && (
        <p className="mt-error" role="alert">
          {error}
        </p>
      )}

      {partial && (
        <p className="mt-partial" role="status">
          {copy.PARTIAL_LOAD_NOTE(allRows.length, total)}
        </p>
      )}

      {allRows.length === 0 ? (
        <div className="mt-empty" role="status">
          <h2>{copy.EMPTY_POPULATION_TITLE}</h2>
          <p>{copy.EMPTY_POPULATION_BODY}</p>
        </div>
      ) : (
        <div className="mt-table-wrap">
          <table aria-label="SKU metrics">
            <thead>
              <tr>
                {table.getHeaderGroups()[0].headers.map((header) => {
                  const canSort = header.column.getCanSort();
                  const dir = header.column.getIsSorted();
                  return (
                    <th
                      key={header.id}
                      scope="col"
                      aria-sort={
                        !canSort ? undefined : dir === "asc" ? "ascending" : dir === "desc" ? "descending" : "none"
                      }
                      className={
                        (header.column.columnDef.meta as { numeric?: boolean } | undefined)?.numeric
                          ? "num"
                          : undefined
                      }
                    >
                      {canSort ? (
                        <button type="button" onClick={header.column.getToggleSortingHandler()}>
                          {flexRender(header.column.columnDef.header, header.getContext())}
                          {dir === "asc" ? " ▲" : dir === "desc" ? " ▼" : ""}
                        </button>
                      ) : (
                        flexRender(header.column.columnDef.header, header.getContext())
                      )}
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {visible.map((row) => (
                <tr key={row.id}>
                  {row.getVisibleCells().map((cell) => (
                    <td
                      key={cell.id}
                      className={
                        (cell.column.columnDef.meta as { numeric?: boolean } | undefined)?.numeric
                          ? "num"
                          : undefined
                      }
                    >
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </td>
                  ))}
                </tr>
              ))}
              {visible.length === 0 && (
                <tr>
                  <td colSpan={table.getVisibleLeafColumns().length} className="mt-empty-row">
                    {copy.EMPTY_FILTERED}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      <div className="mt-foot">
        <span>
          {partial
            ? copy.FOOTER_PARTIAL(visible.length, allRows.length, total)
            : copy.FOOTER_ALL_LOADED(visible.length, total)}
          {hot === "top50" ? " (top 50)" : ""}
        </span>
        <span>Window: {windowLabel(window)}</span>
        <span className="mt-spacer" />
        <span>{copy.MIRROR_NOTE}</span>
      </div>

      {selected && (
        <SkuDetailPanel
          storeId={storeId}
          pdpId={selected}
          window={window}
          onClose={() => setSelected(null)}
          onOpenVersionManager={onOpenVersionManager}
        />
      )}
    </div>
  );
}

/** A mirrored value, or the reason there isn't one. Never both, and never neither. */
function ValueCell({ cell, kpi }: { cell: KpiCell | undefined; kpi: string }) {
  if (!cell || cell.state === "unavailable") {
    return (
      <span className="mt-gap" title={cell?.reason ?? undefined}>
        {copy.UNAVAILABLE}
      </span>
    );
  }
  const text = formatValue(cell.current, kpi);
  if (text === null) {
    return (
      <span className="mt-gap" title={cell.reason ?? undefined}>
        {copy.NOT_ENOUGH_DATA}
      </span>
    );
  }
  return <span className="mt-value">{text}</span>;
}

/** The Δ% cell: arrow + signed percentage, or a stated gap. Positive green, negative coral. */
function DeltaCell({ cell }: { cell: KpiCell | undefined }) {
  if (!cell || cell.state !== "ok" || cell.deltaPct === null) {
    const label = !cell || cell.state === "unavailable" ? copy.UNAVAILABLE : copy.NOT_ENOUGH_DATA;
    return (
      <span className="mt-gap" title={cell?.reason ?? undefined}>
        {label}
      </span>
    );
  }
  const dir = deltaDirection(cell.deltaPct);
  return (
    <span className={`mt-delta is-${dir}`}>
      <span className="mt-arrow" aria-hidden="true">
        {deltaArrow(dir)}
      </span>
      {formatDelta(cell.deltaPct)}
    </span>
  );
}

function RuleRow({
  rule,
  index,
  onChange,
  onRemove,
}: {
  rule: Rule;
  index: number;
  onChange: (next: Rule) => void;
  onRemove: () => void;
}) {
  const type = fieldType(rule.field);
  return (
    <div className="mt-rule">
      <span className="mt-joiner">{index === 0 ? "where" : "and"}</span>
      <label>
        <span className="visually-hidden">Field</span>
        <select
          aria-label={`Rule ${index + 1} field`}
          value={rule.field}
          onChange={(e) => {
            const field = e.target.value as RuleField;
            onChange({ field, op: OPS[fieldType(field)][0], value: "" });
          }}
        >
          {RULE_FIELDS.map((f) => (
            <option key={f.key} value={f.key}>
              {f.label}
            </option>
          ))}
        </select>
      </label>
      <label>
        <span className="visually-hidden">Operator</span>
        <select
          aria-label={`Rule ${index + 1} operator`}
          value={rule.op}
          onChange={(e) => onChange({ ...rule, op: e.target.value as Rule["op"], value: "" })}
        >
          {OPS[type].map((op) => (
            <option key={op} value={op}>
              {op}
            </option>
          ))}
        </select>
      </label>
      {rule.op !== "is positive" && rule.op !== "is negative" ? (
        type === "reason" ? (
          <select
            aria-label={`Rule ${index + 1} value`}
            value={rule.value}
            onChange={(e) => onChange({ ...rule, value: e.target.value })}
          >
            <option value="">choose…</option>
            {TRACKED_REASONS.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
        ) : (
          <input
            aria-label={`Rule ${index + 1} value`}
            type={type === "text" ? "text" : "number"}
            value={rule.value}
            onChange={(e) => onChange({ ...rule, value: e.target.value })}
          />
        )
      ) : null}
      <button type="button" aria-label={`Remove rule ${index + 1}`} onClick={onRemove}>
        ×
      </button>
    </div>
  );
}
