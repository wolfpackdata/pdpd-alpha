import "./StoreSwitcher.css";

/**
 * Store switcher — STUB (component inventory §1). The real one lists stores with tier badges
 * and collapses to a label for a single store; catalog data lands in a later unit. This
 * placeholder holds the topbar slot and its grammar so the authenticated shell is complete.
 */
export function StoreSwitcher() {
  return (
    <button type="button" className="store-switcher" disabled aria-label="Store switcher (stub)">
      <span className="store-name">No store connected</span>
      <span className="store-caret" aria-hidden="true">
        ▾
      </span>
    </button>
  );
}
