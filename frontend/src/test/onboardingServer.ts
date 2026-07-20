import { vi } from "vitest";

// A tiny in-memory pdpd backend for the onboarding wizard tests. It dispatches fetch by
// method + path and holds mutable state (wizard status, stores, mappings) so a test can drive
// the whole connect → proof → mapping flow against realistic responses — including the
// no-defaults contract and the required-Title gate the backend enforces.

const STORE_EMAIL = "owner@fixture-parts.example.com";
const STORE_ID = "store-1";

type Mapping = { pdp_field: string; platform_address: string; mapped_at: string | null };

const SLOTS = [
  { key: "title_readonly", label: "Title", writable: false, required: true, help: "" },
  { key: "description", label: "Description", writable: true, required: false, help: "" },
  { key: "bullets", label: "Bullets", writable: true, required: false, help: "" },
  { key: "seo_description", label: "SEO description", writable: true, required: false, help: "" },
  { key: "tags", label: "Tags", writable: true, required: false, help: "" },
  { key: "media", label: "Images / media", writable: true, required: false, help: "" },
];

const CANDIDATES = [
  { address: "specs.material", name: "Material", type: "single_line_text_field", description: null, source: "metafield" },
  { address: "custom.long_description", name: "Long description", type: "multi_line_text_field", description: null, source: "metafield" },
];

export interface ServerOptions {
  storeEmail?: string;
  initialStores?: unknown[];
  initialWizardStatus?: string;
  initialWizardReason?: string | null;
  ingestionState?: string;
}

export interface ServerHandle {
  fetchMock: ReturnType<typeof vi.fn>;
  state: {
    wizardStatus: string;
    wizardReason: string | null;
    stores: unknown[];
    mappings: Mapping[];
  };
  calls: { method: string; path: string; body: unknown }[];
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

export function installOnboardingServer(options: ServerOptions = {}): ServerHandle {
  const storeEmail = options.storeEmail ?? STORE_EMAIL;
  const handle: ServerHandle = {
    fetchMock: vi.fn(),
    state: {
      wizardStatus: options.initialWizardStatus ?? "none",
      wizardReason: options.initialWizardReason ?? null,
      stores: options.initialStores ?? [],
      mappings: [],
    },
    calls: [],
  };
  const ingestionState = options.ingestionState ?? "succeeded";

  function wizard() {
    return {
      platform: handle.state.wizardStatus === "none" ? null : "shopify",
      status: handle.state.wizardStatus,
      shop_domain: "fixture-parts.myshopify.com",
      reason: handle.state.wizardReason,
      store_id: handle.state.wizardStatus === "connected" ? STORE_ID : null,
    };
  }

  function proof() {
    return {
      kind: "revenue_best_seller",
      available: true,
      window: "90d",
      sku: "SKU-1",
      product_id: "gid://shopify/Product/1",
      product_title: "Fixture Brake Pad",
      product_url: "https://fixture-parts.example.com/products/brake-pad",
      revenue: { amount: "1234.50", currency_code: "USD" },
      units: 42,
      catalog_count: null,
    };
  }

  function mappingCollection() {
    const titleMapped = handle.state.mappings.some((m) => m.pdp_field === "title_readonly");
    return {
      store_id: STORE_ID,
      slots: SLOTS,
      mappings: handle.state.mappings,
      title_mapped: titleMapped,
      can_finish: titleMapped,
    };
  }

  handle.fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = typeof input === "string" ? input : input.toString();
    const method = (init?.method ?? "GET").toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    handle.calls.push({ method, path, body });

    if (method === "GET" && path === "/auth/session") {
      return json({ user_id: "u1", email: "founder@app.example", scope: "session", csrf_token: "csrf-1" });
    }
    if (method === "GET" && path === "/account/stores") {
      return json(handle.state.stores);
    }
    if (method === "GET" && path === "/connect/session") {
      return json(wizard());
    }
    if (method === "POST" && path === "/connect/start") {
      handle.state.wizardStatus = "pending";
      handle.state.wizardReason = null;
      return json(wizard(), 201);
    }
    if (method === "POST" && path === "/connect/denied") {
      handle.state.wizardStatus = "oauth_denied";
      handle.state.wizardReason = "The store owner did not authorize the connection.";
      return json(wizard());
    }
    if (method === "POST" && path === "/connect/read") {
      if (body?.consenting_email === storeEmail) {
        handle.state.wizardStatus = "connected";
        handle.state.wizardReason = null;
        handle.state.stores = [
          { store_id: STORE_ID, name: "Fixture Auto Parts", platform: "shopify", role: "admin" },
        ];
        return json(
          {
            store_id: STORE_ID,
            connection_id: "conn-1",
            platform_identity_email: storeEmail,
            ingest_job_id: "job-1",
            proof: proof(),
            wizard: wizard(),
          },
          201,
        );
      }
      handle.state.wizardStatus = "identity_failed";
      handle.state.wizardReason = "That sign-in isn't associated with this store account.";
      return json({ detail: handle.state.wizardReason, wizard: wizard() }, 403);
    }
    if (method === "GET" && /\/catalog\/[^/]+\/ingestion$/.test(path)) {
      return json({
        store_id: STORE_ID,
        job_id: "job-1",
        state: ingestionState,
        mode: "full",
        items_upserted: 34,
        pages: 4,
        phase: ingestionState === "succeeded" ? "done" : "paging",
        updated_at: null,
      });
    }
    if (method === "GET" && /\/field-mappings\/discovery$/.test(path)) {
      return json({ store_id: STORE_ID, slots: SLOTS, candidates: CANDIDATES });
    }
    if (method === "GET" && /\/field-mappings$/.test(path)) {
      return json(mappingCollection());
    }
    const putMatch = path.match(/\/field-mappings\/([^/]+)$/);
    if (method === "PUT" && putMatch) {
      const field = decodeURIComponent(putMatch[1]!);
      const address = String(body?.platform_address ?? "").trim();
      handle.state.mappings = handle.state.mappings.filter((m) => m.pdp_field !== field);
      handle.state.mappings.push({ pdp_field: field, platform_address: address, mapped_at: "now" });
      return json(mappingCollection());
    }
    if (method === "DELETE" && putMatch) {
      const field = decodeURIComponent(putMatch[1]!);
      handle.state.mappings = handle.state.mappings.filter((m) => m.pdp_field !== field);
      return json(mappingCollection());
    }

    return json({ detail: `unhandled ${method} ${path}` }, 404);
  });

  vi.spyOn(globalThis, "fetch").mockImplementation(handle.fetchMock as typeof fetch);
  return handle;
}

export { STORE_EMAIL, STORE_ID };
