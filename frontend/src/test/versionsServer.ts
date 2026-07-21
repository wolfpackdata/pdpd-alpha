import { vi } from "vitest";

// An in-memory pdpd **version store** for the Version Manager tests — the same shape as the
// #55/#56 contract, dispatched by method + path.
//
// This mock is deliberately more than a canned-response table: it enforces the two invariants the
// surface is built on, so a component that violates them fails here rather than in production.
//
//   * **Append-only.** There is no code path in this file that edits or removes a version. A
//     revert APPENDS a new version whose `revert_of_version_id` points at the restored one, and
//     the previous live version has its `live_until` closed — exactly once.
//   * **Exactly one live version per page, at any instant.** `_append` closes the open link
//     before opening the next, and `assertOneLiveVersion` lets a test check the invariant rather
//     than trust it.
//
// Media is modelled as a plain counter of assets pdpd added, because the fourth hard constraint
// ("media pdpd added is never stripped") has to be observable on the revert path: nothing in this
// file ever decrements it, and the acceptance test asserts that after a revert.

import type {
  BulkRevertJob,
  ChangedProductsPage,
  RevertResult,
  Version,
  VersionContent,
  VersionDiff,
} from "../api/versions";

export const STORE_ID = "store-1";
export const PDP_ID = "pdp-1";
export const BULK_RUN_ID = "bulk-run-9";

export const BASELINE_BODY = "<p>Nordic wool throw — warm and honest.</p>";

/** The merchant's own stylesheet, as the editor's load hands it over. */
export const STORE_CSS = ".product-description{font-family:Georgia,serif}";

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

let seq = 0;
function nextId(prefix: string): string {
  seq += 1;
  return `${prefix}-${seq}`;
}

/**
 * A version as the *store* holds it: the public shape plus the field bodies the API only hands
 * back on the single-version read. Exported because the acceptance test asserts on the bodies —
 * "the live page matches the baseline" is a claim about content, not about ids.
 */
export interface StoredVersion extends Version {
  fields: Record<string, string>;
}

interface StoredPdp {
  pdp_id: string;
  sku: string;
  title: string;
  url: string;
  versions: StoredVersion[];
  /** Assets pdpd added to this page. Never decremented anywhere in this file. */
  mediaAdded: number;
}

export class VersionStore {
  pdps = new Map<string, StoredPdp>();
  /** Every credit-bearing event the store recorded. A revert must never add to this. */
  creditEvents: { pdp_id: string; reason: string }[] = [];

  addPdp(pdp_id: string, sku: string, title: string, baselineBody = BASELINE_BODY): StoredPdp {
    const pdp: StoredPdp = {
      pdp_id,
      sku,
      title,
      url: `https://fixture-parts.example.com/products/${sku.toLowerCase()}`,
      versions: [],
      mediaAdded: 0,
    };
    this.pdps.set(pdp_id, pdp);
    this._append(pdp, {
      kind: "baseline",
      provenance: "pdpd_push",
      fields: { description: baselineBody },
    });
    return pdp;
  }

  /** The one write path. Closes the open link, then opens the next — never edits a stored row. */
  _append(
    pdp: StoredPdp,
    spec: {
      kind: Version["kind"];
      provenance: Version["provenance"];
      fields: Record<string, string>;
      bulk_run_id?: string | null;
      revert_of_version_id?: string | null;
      tags?: string[];
    },
  ): StoredVersion {
    const now = new Date(Date.now() + pdp.versions.length * 1000).toISOString();
    if (spec.kind !== "draft") {
      for (const v of pdp.versions) {
        if (v.is_live) {
          v.is_live = false;
          v.live_until = now;
        }
      }
    }
    const version: StoredVersion = {
      version_id: nextId("v"),
      pdp_id: pdp.pdp_id,
      kind: spec.kind,
      provenance: spec.provenance,
      content_hash: hash(spec.fields),
      live_from: now,
      live_until: null,
      is_live: spec.kind !== "draft",
      bulk_run_id: spec.bulk_run_id ?? null,
      revert_of_version_id: spec.revert_of_version_id ?? null,
      created_by: "user-1",
      created_at: now,
      spilled: false,
      tags: spec.tags ?? [],
      fields: { ...spec.fields },
    };
    pdp.versions.push(version);
    return version;
  }

  /** A merchant published a change through pdpd — the metered path. */
  publish(pdp_id: string, body: string, opts: { bulkRunId?: string; tags?: string[] } = {}) {
    const pdp = this.pdps.get(pdp_id)!;
    this.creditEvents.push({ pdp_id, reason: "publish" });
    return this._append(pdp, {
      kind: "published",
      provenance: "pdpd_push",
      fields: { description: body },
      bulk_run_id: opts.bulkRunId ?? null,
      tags: opts.tags,
    });
  }

  /** pdpd added an image or video to the page. Only an explicit removal could undo this. */
  addMedia(pdp_id: string, count = 1) {
    this.pdps.get(pdp_id)!.mediaAdded += count;
  }

  /**
   * The revert: **a re-push, never a mutation**. It appends, it points at what it restored, and
   * it records no credit event — the one publish path that bills nothing (FR-5).
   */
  revert(pdp_id: string, version_id: string): RevertResult {
    const pdp = this.pdps.get(pdp_id)!;
    const target = pdp.versions.find((v) => v.version_id === version_id);
    if (!target) {
      return {
        status: "push_failed",
        message: "Your live site is untouched — pdpd couldn't find that version.",
        pdp_id,
        target_version_id: version_id,
        version_id: null,
        provenance: null,
        metered: false,
        report: null,
      };
    }
    const live = pdp.versions.find((v) => v.is_live);
    if (live && live.content_hash === target.content_hash) {
      return {
        status: "already_reverted",
        message: "This page already shows that version — nothing to revert.",
        pdp_id,
        target_version_id: version_id,
        version_id: null,
        provenance: null,
        metered: false,
        report: null,
      };
    }
    const appended = this._append(pdp, {
      kind: "published",
      provenance: "revert_of",
      fields: target.fields,
      revert_of_version_id: target.version_id,
    });
    return {
      status: "published",
      message: "Your page is back to that version.",
      pdp_id,
      target_version_id: version_id,
      version_id: appended.version_id,
      provenance: "revert_of",
      metered: false,
      report: null,
    };
  }

  liveVersion(pdp_id: string): StoredVersion | undefined {
    return this.pdps.get(pdp_id)!.versions.find((v) => v.is_live);
  }

  /** The temporal question, answered off the validity chain rather than off insertion order. */
  liveAt(pdp_id: string, at: string): Version | null {
    const t = new Date(at).getTime();
    const candidates = this.pdps
      .get(pdp_id)!
      .versions.filter(
        (v) =>
          v.kind !== "draft" &&
          new Date(v.live_from).getTime() <= t &&
          (v.live_until === null || new Date(v.live_until).getTime() > t),
      );
    if (candidates.length === 0) return null;
    return candidates.reduce((a, b) =>
      new Date(a.live_from).getTime() >= new Date(b.live_from).getTime() ? a : b,
    );
  }
}

/** The invariant a test can assert directly: one live version per page, no more, no fewer. */
export function assertOneLiveVersion(store: VersionStore, pdp_id: string): StoredVersion {
  const live = store.pdps.get(pdp_id)!.versions.filter((v) => v.is_live);
  if (live.length !== 1) {
    throw new Error(`expected exactly one live version on ${pdp_id}, found ${live.length}`);
  }
  return live[0];
}

function hash(fields: Record<string, string>): string {
  const text = JSON.stringify(fields, Object.keys(fields).sort());
  let h = 0;
  for (let i = 0; i < text.length; i += 1) h = (Math.imul(31, h) + text.charCodeAt(i)) | 0;
  return `h${(h >>> 0).toString(16)}`;
}

function publicVersion(v: StoredVersion): Version {
  const { fields, ...rest } = v;
  void fields;
  return rest;
}

/** A unified diff good enough to assert on — the real one is produced server-side. */
function unifiedDiff(before: string, after: string): string {
  if (before === after) return "";
  return ["@@ -1 +1 @@", `-${before}`, `+${after}`].join("\n");
}

function diffOf(from: StoredVersion, to: StoredVersion): VersionDiff {
  const keys = Array.from(new Set([...Object.keys(from.fields), ...Object.keys(to.fields)]));
  const fields = keys.map((field) => ({
    field,
    before: from.fields[field] ?? "",
    after: to.fields[field] ?? "",
    unified: unifiedDiff(from.fields[field] ?? "", to.fields[field] ?? ""),
  }));
  return {
    from_version_id: from.version_id,
    to_version_id: to.version_id,
    changed_fields: fields.filter((f) => f.before !== f.after).map((f) => f.field),
    fields,
  };
}

export interface VersionsServerHandle {
  store: VersionStore;
  fetchMock: ReturnType<typeof vi.fn>;
  calls: { method: string; path: string; body: unknown }[];
  /** Bulk revert jobs, keyed by run id — the acceptance test drives them to completion. */
  jobs: Map<string, BulkRevertJob>;
}

export interface VersionsServerOptions {
  store?: VersionStore;
  /**
   * Force the next single revert to come back as a refusal instead of running. Used to drive the
   * blocked-revert surface without inventing a hazard page.
   */
  revertOutcome?: RevertResult | null;
  /** How many polls a bulk revert takes to finish. 1 = it finishes on the first poll. */
  bulkPollsToFinish?: number;
}

export function installVersionsServer(
  options: VersionsServerOptions = {},
): VersionsServerHandle {
  const { store = new VersionStore(), revertOutcome = null, bulkPollsToFinish = 1 } = options;
  const handle: VersionsServerHandle = {
    store,
    fetchMock: vi.fn(),
    calls: [],
    jobs: new Map(),
  };
  let pendingRevert = revertOutcome;
  const pollCounts = new Map<string, number>();

  // The real route (`backend/.../routers/versions.py`) serves `limit=50` by default and caps at
  // 200. A mock that ignored paging would be *more generous than the API it stands in for*, which
  // is how a hand-off that silently lands on the wrong page can pass a full green suite.
  const changedProducts = (
    q: string | null,
    limit: number | null,
    offset: number | null,
  ): ChangedProductsPage => {
    let rows = Array.from(store.pdps.values()).filter((p) =>
      p.versions.some((v) => v.kind === "published"),
    );
    if (q) {
      const needle = q.toLowerCase();
      rows = rows.filter(
        (p) =>
          p.sku.toLowerCase().includes(needle) ||
          p.title.toLowerCase().includes(needle) ||
          p.url.toLowerCase().includes(needle),
      );
    }
    const total = rows.length;
    const take = Math.min(Math.max(limit ?? 50, 1), 200);
    const skip = Math.max(offset ?? 0, 0);
    const products = rows.slice(skip, skip + take).map(productRow);
    return { total, limit: take, offset: skip, products };
  };

  function productRow(p: StoredPdp) {
    const published = p.versions.filter((v) => v.kind === "published");
    const live = p.versions.find((v) => v.is_live);
    return {
      pdp_id: p.pdp_id,
      sku: p.sku,
      title: p.title,
      url: p.url,
      change_count: published.length,
      first_changed_at: published[0]?.live_from ?? new Date().toISOString(),
      last_changed_at: published[published.length - 1]?.live_from ?? new Date().toISOString(),
      live_version_id: live?.version_id ?? null,
      live_since: live?.live_from ?? null,
    };
  }

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const raw = typeof input === "string" ? input : input.toString();
    const [path, queryString = ""] = raw.split("?");
    const query = new URLSearchParams(queryString);
    const method = (init?.method ?? "GET").toUpperCase();
    const body = init?.body ? JSON.parse(init.body as string) : null;
    handle.calls.push({ method, path: raw, body });

    if (method === "GET" && path.endsWith("/auth/session")) {
      return json({
        user_id: "user-1",
        email: "merchant@example.com",
        csrf_token: "csrf-token",
        scopes: ["revert"],
      });
    }

    if (method === "GET" && path.endsWith("/changed-products")) {
      const num = (k: string) => (query.get(k) == null ? null : Number(query.get(k)));
      return json(changedProducts(query.get("q"), num("limit"), num("offset")));
    }

    // One row by id. Membership is the same rule as the list's: a page pdpd never published to
    // is a 404 here, exactly as the real route answers it — never an invented row.
    const oneChanged = path.match(/\/changed-products\/([^/]+)$/);
    if (method === "GET" && oneChanged) {
      const target = store.pdps.get(decodeURIComponent(oneChanged[1]));
      if (!target || !target.versions.some((v) => v.kind === "published")) {
        return json({ detail: "pdpd has not changed that page on this store." }, 404);
      }
      return json(productRow(target));
    }

    // The editor's load, which the Version Manager reaches for to get the merchant's stylesheet
    // when it previews a version in that merchant's own CSS.
    if (method === "GET" && path.endsWith("/load")) {
      const id = path.match(/\/pdps\/([^/]+)\/load$/)?.[1] ?? "";
      const target = store.pdps.get(decodeURIComponent(id));
      const live = target ? store.liveVersion(target.pdp_id) : undefined;
      return json({
        pdp_id: target?.pdp_id ?? id,
        wip_id: "wip-1",
        loaded_version_id: live?.version_id ?? "",
        version_kind: live?.kind ?? "baseline",
        body: live?.fields.description ?? "",
        fields: live?.fields ?? {},
        css: {
          template_id: "default",
          source: "theme",
          variant_signature: "sig-1",
          content: STORE_CSS,
          defined_classes: ["product-description"],
        },
        admin_context: null,
        user_context: null,
        user_context_reminder: false,
        turn_count: 0,
        undo_available: false,
        expires_at: new Date(Date.now() + 3_600_000).toISOString(),
        greyed_media: [],
      });
    }

    const pdpMatch = path.match(/\/pdps\/([^/]+)/);
    const pdpId = pdpMatch ? decodeURIComponent(pdpMatch[1]) : null;
    const pdp = pdpId ? store.pdps.get(pdpId) : undefined;

    if (method === "GET" && path.endsWith("/versions") && pdp) {
      // Newest first, exactly as the backend orders history.
      return json([...pdp.versions].reverse().map(publicVersion));
    }

    if (method === "GET" && path.includes("/versions/live-at") && pdp) {
      const at = query.get("at");
      return json(at ? store.liveAt(pdp.pdp_id, at) : (store.liveVersion(pdp.pdp_id) ?? null));
    }

    if (method === "GET" && path.includes("/versions/diff") && pdp) {
      const from = pdp.versions.find((v) => v.version_id === query.get("from"));
      const to = pdp.versions.find((v) => v.version_id === query.get("to"));
      if (!from || !to) return json({ detail: "version not found" }, 404);
      return json(diffOf(from, to));
    }

    const versionMatch = path.match(/\/versions\/([^/?]+)$/);
    if (method === "GET" && versionMatch && pdp) {
      const version = pdp.versions.find((v) => v.version_id === versionMatch[1]);
      if (!version) return json({ detail: "version not found" }, 404);
      const out: VersionContent = { ...publicVersion(version), fields: version.fields };
      return json(out);
    }

    if (method === "POST" && path.endsWith("/revert") && pdp) {
      if (!body?.confirm) {
        return json({ detail: "confirm the revert" }, 400);
      }
      if (pendingRevert) {
        const forced = pendingRevert;
        pendingRevert = null;
        return json(forced, forced.status === "published" ? 200 : 409);
      }
      return json(store.revert(pdp.pdp_id, body.version_id));
    }

    const runMatch = path.match(/\/bulk-runs\/([^/]+)\/(versions|revert)$/);
    if (runMatch) {
      const runId = decodeURIComponent(runMatch[1]);
      const runVersions = Array.from(store.pdps.values()).flatMap((p) =>
        p.versions.filter((v) => v.bulk_run_id === runId),
      );
      const pdpIds = Array.from(new Set(runVersions.map((v) => v.pdp_id)));

      if (method === "GET" && runMatch[2] === "versions") {
        return json({
          bulk_run_id: runId,
          version_count: runVersions.length,
          pdp_count: pdpIds.length,
          pdp_ids: pdpIds,
          first_at: runVersions[0]?.live_from ?? null,
          last_at: runVersions[runVersions.length - 1]?.live_from ?? null,
          versions: runVersions.map(publicVersion),
        });
      }

      if (method === "POST" && runMatch[2] === "revert") {
        if (!body?.confirm) return json({ detail: "confirm the revert" }, 400);
        // Asking twice while one is in flight returns the same job — never a second run over
        // the same live pages.
        const existing = handle.jobs.get(runId);
        if (existing) return json(existing, 202);
        const job: BulkRevertJob = {
          job_id: nextId("job"),
          bulk_run_id: runId,
          state: "running",
          pages: pdpIds.length,
          reverted: 0,
          already_reverted: 0,
          failed: 0,
          items: [],
        };
        handle.jobs.set(runId, job);
        pollCounts.set(runId, 0);
        return json(job, 202);
      }

      if (method === "GET" && runMatch[2] === "revert") {
        const job = handle.jobs.get(runId);
        if (!job) return json({ detail: "no revert job for that bulk run" }, 404);
        const polls = (pollCounts.get(runId) ?? 0) + 1;
        pollCounts.set(runId, polls);
        if (polls >= bulkPollsToFinish) {
          // The run settles: every page in it goes back to what preceded its run version.
          for (const id of pdpIds) {
            const target = predecessorOfRunVersion(store, id, runId);
            const outcome = target
              ? store.revert(id, target.version_id)
              : { status: "push_failed", message: "nothing behind this page's change" };
            if (outcome.status === "published") job.reverted += 1;
            else if (outcome.status === "already_reverted") job.already_reverted += 1;
            else job.failed += 1;
            job.items.push({
              pdp_id: id,
              target_version_id: target?.version_id ?? "",
              status: outcome.status,
              message: outcome.message,
              settled: outcome.status === "published" || outcome.status === "already_reverted",
              version_id: null,
            });
          }
          job.state = "succeeded";
        }
        return json(job);
      }
    }

    throw new Error(`versionsServer: unhandled ${method} ${raw}`);
  });

  handle.fetchMock = fetchMock;
  vi.stubGlobal("fetch", fetchMock);
  return handle;
}

/** What was live on a page immediately before the bulk run changed it — the revert target. */
function predecessorOfRunVersion(
  store: VersionStore,
  pdp_id: string,
  runId: string,
): Version | null {
  const versions = store.pdps.get(pdp_id)!.versions;
  const index = versions.findIndex((v) => v.bulk_run_id === runId);
  if (index <= 0) return null;
  for (let i = index - 1; i >= 0; i -= 1) {
    if (versions[i].kind !== "draft") return versions[i];
  }
  return null;
}
