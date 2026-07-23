import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "./editor";
import { revertPdp } from "./versions";

// The revert API layer's outcome/error discrimination and the 402 write-authorization moment.
// `POST /revert/pdps/{id}` mirrors publish: 409 overloads a re-presented revert *outcome* (has a
// `status`) against a plain FastAPI `{detail}` precondition, and 402 is the write-authorization
// prompt. Issue #88 added a revoked-vs-first-time distinction; D-023 forbids echoing the server's
// sentence verbatim, so the client authors the copy from the machine-readable `reason` code.

const STORE = "store-1";
const PDP = "pdp-1";
const VERSION = "version-1";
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

describe("revertPdp — outcome vs. error discrimination", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("returns a 409 refusal outcome as a structured result, not an error", async () => {
    respond(409, {
      status: "your_page_changed",
      message: "Your live page changed since this version — reverting would overwrite it.",
      pdp_id: PDP,
      target_version_id: VERSION,
      version_id: null,
      provenance: null,
      metered: false,
      report: null,
    });

    const result = await revertPdp(STORE, PDP, VERSION, CSRF);

    expect(result.status).toBe("your_page_changed");
    expect(result.metered).toBe(false);
  });

  it("throws rather than fabricating an outcome when a 409 carries a plain detail body", async () => {
    respond(409, { detail: "That version does not belong to this PDP." });

    await expect(revertPdp(STORE, PDP, VERSION, CSRF)).rejects.toBeInstanceOf(ApiError);
    await expect(revertPdp(STORE, PDP, VERSION, CSRF)).rejects.toThrow(
      "That version does not belong to this PDP.",
    );
  });

  it("falls back to a store-safe message when an error body has no usable detail", async () => {
    respond(500, null);

    await expect(revertPdp(STORE, PDP, VERSION, CSRF)).rejects.toThrow(/Your live site is untouched/);
  });
});

// The 402 write-authorization moment (issue #88). Same D-023 boundary as publishPdp: the client
// authors the merchant copy from the `reason` code, with a distinct revoked-vs-first-time
// sentence, and never renders the server's own `message` verbatim. Fixtures carry the REAL server
// strings (revert.py raises HTTPException(402, detail={reason, message}) over the same
// WriteAuthorizationRevoked / WriteConnectionRequired gate as publish).
describe("revertPdp — 402 write-authorization copy is client-authored (D-023)", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const SERVER_REVOKED_MESSAGE =
    "Your write authorization is no longer valid. Re-authorize to publish to your " +
    "live store — nothing has changed on your page.";
  const SERVER_FIRST_TIME_MESSAGE =
    "Publishing to your live store needs a one-time write authorization.";

  it("authors distinct revoked copy from reason, never echoing the server message", async () => {
    respond(402, {
      detail: { reason: "write_authorization_revoked", message: SERVER_REVOKED_MESSAGE },
    });

    const result = await revertPdp(STORE, PDP, VERSION, CSRF);

    expect(result.status).toBe("write_consent_required");
    expect(result.message).toMatch(/no longer valid/i);
    expect(result.message).toMatch(/nothing on your live store has changed/i);
    expect(result.message).not.toBe(SERVER_REVOKED_MESSAGE);
    expect(result.message).not.toContain(SERVER_REVOKED_MESSAGE);
  });

  it("authors distinct first-time copy from reason, never echoing the server message", async () => {
    respond(402, {
      detail: { reason: "write_consent_required", message: SERVER_FIRST_TIME_MESSAGE },
    });

    const result = await revertPdp(STORE, PDP, VERSION, CSRF);

    expect(result.status).toBe("write_consent_required");
    expect(result.message).toMatch(/one-time authorization/i);
    expect(result.message).not.toMatch(/no longer valid/i);
    expect(result.message).not.toBe(SERVER_FIRST_TIME_MESSAGE);
    expect(result.message).not.toContain(SERVER_FIRST_TIME_MESSAGE);
  });

  it("keeps revoked and first-time copy distinct from each other", async () => {
    respond(402, {
      detail: { reason: "write_authorization_revoked", message: SERVER_REVOKED_MESSAGE },
    });
    const revoked = await revertPdp(STORE, PDP, VERSION, CSRF);

    respond(402, {
      detail: { reason: "write_consent_required", message: SERVER_FIRST_TIME_MESSAGE },
    });
    const firstTime = await revertPdp(STORE, PDP, VERSION, CSRF);

    expect(revoked.message).not.toBe(firstTime.message);
  });
});
