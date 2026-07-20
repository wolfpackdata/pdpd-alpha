import { vi } from "vitest";

// An in-memory pdpd publish backend for the publish-surface tests — the same shape as the real
// #43/#44 contract, so the components render against realistic responses. It dispatches fetch by
// method + path and holds the mock storefront's state, so a "paste" performed by a test is still
// there when the component asks pdpd to check it.

import type {
  CheckResult,
  ClipboardHandoff,
  PreservationReport,
  PublishPreflight,
  PublishResult,
} from "../api/publish";

export const STORE_ID = "store-1";
export const PDP_ID = "pdp-1";

export const CLEAN_BODY =
  '<p class="prose">Nordic wool throw — warm, heavy, honest. Built to last.</p>';

export const PASS_REPORT: PreservationReport = {
  outcome: "pass",
  headline: "Preservation check passed — nothing load-bearing was lost.",
  groups: [],
  actions: [],
  allow_publish_anyway: false,
};

export const HARD_FAIL_REPORT: PreservationReport = {
  outcome: "hard_fail",
  headline: "Publish blocked — pdpd could not prove 1 thing(s) survived the rewrite.",
  groups: [
    {
      cause: "vendor_hook:judge.me",
      severity: "hard",
      consequence: "the new description is missing your Judge.me reviews widget.",
      count: 2,
      details: ["cdn.judge.me/widget.js", "div.jdgm-widget"],
    },
  ],
  actions: ["fix", "edit", "skip"],
  allow_publish_anyway: true,
};

export const SOFT_FAIL_REPORT: PreservationReport = {
  outcome: "soft_fail",
  headline: "Publish allowed with warnings — review before you apply.",
  groups: [
    {
      cause: "heading_outline",
      severity: "soft",
      consequence: "the heading structure changed (may reorder or drop product tabs).",
      count: 1,
      details: ["h2 → h3"],
    },
  ],
  actions: ["accept", "fix", "edit"],
  allow_publish_anyway: false,
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

export interface PublishServerOptions {
  /** Preflight: leave the description unmapped to exercise the §8 precondition block. */
  descriptionMapped?: boolean;
  /** Preflight: whether the D-013 write authorization already exists. */
  writeConsent?: boolean;
  /** The publish outcomes to return, in order. The last one repeats once exhausted. */
  publishOutcomes?: PublishResult[];
  /** The safety-check report the free clipboard hand-off carries. */
  freeReport?: PreservationReport;
  /** The check outcomes to return, in order. The last one repeats once exhausted. */
  checkOutcomes?: CheckResult[];
  /** Make `navigator.clipboard.writeText` reject, to exercise the manual-copy fallback. */
  clipboardBlocked?: boolean;
}

export interface PublishServerHandle {
  fetchMock: ReturnType<typeof vi.fn>;
  calls: { method: string; path: string; body: unknown }[];
  clipboardText: string | null;
}

export function publishResult(over: Partial<PublishResult> = {}): PublishResult {
  return {
    status: "published",
    message: "Published — your live page now shows the new description.",
    snapshot_ref: "blob:snapshot",
    version_id: "version-1",
    diff_ref: "blob:diff-1",
    judge_outcome: "pass",
    reverted: false,
    media_published: 0,
    conflict_reason: null,
    report: PASS_REPORT,
    ...over,
  };
}

export function checkResult(over: Partial<CheckResult> = {}): CheckResult {
  const merged: CheckResult = {
    status: "verified",
    message:
      "Found it — your live page is showing the new description. It's recorded as this page's " +
      "current published version, and tracking starts from now.",
    verified: true,
    settled: true,
    ratio: 1,
    version_id: "version-2",
    diff_ref: "blob:diff-2",
    ...over,
  };
  // Derive `settled` from the status the way the server does, so a fixture that overrides the
  // status can't silently drift from the rule the panel branches on.
  return {
    ...merged,
    settled:
      over.settled ??
      (merged.status === "verified" || merged.status === "already_published"),
  };
}

export function handoff(report: PreservationReport = PASS_REPORT): ClipboardHandoff {
  return {
    report,
    blocks: false,
    clipboard: {
      format: "html_source",
      mime: "text/plain",
      content: CLEAN_BODY,
      field_label: "Description",
      html_view_hint: 'the "< >" button above the Description box',
      instructions: [
        "Open this product in your Shopify admin (Products → this product).",
        'Above the Description box, click the "< >" button to switch it to HTML.',
        "Select everything already in the box and paste over it.",
        "Click Save.",
        'Come back here and choose "I pasted and launched, now check" — pdpd will read your ' +
          "live page and confirm the change is really there.",
      ],
      carries: ["link:#care", "script:reviews"],
      losses: [],
      lossless: true,
    },
    headline:
      "Description copied to clipboard, ready to paste into your admin. Upgrade to a paid " +
      "subscription to enable publishing from pdpd.",
    keep_working_label: "Keep working on this option",
    check_label: "I pasted and launched, now check",
  };
}

export function installPublishServer(options: PublishServerOptions = {}): PublishServerHandle {
  const {
    descriptionMapped = true,
    writeConsent = true,
    publishOutcomes = [publishResult()],
    freeReport = PASS_REPORT,
    checkOutcomes = [checkResult()],
    clipboardBlocked = false,
  } = options;

  const handle: PublishServerHandle = { fetchMock: vi.fn(), calls: [], clipboardText: null };
  let publishIndex = 0;
  let checkIndex = 0;
  let consentGranted = writeConsent;

  const preflight = (): PublishPreflight => ({
    can_publish: descriptionMapped,
    mapped: descriptionMapped ? { description: "descriptionHtml" } : {},
    unmapped_writable: descriptionMapped ? [] : ["description"],
    description_mapped: descriptionMapped,
    write_consent_granted: consentGranted,
    mapping_path: `/stores/${STORE_ID}/field-mappings`,
    blocked_reason: descriptionMapped
      ? null
      : "Publishing needs to know which field on your store holds the product description. " +
        "Choose it on the field-mapping screen — pdpd never guesses.",
  });

  const next = <T,>(list: T[], index: number): [T, number] => [
    list[Math.min(index, list.length - 1)],
    index + 1,
  ];

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = typeof input === "string" ? input : input.toString();
    const method = (init?.method ?? "GET").toUpperCase();
    const body = init?.body ? JSON.parse(init.body as string) : null;
    handle.calls.push({ method, path, body });

    if (method === "GET" && path.endsWith("/publish/preflight")) return json(preflight());

    if (method === "POST" && path.endsWith("/publish/consent")) {
      consentGranted = true;
      return json(
        {
          connection_id: "conn-write-1",
          scope: "write",
          platform_identity_email: "owner@fixture-parts.example.com",
          created: true,
        },
        201,
      );
    }

    if (method === "POST" && /\/publish\/pdps\/[^/]+$/.test(path)) {
      if (!consentGranted) {
        return json(
          {
            detail: {
              reason: "write_consent_required",
              message: "Publishing to your live store needs a one-time write authorization.",
            },
          },
          402,
        );
      }
      const [outcome, i] = next(publishOutcomes, publishIndex);
      publishIndex = i;
      return json(outcome, outcome.status === "published" ? 200 : 409);
    }

    if (method === "POST" && path.endsWith("/clipboard")) return json(handoff(freeReport));

    if (method === "POST" && path.endsWith("/check")) {
      const [outcome, i] = next(checkOutcomes, checkIndex);
      checkIndex = i;
      return json(outcome);
    }

    return json({ detail: `unrouted ${method} ${path}` }, 404);
  });

  handle.fetchMock = fetchMock;
  vi.stubGlobal("fetch", fetchMock);

  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: {
      writeText: vi.fn(async (text: string) => {
        if (clipboardBlocked) throw new Error("clipboard blocked");
        handle.clipboardText = text;
      }),
    },
  });

  return handle;
}
