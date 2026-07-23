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

// The 402 write-authorization moment (issue #88). The server ships a machine-readable `reason`
// plus its own `message`; D-023 forbids rendering that server sentence verbatim to a merchant, so
// the client authors the copy from the `reason` code — with a distinct revoked-vs-first-time
// sentence. These fixtures carry the REAL server strings (a mock kinder than production would hide
// the boundary), and each test asserts the client copy is authored, not echoed. Without this,
// restoring a `detail.message` echo or collapsing the revoked/first-time split stays green.
describe("publishPdp — 402 write-authorization copy is client-authored (D-023)", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  // The exact bodies FastAPI emits: publish.py raises HTTPException(402, detail={reason, message})
  // and publish.py's gate raises WriteAuthorizationRevoked / WriteConnectionRequired with these
  // human strings. Kept in sync with backend/src/pdpd/stores/publish.py.
  const SERVER_REVOKED_MESSAGE =
    "Your write authorization is no longer valid. Re-authorize to publish to your " +
    "live store — nothing has changed on your page.";
  const SERVER_FIRST_TIME_MESSAGE =
    "Publishing to your live store needs a one-time write authorization.";

  it("authors distinct revoked copy from reason, never echoing the server message", async () => {
    respond(402, {
      detail: { reason: "write_authorization_revoked", message: SERVER_REVOKED_MESSAGE },
    });

    const result = await publishPdp(STORE, PDP, CSRF);

    expect(result.status).toBe("write_consent_required");
    // Revoked-specific: names that the prior authorization lapsed and reassures the live store.
    expect(result.message).toMatch(/no longer valid/i);
    expect(result.message).toMatch(/nothing on your live store has changed/i);
    // D-023 boundary: the server sentence is not rendered verbatim.
    expect(result.message).not.toBe(SERVER_REVOKED_MESSAGE);
    expect(result.message).not.toContain(SERVER_REVOKED_MESSAGE);
  });

  it("authors distinct first-time copy from reason, never echoing the server message", async () => {
    respond(402, {
      detail: { reason: "write_consent_required", message: SERVER_FIRST_TIME_MESSAGE },
    });

    const result = await publishPdp(STORE, PDP, CSRF);

    expect(result.status).toBe("write_consent_required");
    // First-time: a one-time authorization, and NOT the revoked sentence.
    expect(result.message).toMatch(/one-time authorization/i);
    expect(result.message).not.toMatch(/no longer valid/i);
    // D-023 boundary: the server sentence is not rendered verbatim.
    expect(result.message).not.toBe(SERVER_FIRST_TIME_MESSAGE);
    expect(result.message).not.toContain(SERVER_FIRST_TIME_MESSAGE);
  });

  it("keeps revoked and first-time copy distinct from each other", async () => {
    respond(402, {
      detail: { reason: "write_authorization_revoked", message: SERVER_REVOKED_MESSAGE },
    });
    const revoked = await publishPdp(STORE, PDP, CSRF);

    respond(402, {
      detail: { reason: "write_consent_required", message: SERVER_FIRST_TIME_MESSAGE },
    });
    const firstTime = await publishPdp(STORE, PDP, CSRF);

    expect(revoked.message).not.toBe(firstTime.message);
  });
});
