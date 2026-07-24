import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { MobileApp } from "./MobileApp";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const HEALTH = {
  status: "ok",
  instance: {
    data_dir: "/d",
    host: "127.0.0.1",
    app_port: 8776,
    db_port: 5432,
    is_production_default: true,
  },
  database: { connected: true, detail: null },
  seams: { blobs: null, model: null, secrets: null },
};

afterEach(() => vi.restoreAllMocks());

function route(handlers: Record<string, () => Response>) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    for (const [needle, handler] of Object.entries(handlers)) {
      if (url.includes(needle)) return handler();
    }
    return jsonResponse({}, 200);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("MobileApp", () => {
  it("shows a returning-login screen with no signup or connect path", async () => {
    route({
      "/health": () => jsonResponse(HEALTH),
      "/auth/session": () => jsonResponse({ detail: "not authenticated" }, 401),
    });

    render(<MobileApp />);

    await waitFor(() => expect(screen.getByText("Sign in to pdpd")).toBeInTheDocument());
    // Returning login only (ADR 0005): no signup, no "create account", no store-connect on mobile.
    expect(screen.queryByText(/sign up/i)).toBeNull();
    expect(screen.queryByText(/create account/i)).toBeNull();
    expect(screen.queryByText(/connect (your )?store/i)).toBeNull();
    expect(screen.getByRole("button", { name: /^sign in$/i })).toBeInTheDocument();
  });

  it("mounts the viewer shell with its tab bar once signed in", async () => {
    route({
      "/health": () => jsonResponse(HEALTH),
      "/auth/session": () =>
        jsonResponse({ user_id: "u1", email: "owner@store.com", csrf_token: "csrf-1" }),
      "/account/stores": () =>
        jsonResponse([{ store_id: "s1", name: "My Store", platform: "shopify", role: "admin" }]),
      "/stores/s1/metrics": () =>
        jsonResponse({
          store_id: "s1",
          window: "30d",
          limit: 50,
          offset: 0,
          total: 0,
          has_more: false,
          rows: [],
        }),
    });

    render(<MobileApp />);

    // The phone-only shell: a five-tab bottom bar, the viewer-and-revert sections.
    await waitFor(() =>
      expect(screen.getByRole("navigation", { name: /mobile sections/i })).toBeInTheDocument(),
    );
    expect(screen.getByRole("button", { name: /reporting/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /pages/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /activity/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /team/i })).toBeInTheDocument();
  });
});
