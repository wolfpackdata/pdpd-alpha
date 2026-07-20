import { useState } from "react";

import { runTurn, type TurnEvent } from "../api/editor";
import { isUnchanged, textDiff, type DiffSegment } from "./diff";
import { StoreInstructions } from "./StoreInstructions";

// A conversation entry: the user's ask, Petey's reply (streamed), an on-request diff card, or a
// two-register system note (a safe failure).
type Entry =
  | { id: number; role: "user"; text: string }
  | { id: number; role: "petey"; text: string; streaming: boolean }
  | { id: number; role: "diff"; segments: DiffSegment[]; unchanged: boolean }
  | { id: number; role: "system"; text: string };

interface Props {
  storeId: string;
  pdpId: string;
  csrfToken: string;
  // The live/pristine body — the "before" side of an on-request diff.
  baseBody: string;
  // The current WIP body — the "after" side; a turn overwrites it.
  currentBody: string;
  userContext: string;
  onSaveUserContext: (text: string) => Promise<void>;
  // A turn applied — hand the new body up so the preview and undo state follow.
  onTurnApplied: (body: string, turnCount: number, undoAvailable: boolean) => void;
  onUndo: () => void;
  undoAvailable: boolean;
  collapsed: boolean;
  onToggleCollapsed: () => void;
}

// The merchant asked to see a diff — the one place the word "diff" is allowed (design principle
// 4: the user opted into it). Match the natural asks without turning every "difference" into one.
const DIFF_INTENT = /\b(diff|what changed|show(?:\s+me)?\s+the\s+changes?|compare\s+the\s+text)\b/i;

let nextId = 1;

/**
 * The chat drawer — Petey (design principle 5, component inventory §2). Slots top to bottom: the
 * store-instructions editor (the user's own context, self-only), then the conversation, then the
 * prompt. NL turns stream over SSE. A typed "show me a diff" yields the text diff **card in the
 * conversation** — never an overlay on the preview. Copy is merchant-native: Petey publishes and
 * versions; it never "deploys", "commits", or runs a "judge".
 */
export function ChatDrawer({
  storeId,
  pdpId,
  csrfToken,
  baseBody,
  currentBody,
  userContext,
  onSaveUserContext,
  onTurnApplied,
  onUndo,
  undoAvailable,
  collapsed,
  onToggleCollapsed,
}: Props) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);

  function append(entry: Entry) {
    setEntries((prev) => [...prev, entry]);
  }

  function showDiff() {
    append({
      id: nextId++,
      role: "diff",
      segments: textDiff(baseBody, currentBody),
      unchanged: isUnchanged(baseBody, currentBody),
    });
  }

  async function send() {
    const ask = prompt.trim();
    if (!ask || busy) return;
    setPrompt("");
    append({ id: nextId++, role: "user", text: ask });

    // A diff request is answered locally — no model turn (the preview is never annotated).
    if (DIFF_INTENT.test(ask)) {
      showDiff();
      return;
    }

    const peteyId = nextId++;
    append({ id: peteyId, role: "petey", text: "", streaming: true });
    setBusy(true);

    const patch = (fn: (e: Extract<Entry, { role: "petey" }>) => Entry) =>
      setEntries((prev) => prev.map((e) => (e.id === peteyId && e.role === "petey" ? fn(e) : e)));

    try {
      await runTurn(storeId, pdpId, ask, csrfToken, (ev: TurnEvent) => {
        if (ev.event === "delta") {
          patch((e) => ({ ...e, text: e.text + ev.data.text }));
        } else if (ev.event === "complete") {
          patch(() => ({
            id: peteyId,
            role: "petey",
            text: "Done — your version is updated. Take a look.",
            streaming: false,
          }));
          onTurnApplied(ev.data.body, ev.data.turn_count, ev.data.undo_available);
        } else if (ev.event === "error") {
          // Safe-failure, two registers: what is safe first, then that it didn't complete.
          setEntries((prev) => prev.filter((e) => e.id !== peteyId));
          append({
            id: nextId++,
            role: "system",
            text: "Your live site is untouched — that request didn't complete. Try again.",
          });
        }
      });
    } catch {
      setEntries((prev) => prev.filter((e) => e.id !== peteyId));
      append({
        id: nextId++,
        role: "system",
        text: "Your live site is untouched — that request didn't complete. Try again.",
      });
    } finally {
      setBusy(false);
    }
  }

  if (collapsed) {
    return (
      <aside className="chat-drawer is-collapsed" aria-label="Petey">
        <button type="button" className="drawer-reopen" onClick={onToggleCollapsed}>
          Open Petey
        </button>
      </aside>
    );
  }

  return (
    <aside className="chat-drawer" aria-label="Petey">
      <header className="drawer-header">
        <span className="petey-avatar" aria-hidden="true">
          P
        </span>
        <span className="petey-name">Petey</span>
        <button
          type="button"
          className="drawer-collapse"
          aria-label="Collapse Petey"
          onClick={onToggleCollapsed}
        >
          ×
        </button>
      </header>

      <StoreInstructions text={userContext} onSave={onSaveUserContext} />

      <div className="conversation" aria-live="polite" aria-label="Conversation">
        {entries.length === 0 && (
          <p className="conversation-empty">
            Tell me what to change on this page — I'll rewrite it and you'll see it here.
          </p>
        )}
        {entries.map((e) => {
          if (e.role === "user") {
            return (
              <div key={e.id} className="turn turn-user">
                {e.text}
              </div>
            );
          }
          if (e.role === "petey") {
            return (
              <div key={e.id} className="turn turn-petey">
                {e.text || (e.streaming ? "Working on it…" : "")}
              </div>
            );
          }
          if (e.role === "system") {
            return (
              <div key={e.id} className="turn turn-system" role="status">
                {e.text}
              </div>
            );
          }
          return <DiffCard key={e.id} segments={e.segments} unchanged={e.unchanged} />;
        })}
      </div>

      <div className="prompt-row">
        <div className="prompt-tools">
          <button
            type="button"
            className="btn btn-secondary undo-btn"
            disabled={!undoAvailable}
            onClick={onUndo}
          >
            Undo
          </button>
          <button
            type="button"
            className="btn btn-secondary diff-btn"
            onClick={() => {
              append({ id: nextId++, role: "user", text: "Show me what changed" });
              showDiff();
            }}
          >
            Show changes
          </button>
        </div>
        <form
          className="prompt-form"
          onSubmit={(e) => {
            e.preventDefault();
            void send();
          }}
        >
          <input
            type="text"
            className="input prompt-input"
            aria-label="Ask Petey to change this page"
            placeholder="e.g. tighten the opening and add a size note"
            value={prompt}
            disabled={busy}
            onChange={(e) => setPrompt(e.target.value)}
          />
          <button type="submit" className="btn btn-primary send-btn" disabled={busy || !prompt.trim()}>
            {busy ? "Working…" : "Send"}
          </button>
        </form>
      </div>
    </aside>
  );
}

function DiffCard({ segments, unchanged }: { segments: DiffSegment[]; unchanged: boolean }) {
  return (
    <div className="turn diff-card" data-testid="diff-card">
      <div className="section-title diff-card-title">What changed</div>
      {unchanged ? (
        <p className="diff-empty">No text changes yet.</p>
      ) : (
        <p className="diff-body">
          {segments.map((seg, i) =>
            seg.op === "same" ? (
              <span key={i}>{seg.text}</span>
            ) : (
              <span key={i} className={`diff-${seg.op}`} data-op={seg.op}>
                {seg.text}
              </span>
            ),
          )}
        </p>
      )}
    </div>
  );
}
