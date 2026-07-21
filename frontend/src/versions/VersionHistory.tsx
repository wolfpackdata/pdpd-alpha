import { useCallback, useEffect, useMemo, useState } from "react";

import {
  fetchVersion,
  fetchVersions,
  revertPdp,
  type ChangedProduct,
  type RevertResult,
  type Version,
} from "../api/versions";
import { loadPdp } from "../api/editor";
import { BulkRunRevertPanel } from "./BulkRunRevertPanel";
import { openVersionPreview } from "./versionPreview";
import { RevertConfirm } from "./RevertConfirm";
import { RevertOutcome } from "./RevertOutcome";
import { VersionDiffView } from "./VersionDiffView";
import * as copy from "./copy";

export interface VersionHandoff {
  pdpId: string;
  versionId: string;
  /** The mapped field payloads of the chosen version — this becomes the editor's working copy. */
  fields: Record<string, string>;
  label: string;
}

interface Props {
  storeId: string;
  product: ChangedProduct;
  csrfToken: string;
  /** True when the editor holds work the merchant hasn't saved — gates the hand-off warning. */
  hasUnsavedWip?: boolean;
  /** Load a version into the editor as the working copy (the M2 preview contract). */
  onEditVersion?: (handoff: VersionHandoff) => void;
  /** The 3-dot metrics entry. Absent until M5 lands the tracker — then this opens it. */
  onOpenMetrics?: (pdpId: string) => void;
  /**
   * The version a hand-off arrived pointing at (the M5 → M4 direction). When the store holds it,
   * the dropdown opens **on that version** instead of on whatever is live — the whole point of
   * following "Open in Version Manager" from an attributed number. An id the store does not hold
   * is ignored rather than faked: the history falls back to the live version, which is true.
   */
  focusVersionId?: string | null;
  /** Poll interval for a batch revert job, ms. Test seam. */
  bulkPollMs?: number;
}

/**
 * One product's version history — the dropdown and everything hanging off it (spec 01 §10,
 * design 04 §D).
 *
 * **There is always a dropdown.** The baseline — how the page looked before pdpd ever touched it
 * — is captured at first edit and kept forever, so a product on this list always has at least the
 * original and one change to choose between. The dropdown is never conditionally rendered, and it
 * never hides the baseline behind a "show original" affordance: the pristine page is the thing a
 * worried merchant reaches for first.
 *
 * Per version: **Preview** (a new tab, so the merchant never loses this screen), **Revert**
 * (confirmation → the checks run invisibly), and a **3-dot menu** carrying the two entries that
 * belong to other surfaces — this product's numbers (M5) and "edit this version", which hands the
 * chosen version to the editor as the working copy.
 */
export function VersionHistory({
  storeId,
  product,
  csrfToken,
  hasUnsavedWip = false,
  onEditVersion,
  onOpenMetrics,
  focusVersionId = null,
  bulkPollMs,
}: Props) {
  const [versions, setVersions] = useState<Version[] | null>(null);
  const [selectedId, setSelectedId] = useState<string>("");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [metricsNote, setMetricsNote] = useState(false);
  const [showDiff, setShowDiff] = useState(false);
  const [compareId, setCompareId] = useState<string>("");
  const [confirming, setConfirming] = useState(false);
  const [reverting, setReverting] = useState(false);
  const [result, setResult] = useState<RevertResult | null>(null);
  const [revertError, setRevertError] = useState<string | null>(null);
  const [wipWarning, setWipWarning] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoadError(null);
    try {
      const rows = await fetchVersions(storeId, product.pdp_id);
      setVersions(rows);
      // A hand-off wins over both: the merchant asked for *that* version. Otherwise open on the
      // version that is live right now — the merchant's actual starting point.
      const focused = rows.find((v) => v.version_id === focusVersionId)?.version_id;
      const live = rows.find((v) => v.is_live);
      setSelectedId(
        (current) => focused ?? (current || live?.version_id || rows[0]?.version_id || ""),
      );
    } catch {
      setLoadError("Couldn't load this page's versions just now.");
    }
  }, [storeId, product.pdp_id, focusVersionId]);

  useEffect(() => {
    void load();
  }, [load]);

  const selected = useMemo(
    () => versions?.find((v) => v.version_id === selectedId) ?? null,
    [versions, selectedId],
  );

  // The diff's default counterpart is the live version — "what would putting this back change on
  // my page right now" is the question the merchant is actually asking.
  const liveVersion = useMemo(() => versions?.find((v) => v.is_live) ?? null, [versions]);
  const compareTarget = compareId || liveVersion?.version_id || "";

  const doRevert = useCallback(async () => {
    if (!selected) return;
    setReverting(true);
    setRevertError(null);
    try {
      const outcome = await revertPdp(storeId, product.pdp_id, selected.version_id, csrfToken);
      setResult(outcome);
      setConfirming(false);
      // A revert APPENDS, so history genuinely changed — re-read it rather than patching state.
      if (outcome.status === "published") {
        setSelectedId("");
        await load();
      }
    } catch (err) {
      setRevertError(
        err instanceof Error
          ? err.message
          : "Your live site is untouched — that request didn't complete.",
      );
    } finally {
      setReverting(false);
    }
  }, [selected, storeId, product.pdp_id, csrfToken, load]);

  // Preview shows THIS version, rendered in the merchant's own CSS in a new tab. It deliberately
  // does not link to the live product page: that page is only this version for the one row that is
  // currently live, and on every other row it would show today's copy under an older version's
  // label — the product lying about the exact thing it exists to be truthful about.
  const doPreview = useCallback(async () => {
    if (!selected) return;
    setPreviewing(true);
    setPreviewError(null);
    try {
      const [full, session] = await Promise.all([
        fetchVersion(storeId, product.pdp_id, selected.version_id),
        loadPdp(storeId, product.pdp_id),
      ]);
      const opened = openVersionPreview(full.fields.description ?? "", session.css.content, {
        label: copy.versionLabel(selected.kind, selected.provenance),
        when: copy.formatStamp(selected.live_from),
        isLive: selected.is_live,
        productTitle: product.title ?? product.sku ?? "Product page",
      });
      if (!opened) setPreviewError(copy.PREVIEW_BLOCKED);
    } catch {
      setPreviewError(copy.PREVIEW_ERROR);
    } finally {
      setPreviewing(false);
    }
  }, [selected, storeId, product.pdp_id, product.title, product.sku]);

  const handOffToEditor = useCallback(async () => {
    if (!selected || !onEditVersion) return;
    setMenuOpen(false);
    setWipWarning(false);
    try {
      const full = await fetchVersion(storeId, product.pdp_id, selected.version_id);
      onEditVersion({
        pdpId: product.pdp_id,
        versionId: selected.version_id,
        fields: full.fields,
        label: copy.versionLabel(selected.kind, selected.provenance),
      });
    } catch {
      setLoadError("Couldn't open that version in the editor just now.");
    }
  }, [selected, onEditVersion, storeId, product.pdp_id]);

  if (loadError && !versions) {
    return (
      <p className="vm-error" role="alert">
        {loadError}
      </p>
    );
  }
  if (!versions) return <p className="vm-muted">{copy.LOADING_HISTORY}</p>;

  const selectId = `versions-${product.pdp_id}`;

  return (
    <div className="vm-history" data-testid={`history-${product.pdp_id}`}>
      {/* Always a dropdown: the baseline always exists, so there is always something to choose. */}
      <div className="vm-history-picker">
        <label className="vm-label" htmlFor={selectId}>
          {copy.VERSIONS_LABEL}
        </label>
        <select
          id={selectId}
          className="vm-select"
          value={selectedId}
          onChange={(e) => {
            setSelectedId(e.target.value);
            setResult(null);
            setConfirming(false);
            setShowDiff(false);
          }}
        >
          {versions.map((v) => (
            <option key={v.version_id} value={v.version_id}>
              {optionLabel(v)}
            </option>
          ))}
        </select>
      </div>

      {selected && (
        <div className="vm-version-detail">
          <dl className="vm-facts">
            <div className="vm-fact">
              <dt>What this is</dt>
              <dd>{copy.versionLabel(selected.kind, selected.provenance)}</dd>
            </div>
            <div className="vm-fact">
              <dt>When</dt>
              <dd>{copy.formatStamp(selected.live_from)}</dd>
            </div>
            <div className="vm-fact">
              <dt>Who</dt>
              <dd>{selected.created_by ? "Someone on your team" : "pdpd"}</dd>
            </div>
            {selected.is_live && (
              <div className="vm-fact">
                <dt>Status</dt>
                <dd>
                  <span className="vm-badge vm-badge-live">{copy.LIVE_BADGE}</span>
                </dd>
              </div>
            )}
          </dl>

          {/* Bulk-run grouping is visible on the version itself: this change was part of
              something the merchant did to many pages at once, and that is the scale at which
              they will want to undo it. The run-scope revert sits directly under the tag rather
              than behind a disclosure — one extra click between "I see it was a batch" and
              "put the batch back" is a click spent re-finding the door. */}
          {selected.bulk_run_id && (
            <div className="vm-bulk" data-testid="bulk-run-tag">
              <p className="vm-bulk-tag">
                <span className="vm-badge">{copy.bulkRunLabel(selected.bulk_run_id)}</span>
              </p>
              <BulkRunRevertPanel
                storeId={storeId}
                bulkRunId={selected.bulk_run_id}
                csrfToken={csrfToken}
                pollMs={bulkPollMs}
                onFinished={() => void load()}
              />
            </div>
          )}

          {selected.tags.length > 0 && (
            <p className="vm-tags">
              <span className="vm-label">{copy.TAGS_LABEL}</span>
              {selected.tags.map((tag) => (
                <span key={tag} className="vm-badge vm-badge-tag">
                  {tag}
                </span>
              ))}
            </p>
          )}

          {/* --- the row actions -------------------------------------------------------- */}
          <div className="vm-actions">
            <button
              type="button"
              className="btn btn-secondary"
              title={copy.PREVIEW_HINT}
              disabled={previewing}
              onClick={() => void doPreview()}
            >
              {previewing ? copy.PREVIEW_LOADING : copy.PREVIEW}
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                setResult(null);
                setConfirming(true);
              }}
              disabled={selected.is_live}
              title={selected.is_live ? "This version is already live on your store." : undefined}
            >
              {copy.REVERT}
            </button>

            <div className="vm-menu">
              <button
                type="button"
                className="btn btn-secondary vm-menu-trigger"
                aria-label={copy.MORE_ACTIONS}
                aria-expanded={menuOpen}
                onClick={() => setMenuOpen((v) => !v)}
              >
                ⋯
              </button>
              {menuOpen && (
                <ul className="vm-menu-items" role="menu">
                  <li role="none">
                    <button
                      type="button"
                      role="menuitem"
                      className="vm-menu-item"
                      onClick={() => {
                        setMenuOpen(false);
                        if (onOpenMetrics) onOpenMetrics(product.pdp_id);
                        else setMetricsNote(true);
                      }}
                    >
                      {copy.GO_TO_METRICS}
                    </button>
                  </li>
                  <li role="none">
                    <button
                      type="button"
                      role="menuitem"
                      className="vm-menu-item"
                      disabled={!onEditVersion}
                      title={copy.EDIT_THIS_VERSION_HINT}
                      onClick={() => {
                        // The unsaved-working-copy warning [PROPOSED — delegated edge case]:
                        // loading a version replaces the editor's working copy, so a merchant
                        // mid-edit is asked first. With nothing unsaved there is nothing to
                        // warn about, and an unconditional prompt would just train the reflex.
                        if (hasUnsavedWip) {
                          setMenuOpen(false);
                          setWipWarning(true);
                        } else {
                          void handOffToEditor();
                        }
                      }}
                    >
                      {copy.EDIT_THIS_VERSION}
                    </button>
                  </li>
                </ul>
              )}
            </div>

            <button
              type="button"
              className="vm-linkbtn"
              onClick={() => setShowDiff((v) => !v)}
              disabled={!compareTarget || compareTarget === selected.version_id}
            >
              {showDiff ? copy.HIDE_DIFF : copy.SHOW_DIFF}
            </button>
          </div>

          {metricsNote && <p className="vm-muted vm-note">{copy.METRICS_PLACEHOLDER}</p>}

          {wipWarning && (
            <div className="vm-confirm" role="dialog" aria-label={copy.UNSAVED_WIP_TITLE}>
              <h4 className="vm-confirm-title">{copy.UNSAVED_WIP_TITLE}</h4>
              <p className="vm-confirm-body">{copy.UNSAVED_WIP_BODY}</p>
              <div className="vm-confirm-actions">
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => void handOffToEditor()}
                >
                  {copy.UNSAVED_WIP_CTA}
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setWipWarning(false)}
                >
                  {copy.REVERT_CANCEL}
                </button>
              </div>
            </div>
          )}

          {showDiff && compareTarget && compareTarget !== selected.version_id && (
            <div className="vm-diff-wrap">
              <label className="vm-label" htmlFor={`compare-${product.pdp_id}`}>
                {copy.DIFF_COMPARE_TO}
              </label>
              <select
                id={`compare-${product.pdp_id}`}
                className="vm-select"
                value={compareTarget}
                onChange={(e) => setCompareId(e.target.value)}
              >
                {versions
                  .filter((v) => v.version_id !== selected.version_id)
                  .map((v) => (
                    <option key={v.version_id} value={v.version_id}>
                      {optionLabel(v)}
                    </option>
                  ))}
              </select>
              <VersionDiffView
                storeId={storeId}
                pdpId={product.pdp_id}
                fromVersionId={selected.version_id}
                toVersionId={compareTarget}
              />
            </div>
          )}

          {confirming && (
            <RevertConfirm
              title={copy.REVERT_CONFIRM_TITLE}
              body={copy.REVERT_CONFIRM_BODY}
              cta={copy.REVERT_CONFIRM_CTA}
              busy={reverting}
              busyLabel={copy.REVERTING}
              onConfirm={() => void doRevert()}
              onCancel={() => setConfirming(false)}
            />
          )}

          {previewError && (
            <p className="vm-error" role="alert">
              {previewError}
            </p>
          )}
          {revertError && (
            <p className="vm-error" role="alert">
              {revertError}
            </p>
          )}
          {result && <RevertOutcome result={result} onDismiss={() => setResult(null)} />}
        </div>
      )}
    </div>
  );
}

/** One dropdown entry: what it is, when, and — when it matters — that it is the live one. */
function optionLabel(v: Version): string {
  const parts = [copy.formatStamp(v.live_from), copy.versionLabel(v.kind, v.provenance)];
  if (v.is_live) parts.push(copy.LIVE_BADGE);
  if (v.bulk_run_id) parts.push(copy.bulkRunLabel(v.bulk_run_id));
  if (v.tags.length > 0) parts.push(v.tags.join(", "));
  return parts.join(" · ");
}
