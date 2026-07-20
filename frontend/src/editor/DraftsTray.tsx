import { useCallback, useEffect, useState } from "react";

import {
  discardDraft,
  listDrafts,
  saveDraft,
  type DraftSummary,
} from "../api/editor";
import { discardPrompt } from "./drafts";

interface Props {
  storeId: string;
  pdpId: string;
  csrfToken: string;
}

// The pending cap prompt: a save was blocked at the 10-draft cap; the oldest is the one-click
// discard default (spec 01 §4.3).
type CapPrompt = { oldest: DraftSummary | null; message: string } | null;

/**
 * The draft PDP tray (component inventory §2, spec 01 §4.3). Save-as-draft forks the current WIP;
 * the tray lists saved drafts (≤10). The 11th save triggers the discard prompt — the oldest draft
 * is the one-click default — because keeping a direction is deliberate, but the cap is firm. A
 * saved draft is not a publish: nothing here reaches the live store.
 */
export function DraftsTray({ storeId, pdpId, csrfToken }: Props) {
  const [drafts, setDrafts] = useState<DraftSummary[]>([]);
  const [busy, setBusy] = useState(false);
  const [capPrompt, setCapPrompt] = useState<CapPrompt>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setDrafts(await listDrafts(storeId, pdpId));
    } catch {
      // The list endpoint lands with unit 3; until then the tray shows only what it just saved.
    }
  }, [storeId, pdpId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function onSave() {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await saveDraft(storeId, pdpId, csrfToken);
      if (result.ok) {
        setCapPrompt(null);
        await refresh();
        // Optimistic: if the list endpoint isn't live yet, still reflect the new draft.
        setDrafts((prev) =>
          prev.some((d) => d.version_id === result.draft.version_id)
            ? prev
            : [result.draft, ...prev],
        );
      } else {
        setCapPrompt({ oldest: result.oldest, message: result.message });
      }
    } catch {
      setError("Couldn't save this version. Try again.");
    } finally {
      setBusy(false);
    }
  }

  async function discardOldestAndSave() {
    const oldest = capPrompt?.oldest ?? null;
    if (!oldest) return;
    setBusy(true);
    setError(null);
    try {
      await discardDraft(storeId, pdpId, oldest.version_id, csrfToken);
      await refresh();
      setCapPrompt(null);
      // Retry the save now that there's room.
      const result = await saveDraft(storeId, pdpId, csrfToken);
      if (result.ok) await refresh();
    } catch {
      setError("Couldn't discard the oldest version. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const prompt = discardPrompt(drafts);

  return (
    <section className="drafts-tray" aria-label="Saved versions">
      <div className="drafts-head">
        <span className="section-title">Saved versions</span>
        <button
          type="button"
          className="btn btn-secondary save-draft-btn"
          disabled={busy}
          onClick={onSave}
        >
          Save this version
        </button>
      </div>

      <p className="drafts-hint">{prompt.message}</p>

      {drafts.length > 0 && (
        <ul className="drafts-list">
          {drafts.map((d, i) => (
            <li key={d.version_id} className="draft-row">
              <span className="draft-label">Version {drafts.length - i}</span>
              <span className="draft-meta">{d.created_at ?? "just now"}</span>
            </li>
          ))}
        </ul>
      )}

      {capPrompt && (
        <div className="cap-prompt" role="alertdialog" aria-label="Saved-version cap reached">
          <p className="cap-message">{capPrompt.message}</p>
          <div className="cap-actions">
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy || !capPrompt.oldest}
              onClick={discardOldestAndSave}
            >
              Discard the oldest and save
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busy}
              onClick={() => setCapPrompt(null)}
            >
              Keep all — don't save
            </button>
          </div>
        </div>
      )}

      {error && (
        <p className="drafts-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
