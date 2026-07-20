import * as copy from "./copy";

interface Props {
  title: string;
  body: string;
  cta: string;
  busy: boolean;
  busyLabel: string;
  onConfirm: () => void;
  onCancel: () => void;
}

/**
 * The revert confirmation — spec 01 §11's *are you sure*.
 *
 * Deliberately a plain confirmation and **not** the publish path's typed override. The two look
 * superficially similar and mean opposite things: the override exists to make overruling a safety
 * finding hostile enough that it never becomes a reflex, whereas a revert is the safe direction —
 * it puts wording back that was already live on this store, costs nothing, and adds rather than
 * erases. Making it hostile would train merchants to hesitate before the one action that fixes a
 * bad publish.
 *
 * The safety checks still run, invisibly (spec 01 §10). They are not what this dialog is asking
 * about; it asks only about the write itself, which is why the body states the three guarantees a
 * merchant would otherwise wonder about — nothing is deleted, it costs nothing, media stays.
 *
 * The same component carries the run-scope variant (design 05 §3): identical shape, different
 * copy, because "put this batch back" is the same decision at a different scale.
 */
export function RevertConfirm({
  title,
  body,
  cta,
  busy,
  busyLabel,
  onConfirm,
  onCancel,
}: Props) {
  return (
    <div className="vm-confirm" role="dialog" aria-label={title} aria-modal="false">
      <h4 className="vm-confirm-title">{title}</h4>
      <p className="vm-confirm-body">{body}</p>
      <div className="vm-confirm-actions">
        <button type="button" className="btn btn-primary" onClick={onConfirm} disabled={busy}>
          {busy ? busyLabel : cta}
        </button>
        <button type="button" className="btn btn-secondary" onClick={onCancel} disabled={busy}>
          {copy.REVERT_CANCEL}
        </button>
      </div>
    </div>
  );
}
