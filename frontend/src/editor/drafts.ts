// Draft-economics logic, as pure functions (spec 01 §4.3, design 04 §B2). Up to 10 draft PDPs
// per PDP; an 11th prompts a discard with the OLDEST as the one-click default. Kept out of the
// component so the cap/discard rule is unit-testable and matches the backend cap exactly.

import type { DraftSummary } from "../api/editor";

// The ruled cap: 10 draft PDPs per PDP (spec 01 §4.3). The 11th save triggers the discard prompt.
export const DRAFT_CAP = 10;

export function atCap(drafts: readonly DraftSummary[]): boolean {
  return drafts.length >= DRAFT_CAP;
}

/**
 * The oldest draft — the one-click discard default when the cap is hit. Ordered by `created_at`
 * (a missing timestamp sorts oldest, since an unstamped row predates the timestamped contract);
 * ties fall back to list order (the backend returns newest-or-oldest first consistently).
 */
export function oldestDraft(drafts: readonly DraftSummary[]): DraftSummary | null {
  if (drafts.length === 0) return null;
  return drafts.reduce((oldest, d) => {
    const a = oldest.created_at ?? "";
    const b = d.created_at ?? "";
    return b < a ? d : oldest;
  });
}

export interface DiscardPrompt {
  atCap: boolean;
  oldest: DraftSummary | null;
  // The count remaining before the cap — surfaced as a lifetime/economy hint in the tray.
  remaining: number;
  message: string;
}

/** The state the drafts tray needs to decide whether saving requires a discard first. */
export function discardPrompt(drafts: readonly DraftSummary[]): DiscardPrompt {
  const full = atCap(drafts);
  return {
    atCap: full,
    oldest: full ? oldestDraft(drafts) : null,
    remaining: Math.max(0, DRAFT_CAP - drafts.length),
    message: full
      ? `You have ${DRAFT_CAP} saved versions on this page — the most pdpd keeps. ` +
        `Discard the oldest to save this one.`
      : `Saved versions: ${drafts.length} of ${DRAFT_CAP}.`,
  };
}
