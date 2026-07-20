import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "./editor";
import { publishPdp } from "./publish";

// The publish API layer's outcome/error discrimination. `POST /publish/pdps/{id}` overloads 409:
// every *refusal outcome* comes back as a structured PublishResult, while "nothing to publish"
// and the malformed-override refusal are plain FastAPI `{detail}` bodies. Getting that wrong is
// silent — a `{detail}` cast to PublishResult yields `status: undefined` and renders an
// outcome-less panel — so it is pinned here rather than left to the component tests.

const STORE = "store-1";
const PDP = "pdp-1";
const CSRF = "csrf-token";

function respond(status: number, body: unknown): void {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({
      ok: status >= 200 && status < 300,
      status,
      json: async () => body,
    }),
  );
}

describe("publishPdp — outcome vs. error discrimination", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("returns a 409 refusal outcome as a structured result, not an error", async () => {
    respond(409, {
      status: "judge_blocked",
      message: "Publish blocked — pdpd could not prove 1 thing(s) survived the rewrite.",
      snapshot_ref: null,
      version_id: null,
      diff_ref: null,
      judge_outcome: "hard_fail",
      reverted: false,
      media_published: 0,
      conflict_reason: null,
      report: null,
    });

    const result = await publishPdp(STORE, PDP, CSRF);

    expect(result.status).toBe("judge_blocked");
    expect(result.judge_outcome).toBe("hard_fail");
  });

  it("throws rather than fabricating an outcome when a 409 carries a plain detail body", async () => {
    respond(409, { detail: "There is nothing to publish for this PDP." });

    await expect(publishPdp(STORE, PDP, CSRF)).rejects.toBeInstanceOf(ApiError);
    // The detail is the message — never collapsed into a generic failure, and never cast into a
    // PublishResult whose `status` would be undefined.
    await expect(publishPdp(STORE, PDP, CSRF)).rejects.toThrow(
      "There is nothing to publish for this PDP.",
    );
  });

  it("surfaces the 400 malformed-override detail so the user is told what to type", async () => {
    // The service-side gate landed with the hard-fail override validation: a near-miss phrase is
    // a refusal, and the refusal names the exact phrase. The UI gates client-side too, but this
    // is the defense-in-depth path — stripping the detail would strip the only actionable part.
    respond(400, {
      detail: "A “publish anyway” needs the phrase 'PUBLISH ANYWAY' exactly to confirm.",
    });

    await expect(
      publishPdp(STORE, PDP, CSRF, { reason: "widget moved", typed_confirmation: "publish anyway" }),
    ).rejects.toThrow(/PUBLISH ANYWAY/);
  });

  it("falls back to a store-safe message when an error body has no usable detail", async () => {
    respond(500, null);

    await expect(publishPdp(STORE, PDP, CSRF)).rejects.toThrow(/Your live site is untouched/);
  });
});
