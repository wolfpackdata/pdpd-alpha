// The mobile surface (ADR 0005, spec 06 §2). The mobile view is its **own route group** in the
// one SPA — never a responsive collapse of the desktop panels — reached at the `/m` path, which
// is also the PWA's `start_url`/`scope`. Two things live here:
//
// 1. **Route detection.** `isMobileRoute()` decides, from the URL, whether this document is the
//    mobile route group. main.tsx branches on it: the desktop shell is *never* mounted on `/m`,
//    and the mobile shell is never mounted anywhere else.
// 2. **The surface header.** `installMobileSurface()` stamps `X-PDPD-Surface: mobile` on every
//    request the mobile app makes, so the **server-side** scope (pdpd.auth.surface) governs what
//    the phone can reach. The same endpoints as desktop, mobile-scoped — not a parallel API.

export const SURFACE_HEADER = "X-PDPD-Surface";
export const MOBILE_SURFACE = "mobile";

/** The mobile route group's path prefix — the PWA installs against this, desktop never serves it. */
export const MOBILE_ROUTE_PREFIX = "/m";

/** Is the current document the mobile route group? Checked once at boot by main.tsx. */
export function isMobileRoute(pathname: string = window.location.pathname): boolean {
  return pathname === MOBILE_ROUTE_PREFIX || pathname.startsWith(`${MOBILE_ROUTE_PREFIX}/`);
}

let installed = false;

/**
 * Stamp `X-PDPD-Surface: mobile` on every `fetch` the mobile app issues (idempotent).
 *
 * A global interceptor rather than a per-call header so a screen that reuses a desktop API module
 * (metrics, versions, revert) is still, unavoidably, a *mobile-surface* request — the scope can
 * never be bypassed by forgetting a header on one call. Desktop never installs this, so its
 * requests carry no surface header and default to `desktop` server-side.
 */
export function installMobileSurface(fetchImpl: typeof fetch = window.fetch): () => void {
  if (installed) return () => undefined;
  installed = true;
  const original = fetchImpl.bind(window);
  const patched: typeof fetch = (input, init) => {
    const base: RequestInit = init ? { ...init } : {};
    const headers = new Headers(
      base.headers ?? (input instanceof Request ? input.headers : undefined),
    );
    headers.set(SURFACE_HEADER, MOBILE_SURFACE);
    base.headers = headers;
    if (base.credentials === undefined) base.credentials = "same-origin";
    return original(input, base);
  };
  window.fetch = patched;
  return () => {
    window.fetch = original;
    installed = false;
  };
}
