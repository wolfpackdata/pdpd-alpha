interface Props {
  onDismiss: () => void;
}

// The exact ruled copy (design 04 §F3, Ry 2026-07-17). A weeks-old instruction must never
// silently shape today's output — so the reminder returns each session with a non-blank context.
export const SESSION_REMINDER_COPY =
  "Review your general instructions before beginning. Make sure they apply to this session and " +
  "edit as needed.";

/**
 * The context-memory session reminder (design 04 §F3): a dismissible hover shown at
 * editing-session start when the user's store context is non-blank. It is not a blocking modal —
 * it hovers, states its one sentence, and dismisses.
 */
export function SessionReminder({ onDismiss }: Props) {
  return (
    <div className="session-reminder" role="status">
      <p className="reminder-copy">{SESSION_REMINDER_COPY}</p>
      <button type="button" className="reminder-dismiss" onClick={onDismiss}>
        Got it
      </button>
    </div>
  );
}
