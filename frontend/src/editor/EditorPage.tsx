import { useCallback, useEffect, useState } from "react";

import {
  fetchAuthSession,
  loadPdp,
  saveUserContext,
  undoTurn,
  type LoadedSession,
  type PdpMatch,
} from "../api/editor";
import { AssetUploader } from "./AssetUploader";
import { ChatDrawer } from "./ChatDrawer";
import { DraftsTray } from "./DraftsTray";
import { initialPreviewState, onLoadChange, type PreviewState } from "./preview-mode";
import { Omnibox } from "./Omnibox";
import { PreviewPane } from "./PreviewPane";
import { SessionReminder } from "./SessionReminder";
import { FreeClipboardPanel } from "../publish/FreeClipboardPanel";
import { PublishPanel } from "../publish/PublishPanel";
import "./EditorPage.css";
import "../publish/publish.css";

interface Props {
  storeId: string;
  storeName: string;
  /**
   * The store-account email the write authorization must match (the identity check, spec 01 §1).
   * Only the paid publish path uses it; the free path never authorizes a write.
   */
  storeEmail?: string;
  /**
   * Which publish path this store is on. Free is the safe default: on free pdpd hands the
   * merchant their description and never writes, so guessing wrong here can only under-reach.
   */
  tier?: "free" | "paid";
  /** Open the field-mapping screen (the route out of the §8 precondition block). */
  onOpenMapping?: (mappingPath: string) => void;
  /**
   * A version handed over by the Version Manager's *edit this version* (spec 01 §10).
   *
   * It loads the page normally — so the live side of the carousel is still what is on the
   * storefront right now — and then replaces the **WIP side** with the chosen version's content.
   * That asymmetry is the point: the merchant is comparing an old version against today's live
   * page, which is exactly the comparison that tells them whether to put it back.
   */
  versionHandoff?: {
    pdpId: string;
    versionId: string;
    fields: Record<string, string>;
    label: string;
  } | null;
  /** Reports whether the working copy differs from the live page — the hand-off warning's gate. */
  onWipDirtyChange?: (dirty: boolean) => void;
}

// The loaded editing session as the page holds it: the merchant CSS, the live baseline (the
// carousel's "live" side), the WIP body (the "edited" side), and the turn/undo state.
interface Session {
  pdpId: string;
  pdpTitle: string;
  css: string;
  liveBody: string;
  wipBody: string;
  turnCount: number;
  undoAvailable: boolean;
  userContext: string;
}

/**
 * The editor page — pdpd's product thesis surface (issue #35, design 04 §B). It opens on the
 * PAGE, not a blank chat canvas (design principle 3): the omnibox loads a PDP, the preview owns
 * the center rendered exactly-as-live in the merchant's CSS, and Petey is a drawer. Everything is
 * sandboxed — no control here can reach the live store this milestone.
 */
export function EditorPage({
  storeId,
  storeName,
  storeEmail = "",
  tier = "free",
  onOpenMapping,
  versionHandoff = null,
  onWipDirtyChange,
}: Props) {
  const [csrfToken, setCsrfToken] = useState("");
  const [session, setSession] = useState<Session | null>(null);
  const [preview, setPreview] = useState<PreviewState>(initialPreviewState());
  const [reminder, setReminder] = useState(false);
  const [reminderDismissed, setReminderDismissed] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const s = await fetchAuthSession();
        if (!cancelled) setCsrfToken(s.csrf_token);
      } catch {
        /* the mutating routes will surface their own auth error */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const openPdp = useCallback(
    async (pdp: PdpMatch) => {
      setLoading(true);
      setLoadError(null);
      try {
        const loaded: LoadedSession = await loadPdp(storeId, pdp.pdp_id);
        setSession({
          pdpId: loaded.pdp_id,
          pdpTitle: pdp.title ?? pdp.sku ?? "Your product page",
          css: loaded.css.content,
          liveBody: loaded.body,
          wipBody: loaded.body,
          turnCount: loaded.turn_count,
          undoAvailable: loaded.undo_available,
          userContext: loaded.user_context ?? "",
        });
        setPreview((p) => onLoadChange(p));
        // The session reminder returns each session with a non-blank user context (design F3).
        setReminder(loaded.user_context_reminder);
        setReminderDismissed(false);
      } catch {
        setLoadError(
          "pdpd needs your store's page styling to show this page exactly as it looks live. " +
            "Finish connecting your store, then try again.",
        );
      } finally {
        setLoading(false);
      }
    },
    [storeId],
  );

  const onTurnApplied = useCallback(
    (body: string, turnCount: number, undoAvailable: boolean) => {
      setSession((s) => (s ? { ...s, wipBody: body, turnCount, undoAvailable } : s));
      setPreview((p) => onLoadChange(p));
    },
    [],
  );

  const onUndo = useCallback(async () => {
    if (!session) return;
    try {
      const result = await undoTurn(storeId, session.pdpId, csrfToken);
      setSession((s) =>
        s ? { ...s, wipBody: result.body, turnCount: result.turn_count, undoAvailable: result.undo_available } : s,
      );
      setPreview((p) => onLoadChange(p));
    } catch {
      /* undo is best-effort; the empty-stack case is reported by the backend, not thrown */
    }
  }, [session, storeId, csrfToken]);

  const onSaveUserContext = useCallback(
    async (text: string) => {
      await saveUserContext(storeId, csrfToken, text);
      setSession((s) => (s ? { ...s, userContext: text } : s));
    },
    [storeId, csrfToken],
  );

  // --- the Version Manager hand-off (spec 01 §10's "edit this version") ------------------------
  // Load the page for real, then swap only the WIP side. Loading a version is NOT a revert and
  // must not look like one: nothing is published, the live side still shows the storefront, and
  // the merchant's next act is an ordinary publish if they want it.
  useEffect(() => {
    if (!versionHandoff) return;
    let cancelled = false;
    setLoading(true);
    void (async () => {
      try {
        const loaded: LoadedSession = await loadPdp(storeId, versionHandoff.pdpId);
        if (cancelled) return;
        const body = versionHandoff.fields.description ?? loaded.body;
        setSession({
          pdpId: loaded.pdp_id,
          pdpTitle: versionHandoff.label,
          css: loaded.css.content,
          liveBody: loaded.body,
          wipBody: body,
          turnCount: loaded.turn_count,
          undoAvailable: loaded.undo_available,
          userContext: loaded.user_context ?? "",
        });
        setPreview((p) => onLoadChange(p));
      } catch {
        if (!cancelled) {
          setLoadError("pdpd couldn't open that version in the editor. Nothing was changed.");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [versionHandoff, storeId]);

  // "Unsaved work" is an honest comparison, not a keystroke flag: the working copy differs from
  // what is live. A merchant who has only opened a page has nothing to lose and is not warned.
  useEffect(() => {
    onWipDirtyChange?.(session != null && session.wipBody !== session.liveBody);
  }, [session, onWipDirtyChange]);

  const [drawerCollapsed, setDrawerCollapsed] = useState(false);
  // The free path greys the preview out while the clipboard hand-off is up (spec 01 §8b): the
  // work stays on screen and untouched, it just isn't the thing being decided any more.
  const [previewGreyed, setPreviewGreyed] = useState(false);

  // Reloading the live page after a your-page-changed refusal — re-read, then re-present.
  const reloadLive = useCallback(() => {
    if (!session) return;
    void (async () => {
      try {
        const loaded: LoadedSession = await loadPdp(storeId, session.pdpId);
        setSession((s) => (s ? { ...s, liveBody: loaded.body } : s));
      } catch {
        /* the publish panel keeps showing the refusal it already reported */
      }
    })();
  }, [session, storeId]);

  return (
    <div className="editor-page">
      <div className="editor-topbar">
        <Omnibox storeId={storeId} onLoad={(pdp) => void openPdp(pdp)} />
      </div>

      {!session ? (
        <div className="editor-empty">
          {loading ? (
            <p className="editor-empty-copy">Opening your page…</p>
          ) : (
            <>
              <h2 className="editor-empty-title">{storeName} is connected</h2>
              <p className="editor-empty-copy">
                Paste any product's URL from your site up top — it opens here, exactly as it looks
                live, ready to work on.
              </p>
              {loadError && (
                <p className="editor-error" role="alert">
                  {loadError}
                </p>
              )}
            </>
          )}
        </div>
      ) : (
        <div className="editor-body">
          <div className="editor-main">
            {reminder && !reminderDismissed && (
              <SessionReminder onDismiss={() => setReminderDismissed(true)} />
            )}
            <div className={previewGreyed ? "preview-greyed" : undefined}>
              <PreviewPane
                editedHtml={session.wipBody}
                editedLabel="Your version"
                liveHtml={session.liveBody}
                css={session.css}
                state={preview}
                onStateChange={setPreview}
              />
            </div>

            {tier === "paid" ? (
              <PublishPanel
                storeId={storeId}
                pdpId={session.pdpId}
                csrfToken={csrfToken}
                storeEmail={storeEmail}
                onOpenMapping={onOpenMapping}
                onReloadLive={reloadLive}
              />
            ) : (
              <FreeClipboardPanel
                storeId={storeId}
                pdpId={session.pdpId}
                csrfToken={csrfToken}
                onGreyedChange={setPreviewGreyed}
              />
            )}

            <div className="editor-side-panels">
              <DraftsTray storeId={storeId} pdpId={session.pdpId} csrfToken={csrfToken} />
              <AssetUploader storeId={storeId} pdpId={session.pdpId} csrfToken={csrfToken} />
            </div>
          </div>

          <ChatDrawer
            storeId={storeId}
            pdpId={session.pdpId}
            csrfToken={csrfToken}
            baseBody={session.liveBody}
            currentBody={session.wipBody}
            userContext={session.userContext}
            onSaveUserContext={onSaveUserContext}
            onTurnApplied={onTurnApplied}
            onUndo={() => void onUndo()}
            undoAvailable={session.undoAvailable}
            collapsed={drawerCollapsed}
            onToggleCollapsed={() => setDrawerCollapsed((v) => !v)}
          />
        </div>
      )}
    </div>
  );
}
