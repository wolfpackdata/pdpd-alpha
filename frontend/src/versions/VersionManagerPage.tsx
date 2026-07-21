import { Fragment, useCallback, useEffect, useState } from "react";

import { fetchAuthSession } from "../api/editor";
import { fetchChangedProducts, type ChangedProduct } from "../api/versions";
import { VersionHistory, type VersionHandoff } from "./VersionHistory";
import * as copy from "./copy";
import "./versions.css";

/**
 * What a hand-off into this surface carries: the page it is about, and — when the caller was
 * looking at one — the version it is about. The identifier is a **prop**, not a React `key`:
 * remounting the page would land the merchant on the same unfiltered list they were trying to
 * skip past, which is exactly the bug this replaced (issue #72).
 */
export interface VersionManagerFocus {
  pdpId: string;
  versionId?: string | null;
}

interface Props {
  storeId: string;
  /** The PDP (and optionally the version) a hand-off arrived pointing at. */
  focus?: VersionManagerFocus | null;
  /** True when the editor holds unsaved work — gates the hand-off warning on "edit this version". */
  hasUnsavedWip?: boolean;
  /** Hand a chosen version to the editor as the working copy (the M2 preview contract). */
  onEditVersion?: (handoff: VersionHandoff) => void;
  /** M5's tracker. Until it lands the 3-dot entry says so honestly instead of going nowhere. */
  onOpenMetrics?: (pdpId: string) => void;
  /** The empty state's way out — the editor invitation (design 04 §D). */
  onOpenEditor?: () => void;
  /** Poll interval for a batch revert job, ms. Test seam. */
  bulkPollMs?: number;
}

/**
 * The Version Manager (spec 01 §10, design 04 §D, design 05 §3) — the desktop surface over the
 * version store.
 *
 * The list is the product's honesty check: it shows **only products pdpd has changed**, and
 * membership is decided by the version store rather than the catalog, so this screen can never
 * claim a change pdpd has no record of. A store where pdpd has published nothing gets the empty
 * state and an invitation to the editor — not an empty table implying something went missing.
 *
 * A row expands into that page's versions. Everything destructive-looking below that point is
 * append-only underneath: putting a version back re-publishes it and adds a new entry, so nothing
 * a merchant does on this screen can remove a version from history.
 */
export function VersionManagerPage({
  storeId,
  focus = null,
  hasUnsavedWip,
  onEditVersion,
  onOpenMetrics,
  onOpenEditor,
  bulkPollMs,
}: Props) {
  const [products, setProducts] = useState<ChangedProduct[] | null>(null);
  const [total, setTotal] = useState(0);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [expanded, setExpanded] = useState<string | null>(focus?.pdpId ?? null);
  const [csrfToken, setCsrfToken] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const s = await fetchAuthSession();
        if (!cancelled) setCsrfToken(s.csrf_token);
      } catch {
        /* the revert route surfaces its own auth error */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const load = useCallback(async () => {
    setError(null);
    try {
      const page = await fetchChangedProducts(storeId, { q: search || undefined });
      setProducts(page.products);
      setTotal(page.total);
    } catch {
      setProducts([]);
      setError(copy.LIST_ERROR);
    }
  }, [storeId, search]);

  useEffect(() => {
    void load();
  }, [load]);

  const focusPdpId = focus?.pdpId ?? null;
  const focusVersionId = focus?.versionId ?? null;

  // A hand-off lands on the page it named: its history opens, and any search that would have
  // hidden it is dropped — a filtered-out row would put the merchant back on a list, which is the
  // outcome following the link was meant to avoid.
  useEffect(() => {
    if (!focusPdpId) return;
    setExpanded(focusPdpId);
    setQuery("");
    setSearch("");
  }, [focusPdpId, focusVersionId]);

  if (products === null) {
    return (
      <div className="version-manager">
        <p className="vm-muted">{copy.LOADING_LIST}</p>
      </div>
    );
  }

  // The empty state distinguishes "pdpd hasn't changed anything yet" from "your search found
  // nothing" — collapsing them would tell a merchant with a typo that their history is gone.
  const neverChanged = products.length === 0 && !search;

  return (
    <div className="version-manager">
      <header className="vm-header">
        <h2 className="vm-title">{copy.PAGE_TITLE}</h2>
        <p className="vm-subtitle">{copy.PAGE_SUBTITLE}</p>
      </header>

      {!neverChanged && (
        <form
          className="vm-search"
          onSubmit={(e) => {
            e.preventDefault();
            setSearch(query.trim());
            setExpanded(null);
          }}
        >
          <label className="vm-label" htmlFor="vm-search-input">
            {copy.SEARCH_LABEL}
          </label>
          <input
            id="vm-search-input"
            className="vm-input"
            type="search"
            value={query}
            placeholder={copy.SEARCH_PLACEHOLDER}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button type="submit" className="btn btn-secondary">
            Search
          </button>
        </form>
      )}

      {error && (
        <p className="vm-error" role="alert">
          {error}
        </p>
      )}

      {neverChanged ? (
        <section className="vm-empty">
          <h3 className="vm-empty-title">{copy.EMPTY_TITLE}</h3>
          <p className="vm-empty-body">{copy.EMPTY_BODY}</p>
          {onOpenEditor && (
            <button type="button" className="btn btn-primary" onClick={onOpenEditor}>
              {copy.EMPTY_CTA}
            </button>
          )}
        </section>
      ) : products.length === 0 ? (
        <p className="vm-muted">{copy.SEARCH_EMPTY}</p>
      ) : (
        <table className="vm-table">
          <caption className="vm-caption">
            {total === 1 ? "1 changed product" : `${total} changed products`}
          </caption>
          <thead>
            <tr>
              <th scope="col">{copy.COL_PRODUCT}</th>
              <th scope="col">{copy.COL_SKU}</th>
              <th scope="col">{copy.COL_LAST_CHANGED}</th>
              <th scope="col" className="vm-num">
                {copy.COL_CHANGES}
              </th>
              <th scope="col">
                <span className="vm-sr-only">{copy.COL_VERSIONS}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {products.map((product) => {
              const open = expanded === product.pdp_id;
              return (
                // A Fragment, not `<>`: the expanded history is a sibling `<tr>`, and a table
                // body cannot hold a wrapper element between it and its rows.
                <Fragment key={product.pdp_id}>
                  <tr className={open ? "vm-row vm-row-open" : "vm-row"}>
                    <td>
                      <span className="vm-product-title">
                        {product.title ?? product.sku ?? "Product page"}
                      </span>
                      {product.url && (
                        <a
                          className="vm-livelink"
                          href={product.url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {copy.VIEW_LIVE} ↗
                        </a>
                      )}
                    </td>
                    <td className="vm-sku">{product.sku ?? "—"}</td>
                    <td>{copy.formatDay(product.last_changed_at)}</td>
                    <td className="vm-num">{product.change_count}</td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        aria-expanded={open}
                        onClick={() => setExpanded(open ? null : product.pdp_id)}
                      >
                        {open ? "Hide versions" : copy.COL_VERSIONS}
                      </button>
                    </td>
                  </tr>
                  {open && (
                    <tr className="vm-history-row">
                      <td colSpan={5}>
                        <VersionHistory
                          storeId={storeId}
                          product={product}
                          csrfToken={csrfToken}
                          hasUnsavedWip={hasUnsavedWip}
                          onEditVersion={onEditVersion}
                          onOpenMetrics={onOpenMetrics}
                          focusVersionId={
                            product.pdp_id === focusPdpId ? focusVersionId : null
                          }
                          bulkPollMs={bulkPollMs}
                        />
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      )}
    </div>
  );
}
