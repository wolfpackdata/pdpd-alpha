import { describe, expect, it } from "vitest";

import type { DraftSummary } from "../api/editor";
import { atCap, discardPrompt, DRAFT_CAP, oldestDraft } from "./drafts";

function draft(id: string, created: string | null): DraftSummary {
  return { version_id: id, kind: "draft", content_hash: id, created_at: created };
}

describe("draft-cap logic (spec 01 §4.3)", () => {
  it("the cap is 10 draft PDPs per PDP", () => {
    expect(DRAFT_CAP).toBe(10);
    expect(atCap([])).toBe(false);
    expect(atCap(Array.from({ length: 9 }, (_, i) => draft(`d${i}`, null)))).toBe(false);
    expect(atCap(Array.from({ length: 10 }, (_, i) => draft(`d${i}`, null)))).toBe(true);
  });

  it("the oldest draft is the one-click discard default", () => {
    const drafts = [
      draft("c", "2026-07-19T12:03:00Z"),
      draft("a", "2026-07-19T12:01:00Z"),
      draft("b", "2026-07-19T12:02:00Z"),
    ];
    expect(oldestDraft(drafts)?.version_id).toBe("a");
    expect(oldestDraft([])).toBeNull();
  });

  it("under the cap: no discard needed, remaining is reported", () => {
    const p = discardPrompt([draft("a", null), draft("b", null)]);
    expect(p.atCap).toBe(false);
    expect(p.oldest).toBeNull();
    expect(p.remaining).toBe(8);
    expect(p.message).toMatch(/2 of 10/);
  });

  it("at the cap: the 11th save is blocked with the oldest as the default to discard", () => {
    const full = Array.from({ length: 10 }, (_, i) =>
      draft(`d${i}`, `2026-07-19T12:${String(i).padStart(2, "0")}:00Z`),
    );
    const p = discardPrompt(full);
    expect(p.atCap).toBe(true);
    expect(p.remaining).toBe(0);
    expect(p.oldest?.version_id).toBe("d0"); // earliest created_at
    expect(p.message).toMatch(/Discard the oldest/i);
  });
});
