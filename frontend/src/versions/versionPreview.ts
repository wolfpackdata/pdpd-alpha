// Preview of ONE stored version, opened in its own tab (spec 01 §10, design 05 §4).
//
// The Version Manager's Preview has to show **the version the merchant selected** — not the live
// page. Those are the same document only for the version that happens to be live right now, and
// on every other row the live page is a different page entirely. Showing today's storefront under
// the label "Preview" on a two-month-old version would be the product lying about the one thing it
// exists to be truthful about, so the preview renders the version's own stored fields.
//
// It renders them the way the editor does — the merchant's own stylesheet and nothing else, per
// the exactly-as-live contract `SandboxFrame` implements. A separate tab has no shadow root to
// isolate with, so isolation here is that the document contains *only* the merchant's CSS and
// markup: no pdpd chrome, no pdpd classes, no script of pdpd's.

/** The banner is pdpd chrome, so it lives outside the merchant's markup and carries no CSS of theirs. */
export interface VersionPreviewMeta {
  /** What this version is, in merchant words — e.g. "Before pdpd (original)". */
  label: string;
  /** When it went live, already formatted for a merchant. */
  when: string;
  /** True when this version is the one currently on the storefront. */
  isLive: boolean;
  productTitle: string;
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/**
 * The standalone preview document for one version.
 *
 * Pure, so the escaping and the "this is a preview, not your live page" banner are assertable
 * without opening a window. The banner is not decoration: a merchant looking at a full-page render
 * of their own product in their own CSS has *no other cue* that they are not looking at their live
 * store, and acting on that confusion is exactly the mistake this surface must not invite.
 */
export function versionPreviewDocument(html: string, css: string, meta: VersionPreviewMeta): string {
  const status = meta.isLive
    ? "This is what is on your store right now."
    : "This is an older version — it is NOT what your store is showing right now.";
  return [
    "<!doctype html>",
    '<html lang="en"><head><meta charset="utf-8">',
    `<title>${escapeHtml(meta.productTitle)} — ${escapeHtml(meta.label)}</title>`,
    // pdpd's banner styles are scoped to the banner's own id so they cannot reach the merchant's
    // markup below, and the merchant's stylesheet is emitted after them so it always wins.
    "<style>",
    "#pdpd-preview-banner{font:14px/1.5 system-ui,sans-serif;background:#1f2933;color:#fff;",
    "padding:12px 16px;margin:0 0 16px}",
    "#pdpd-preview-banner strong{display:block;font-size:15px}",
    "#pdpd-preview-banner .pdpd-warn{color:#ffd166}",
    "</style>",
    `<style>${css}</style>`,
    "</head><body>",
    '<div id="pdpd-preview-banner">',
    `<strong>${escapeHtml(meta.label)}</strong>`,
    `<span${meta.isLive ? "" : ' class="pdpd-warn"'}>${escapeHtml(status)}</span>`,
    ` <span>Published ${escapeHtml(meta.when)}.</span>`,
    "</div>",
    html,
    "</body></html>",
  ].join("");
}

/** Open the preview in a new tab. Returns false when the browser blocked the popup. */
export function openVersionPreview(
  html: string,
  css: string,
  meta: VersionPreviewMeta,
  open: typeof window.open = window.open.bind(window),
): boolean {
  const tab = open("", "_blank", "noopener");
  if (!tab) return false;
  tab.document.write(versionPreviewDocument(html, css, meta));
  tab.document.close();
  return true;
}
