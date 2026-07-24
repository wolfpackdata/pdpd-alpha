import { useEffect, useState } from "react";

import {
  fetchBulkRevertJob,
  fetchChangedProducts,
  fetchVersion,
  fetchVersions,
  isJobFinished,
  revertBulkRun,
  revertPdp,
  type BulkRevertJob,
  type ChangedProduct,
  type Version,
  type VersionContent,
} from "../../api/versions";
import { jobStateCopy, revertOutcomeCopy, versionKindCopy } from "../copy";

interface Props {
  storeId: string;
  csrf: string;
}

/**
 * The PDP file-browser (ADR 0005): browse the pages pdpd has changed; the **live** version opens
 * the live page in a new tab; **past** versions render in-app, **view-only** (no edit affordance
 * exists on this surface). Revert — the sole mobile write — is offered here for one page and, when
 * a version belongs to a bulk run, for the **whole run** (a background job polled to completion).
 */
export function MobilePdps({ storeId, csrf }: Props) {
  const [products, setProducts] = useState<ChangedProduct[] | null>(null);
  const [openPdp, setOpenPdp] = useState<ChangedProduct | null>(null);

  useEffect(() => {
    let live = true;
    fetchChangedProducts(storeId, { limit: 50 })
      .then((p) => live && setProducts(p.products))
      .catch(() => live && setProducts([]));
    return () => {
      live = false;
    };
  }, [storeId]);

  if (openPdp) {
    return (
      <PdpDetail
        storeId={storeId}
        csrf={csrf}
        product={openPdp}
        onBack={() => setOpenPdp(null)}
      />
    );
  }

  return (
    <div className="m-screen">
      <ul className="m-list" aria-label="Changed products">
        {products?.map((p) => (
          <li key={p.pdp_id} className="m-card">
            <button type="button" className="m-card__head" onClick={() => setOpenPdp(p)}>
              <span className="m-card__title">{p.title ?? p.sku ?? p.pdp_id}</span>
              <span className="m-tagline">
                {p.change_count} {p.change_count === 1 ? "change" : "changes"}
              </span>
            </button>
            {p.url && (
              <a className="m-linkrow" href={p.url} target="_blank" rel="noreferrer">
                Open live page ↗
              </a>
            )}
          </li>
        ))}
      </ul>
      {products?.length === 0 && <p className="m-muted m-pad">pdpd hasn't changed any pages yet.</p>}
      {products === null && <p className="m-muted m-pad">Loading…</p>}
    </div>
  );
}

function PdpDetail({
  storeId,
  csrf,
  product,
  onBack,
}: {
  storeId: string;
  csrf: string;
  product: ChangedProduct;
  onBack: () => void;
}) {
  const [versions, setVersions] = useState<Version[] | null>(null);
  const [viewing, setViewing] = useState<VersionContent | null>(null);
  const [outcome, setOutcome] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [batch, setBatch] = useState<BulkRevertJob | null>(null);

  const reload = () =>
    fetchVersions(storeId, product.pdp_id)
      .then(setVersions)
      .catch(() => setVersions([]));

  useEffect(() => {
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [storeId, product.pdp_id]);

  async function doRevert(v: Version) {
    setBusy(true);
    setOutcome(null);
    try {
      const res = await revertPdp(storeId, product.pdp_id, v.version_id, csrf);
      setOutcome(revertOutcomeCopy(res.status));
      await reload();
    } catch {
      setOutcome("The revert couldn't be completed. Nothing on the live page was changed.");
    } finally {
      setBusy(false);
    }
  }

  async function doBatchRevert(runId: string) {
    setBusy(true);
    setOutcome(null);
    try {
      let job = await revertBulkRun(storeId, runId, csrf);
      setBatch(job);
      // Poll the background job to a terminal state (spec 06 §3).
      for (let i = 0; i < 60 && !isJobFinished(job); i++) {
        await new Promise((r) => setTimeout(r, 1000));
        job = await fetchBulkRevertJob(storeId, runId);
        setBatch(job);
      }
    } catch {
      setOutcome("The batch couldn't start. Your live store is untouched.");
    } finally {
      setBusy(false);
    }
  }

  async function view(v: Version) {
    const content = await fetchVersion(storeId, product.pdp_id, v.version_id).catch(() => null);
    setViewing(content);
  }

  return (
    <div className="m-screen">
      <button type="button" className="m-back" onClick={onBack}>
        ← All pages
      </button>
      <h2 className="m-h2">{product.title ?? product.sku ?? product.pdp_id}</h2>
      {product.url && (
        <a className="m-linkrow" href={product.url} target="_blank" rel="noreferrer">
          Open live page ↗
        </a>
      )}

      {outcome && (
        <p className="m-callout" role="status">
          {outcome}
        </p>
      )}
      {batch && (
        <p className="m-callout" role="status" data-testid="batch-status">
          Batch revert — {jobStateCopy(batch.state)}: {batch.reverted} reverted,{" "}
          {batch.already_reverted} already, {batch.failed} need review.
        </p>
      )}

      <ul className="m-list" aria-label="Version history">
        {versions?.map((v) => (
          <li key={v.version_id} className="m-card">
            <div className="m-card__head m-card__head--static">
              <span className="m-card__title">
                {versionKindCopy(v.kind, v.provenance)}
                {v.is_live ? " · live" : ""}
              </span>
              <span className="m-tagline">{new Date(v.created_at).toLocaleString()}</span>
            </div>
            <div className="m-actions">
              {v.is_live && product.url ? (
                <a className="m-btn m-btn--secondary m-btn--sm" href={product.url} target="_blank" rel="noreferrer">
                  Open live ↗
                </a>
              ) : (
                <button
                  type="button"
                  className="m-btn m-btn--secondary m-btn--sm"
                  onClick={() => void view(v)}
                >
                  View
                </button>
              )}
              {!v.is_live && (v.kind === "baseline" || v.kind === "published") && (
                <button
                  type="button"
                  className="m-btn m-btn--primary m-btn--sm"
                  disabled={busy}
                  onClick={() => void doRevert(v)}
                >
                  Revert to this
                </button>
              )}
              {v.bulk_run_id && (
                <button
                  type="button"
                  className="m-btn m-btn--danger m-btn--sm"
                  disabled={busy}
                  onClick={() => void doBatchRevert(v.bulk_run_id as string)}
                >
                  Revert whole run
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
      {versions === null && <p className="m-muted m-pad">Loading…</p>}

      {viewing && (
        <div className="m-viewer" role="dialog" aria-label="Version contents (view only)">
          <div className="m-viewer__bar">
            <span>View only — {versionKindCopy(viewing.kind, viewing.provenance)}</span>
            <button type="button" className="m-back" onClick={() => setViewing(null)}>
              Close
            </button>
          </div>
          {Object.entries(viewing.fields).map(([field, value]) => (
            <section key={field} className="m-viewer__field">
              <h3>{field}</h3>
              <div className="m-viewer__body" dangerouslySetInnerHTML={{ __html: value }} />
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
