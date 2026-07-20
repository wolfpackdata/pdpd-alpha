import { useState } from "react";

const CHAR_CAP = 2000;

interface Props {
  text: string;
  onSave: (text: string) => Promise<void>;
}

/**
 * The store-instructions slot in the chat drawer (spec 01 §17, design 04 §F2). The user's OWN
 * context — self-only, applying to their sessions. Same field grammar as the admin store context
 * (2,000-char live counter), and the copy states plainly that admin instructions win on conflict.
 */
export function StoreInstructions({ text, onSave }: Props) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(text);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const over = draft.length > CHAR_CAP;

  async function save() {
    if (over) return;
    setSaving(true);
    setError(null);
    setSaved(false);
    try {
      await onSave(draft);
      setSaved(true);
    } catch {
      setError("Couldn't save your instructions. Try again.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="store-instructions">
      <button
        type="button"
        className="instructions-toggle"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        Your store instructions
        {text.trim() && !open ? <span className="instructions-dot" aria-hidden="true" /> : null}
      </button>
      {open && (
        <div className="instructions-body">
          <p className="instructions-help">
            Standing guidance for how Petey works on your pages. Applies to your sessions only —
            your store's admin instructions win where they conflict.
          </p>
          <textarea
            className="input instructions-input"
            aria-label="Your store instructions"
            rows={4}
            value={draft}
            onChange={(e) => {
              setDraft(e.target.value);
              setSaved(false);
            }}
          />
          <div className="instructions-footer">
            <span className={`char-counter${over ? " is-over" : ""}`}>
              {draft.length} / {CHAR_CAP}
            </span>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={saving || over}
              onClick={save}
            >
              {saving ? "Saving…" : "Save"}
            </button>
          </div>
          {saved && <p className="instructions-saved">Saved.</p>}
          {error && (
            <p className="instructions-error" role="alert">
              {error}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
