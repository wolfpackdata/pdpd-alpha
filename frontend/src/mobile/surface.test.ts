import { afterEach, describe, expect, it, vi } from "vitest";

import { installMobileSurface, isMobileRoute, MOBILE_SURFACE, SURFACE_HEADER } from "./surface";

describe("isMobileRoute", () => {
  it("is true for the /m route group and nothing else", () => {
    expect(isMobileRoute("/m")).toBe(true);
    expect(isMobileRoute("/m/pages")).toBe(true);
    expect(isMobileRoute("/")).toBe(false);
    expect(isMobileRoute("/editor")).toBe(false);
    // A path that merely starts with the letter m is not the route group.
    expect(isMobileRoute("/metrics")).toBe(false);
  });
});

describe("installMobileSurface", () => {
  let uninstall = () => undefined as void;
  afterEach(() => uninstall());

  it("stamps X-PDPD-Surface: mobile on every request the mobile app makes", async () => {
    const spy = vi.fn(
      async (_input: RequestInfo | URL, _init?: RequestInit) => new Response("{}", { status: 200 }),
    );
    window.fetch = spy as unknown as typeof fetch;
    uninstall = installMobileSurface();

    await window.fetch("/stores/x/metrics");

    // The header is what makes the request mobile-scoped server-side — assert it is present, and
    // is the mobile value, on the request that actually reached the underlying fetch.
    const init = spy.mock.calls[0][1] ?? {};
    const headers = new Headers(init.headers);
    expect(headers.get(SURFACE_HEADER)).toBe(MOBILE_SURFACE);
  });

  it("does not strip a caller's own headers when it adds the surface header", async () => {
    const spy = vi.fn(
      async (_input: RequestInfo | URL, _init?: RequestInit) => new Response("{}", { status: 200 }),
    );
    window.fetch = spy as unknown as typeof fetch;
    uninstall = installMobileSurface();

    await window.fetch("/stores/x/pdps/y/revert", {
      method: "POST",
      headers: { "X-CSRF-Token": "tok-123" },
    });

    const init = spy.mock.calls[0][1] ?? {};
    const headers = new Headers(init.headers);
    expect(headers.get("X-CSRF-Token")).toBe("tok-123");
    expect(headers.get(SURFACE_HEADER)).toBe(MOBILE_SURFACE);
  });
});
