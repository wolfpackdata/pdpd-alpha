import { vi } from "vitest";

// An in-memory pdpd editor backend for the editor tests — the same shape as the real #32/#33/#34
// contract, so a component renders against realistic responses. It dispatches fetch by method +
// path and holds the WIP body so turn → undo → draft behave like the real session. THE SANDBOX
// GUARANTEE holds here by construction: there is no store-write route to call.

export const STORE_ID = "store-1";
export const PDP_ID = "pdp-1";
export const PDP_URL = "https://fixture-parts.example.com/products/nordic-wool-throw";

// The merchant's OWN stylesheet — the only CSS that may render inside the preview frame.
export const MERCHANT_CSS =
  ".prose{color:#111827;line-height:1.6}.feature{margin-top:12px;font-weight:600}";
// Exactly the classes that stylesheet defines — the class-emission allowlist.
export const DEFINED_CLASSES = ["feature", "prose"];

// A hazard-shaped baseline: a script, a shortcode, an anchor-target div — all must survive edits.
export const BASE_BODY =
  '<script src="https://cdn.example.com/reviews.js"></script>' +
  '<p class="prose">Nordic wool throw — warm and honest.</p>' +
  '[size_chart id="7"]' +
  '<div id="care"><p class="prose">Hand wash cold.</p></div>';

// The turn result: the prose is rewritten and a note added, using ONLY defined classes (prose,
// feature) — the class-emission bound held — with every hazard preserved verbatim.
export const EDITED_BODY =
  '<script src="https://cdn.example.com/reviews.js"></script>' +
  '<p class="prose">Nordic wool throw — warm, heavy, honest. Built to last.</p>' +
  '<p class="feature">Free returns, always.</p>' +
  '[size_chart id="7"]' +
  '<div id="care"><p class="prose">Hand wash cold.</p></div>';

export interface Draft {
  version_id: string;
  kind: string;
  content_hash: string;
  created_at: string | null;
}

export interface EditorServerOptions {
  userContext?: string;
  // Seed the drafts list — set to 10 to exercise the cap/discard prompt on the next save.
  initialDrafts?: Draft[];
  // Force the reminder flag regardless of userContext (defaults to non-blank userContext).
  reminder?: boolean;
}

export interface EditorServerHandle {
  fetchMock: ReturnType<typeof vi.fn>;
  state: { wip: string; undoStack: string[]; drafts: Draft[]; userContext: string };
  calls: { method: string; path: string }[];
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function sse(events: { event: string; data: unknown }[]): Response {
  const text = events.map((e) => `event: ${e.event}\ndata: ${JSON.stringify(e.data)}\n\n`).join("");
  return new Response(text, { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

let draftSeq = 1;

export function installEditorServer(options: EditorServerOptions = {}): EditorServerHandle {
  const handle: EditorServerHandle = {
    fetchMock: vi.fn(),
    state: {
      wip: BASE_BODY,
      undoStack: [],
      drafts: options.initialDrafts ? [...options.initialDrafts] : [],
      userContext: options.userContext ?? "Always lead with the part-number table.",
    },
    calls: [],
  };
  const reminder = options.reminder ?? handle.state.userContext.trim().length > 0;

  function loadPayload() {
    return {
      pdp_id: PDP_ID,
      wip_id: "wip-1",
      loaded_version_id: "ver-baseline",
      version_kind: "baseline",
      body: handle.state.wip,
      fields: { description: handle.state.wip },
      css: {
        template_id: "tpl-1",
        source: "theme",
        variant_signature: "sig-1",
        content: MERCHANT_CSS,
        defined_classes: DEFINED_CLASSES,
      },
      admin_context: "Part-number table first.",
      user_context: handle.state.userContext,
      user_context_reminder: reminder,
      turn_count: handle.state.undoStack.length,
      undo_available: handle.state.undoStack.length > 0,
      expires_at: "2026-07-22T00:00:00Z",
      greyed_media: [],
    };
  }

  handle.fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = typeof input === "string" ? input : input.toString();
    const method = (init?.method ?? "GET").toUpperCase();
    handle.calls.push({ method, path });
    const base = `/stores/${STORE_ID}/editor/pdps/${PDP_ID}`;

    if (method === "GET" && path === "/auth/session") {
      return json({ user_id: "u1", email: "founder@app.example", scope: "session", csrf_token: "csrf-1" });
    }

    // --- omnibox -----------------------------------------------------------------------------
    if (method === "GET" && path.startsWith(`/stores/${STORE_ID}/omnibox/resolve`)) {
      const url = new URL("http://x" + path).searchParams.get("url") ?? "";
      if (url.startsWith("https://fixture-parts.example.com/")) {
        return json({
          outcome: "loaded",
          pdp: {
            pdp_id: PDP_ID,
            platform_product_id: "prod-1",
            platform_variant_id: null,
            sku: "NWT-1",
            upc: null,
            parent_id: null,
            title: "Nordic Wool Throw",
            url,
          },
          switch_to_store_id: null,
          message: null,
        });
      }
      return json({
        outcome: "refused",
        pdp: null,
        switch_to_store_id: null,
        message: "pdpd only opens pages from a store you've proven is yours.",
      });
    }
    if (method === "GET" && path.startsWith(`/stores/${STORE_ID}/omnibox/search`)) {
      const q = new URL("http://x" + path).searchParams.get("q") ?? "";
      const matches = q
        ? [
            {
              pdp: {
                pdp_id: PDP_ID,
                platform_product_id: "prod-1",
                platform_variant_id: null,
                sku: "NWT-1",
                upc: null,
                parent_id: null,
                title: "Nordic Wool Throw",
                url: PDP_URL,
              },
              matched_field: "title",
              score: 90,
            },
          ]
        : [];
      return json({ store_id: STORE_ID, query: q, matches });
    }

    // --- editor session ----------------------------------------------------------------------
    if (method === "GET" && path === `${base}/load`) {
      return json(loadPayload());
    }
    if (method === "POST" && path === `${base}/turn`) {
      handle.state.undoStack.push(handle.state.wip);
      handle.state.wip = EDITED_BODY;
      return sse([
        { event: "accepted", data: { prompt: "" } },
        { event: "delta", data: { text: "On it — " } },
        { event: "delta", data: { text: "punchier and clear." } },
        {
          event: "complete",
          data: {
            status: "applied",
            body: EDITED_BODY,
            turn_count: handle.state.undoStack.length,
            undo_available: true,
            model: "stub",
          },
        },
      ]);
    }
    if (method === "POST" && path === `${base}/undo`) {
      if (handle.state.undoStack.length === 0) {
        return json({
          undone: false,
          body: handle.state.wip,
          turn_count: 0,
          undo_available: false,
          message: "nothing to undo",
        });
      }
      handle.state.wip = handle.state.undoStack.pop() as string;
      return json({
        undone: true,
        body: handle.state.wip,
        turn_count: handle.state.undoStack.length,
        undo_available: handle.state.undoStack.length > 0,
        message: null,
      });
    }
    if (method === "POST" && path === `${base}/draft`) {
      if (handle.state.drafts.length >= 10) {
        // The landed 409 shape (routers/editor.py): `detail` is the structured discard prompt —
        // the current drafts and the oldest as the one-click `default_discard_version_id`.
        const oldest = handle.state.drafts[handle.state.drafts.length - 1]!;
        return json(
          {
            detail: {
              reason: "draft_cap_reached",
              message:
                "You have 10 saved versions on this page — the cap. Discard one to save this.",
              cap: 10,
              default_discard_version_id: oldest.version_id,
              drafts: handle.state.drafts.map((d) => ({
                version_id: d.version_id,
                content_hash: d.content_hash,
                created_at: d.created_at,
              })),
            },
          },
          409,
        );
      }
      const draft: Draft = {
        version_id: `draft-${draftSeq++}`,
        kind: "draft",
        content_hash: "hash",
        created_at: new Date(2026, 6, 19, 12, draftSeq).toISOString(),
      };
      handle.state.drafts.unshift(draft);
      return json({ version_id: draft.version_id, kind: "draft", content_hash: "hash", turn_count: 1 });
    }
    if (method === "GET" && path === `${base}/drafts`) {
      return json({ drafts: handle.state.drafts });
    }
    const draftDel = path.match(new RegExp(`^${base}/drafts/([^/]+)$`));
    if (method === "DELETE" && draftDel) {
      const id = decodeURIComponent(draftDel[1]!);
      handle.state.drafts = handle.state.drafts.filter((d) => d.version_id !== id);
      return new Response(null, { status: 204 }); // the landed discard returns 204 No Content
    }

    // --- media (routers/media.py): separate additive endpoints per kind, JSON both -----------
    // An image posts its bytes as base64 JSON to `/editor/media/image`; a YouTube link posts to
    // `/editor/media/youtube`. Both carry a placement `target` (this_pdp | store_for_later) and
    // return a MediaOut. A placed item gets a carousel position (>= 1, never 0 — primary frozen);
    // store-for-later is unplaced (position null).
    const mediaBase = `/stores/${STORE_ID}/editor/media`;
    if (
      method === "POST" &&
      (path === `${mediaBase}/image` || path === `${mediaBase}/youtube`)
    ) {
      const isYoutube = path === `${mediaBase}/youtube`;
      const body = init?.body ? JSON.parse(String(init.body)) : {};
      const placed = body.target === "this_pdp";
      return json({
        id: "media-1",
        pdp_id: placed ? (body.pdp_id ?? null) : null,
        draft_version_id: null,
        kind: isYoutube ? "youtube_link" : "image",
        blob_ref: isYoutube ? null : "blob:sha256:deadbeef",
        youtube_url: isYoutube ? String(body.youtube_url ?? "https://youtube.com/watch?v=x") : null,
        filename: isYoutube ? null : String(body.filename ?? "photo.png"),
        content_type: isYoutube ? null : String(body.content_type ?? "image/png"),
        added_by_pdpd: true,
        state: "draft",
        position: placed ? 5 : null, // appended after existing media (never 0 — primary frozen)
      });
    }

    // --- context -----------------------------------------------------------------------------
    if (method === "GET" && path === `/stores/${STORE_ID}/context/user`) {
      return json({
        store_id: STORE_ID,
        text: handle.state.userContext,
        updated_at: null,
        char_cap: 2000,
        reminder: handle.state.userContext.trim().length > 0,
      });
    }
    if (method === "PUT" && path === `/stores/${STORE_ID}/context/user`) {
      const body = init?.body ? JSON.parse(String(init.body)) : {};
      handle.state.userContext = String(body.text ?? "");
      return json({
        store_id: STORE_ID,
        text: handle.state.userContext,
        updated_at: "now",
        char_cap: 2000,
        reminder: handle.state.userContext.trim().length > 0,
      });
    }

    return json({ detail: `unhandled ${method} ${path}` }, 404);
  });

  vi.spyOn(globalThis, "fetch").mockImplementation(handle.fetchMock as typeof fetch);
  return handle;
}
