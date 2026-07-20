// The editor's API layer (spec 01 §3/§4/§5/§17, design 04 §B/§F) — the single place the editor
// names its backend routes. The omnibox, the editor session (load / NL turn over SSE / undo /
// save-as-draft), draft economics, media, and the store-user context layer.
//
// Everything here is **sandboxed** by construction: the backend editor path imports no adapter,
// so no call in this module can reach a live store (THE SANDBOX GUARANTEE, M2). Mutating routes
// carry the session CSRF token in `X-CSRF-Token` (the backend's double-submit guard).

import {
  AUTH_SESSION_PATH,
  editorDraftItemPath,
  editorDraftPath,
  editorDraftsPath,
  editorLoadPath,
  editorMediaImagePath,
  editorMediaYoutubePath,
  editorTurnPath,
  editorUndoPath,
  omniboxResolvePath,
  omniboxSearchPath,
  userContextPath,
} from "./routes";

// --- errors ----------------------------------------------------------------------------------
export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(path, { headers: { Accept: "application/json" } });
  if (!res.ok) throw new ApiError(res.status, `GET ${path} failed (${res.status})`);
  return (await res.json()) as T;
}

async function detailOf(res: Response, fallback: string): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: string };
    if (body.detail) return body.detail;
  } catch {
    /* non-JSON body — keep the fallback */
  }
  return fallback;
}

function mutatingHeaders(csrfToken: string): HeadersInit {
  return {
    "Content-Type": "application/json",
    Accept: "application/json",
    "X-CSRF-Token": csrfToken,
  };
}

// --- session (the CSRF token the mutating routes require) ------------------------------------
export interface AuthSession {
  user_id: string;
  email: string;
  scope: string;
  csrf_token: string;
}

export async function fetchAuthSession(): Promise<AuthSession> {
  return getJson<AuthSession>(AUTH_SESSION_PATH);
}

// --- omnibox (spec 01 §3) --------------------------------------------------------------------
export interface PdpMatch {
  pdp_id: string;
  platform_product_id: string;
  platform_variant_id: string | null;
  sku: string | null;
  upc: string | null;
  parent_id: string | null;
  title: string | null;
  url: string | null;
}

// "loaded" = straight-to-load; "not_in_this_store" = maybe another connected store; "refused"
// = the plagiarism gate (a store you haven't proven access to).
export interface ResolveResult {
  outcome: "loaded" | "not_in_this_store" | "refused";
  pdp: PdpMatch | null;
  switch_to_store_id: string | null;
  message: string | null;
}

export async function resolveUrl(storeId: string, url: string): Promise<ResolveResult> {
  return getJson<ResolveResult>(omniboxResolvePath(storeId, url));
}

export interface SearchHit {
  pdp: PdpMatch;
  matched_field: string;
  score: number;
}

export async function searchIdentifiers(storeId: string, q: string): Promise<SearchHit[]> {
  const body = await getJson<{ matches: SearchHit[] }>(omniboxSearchPath(storeId, q));
  return body.matches;
}

// A pasted string is a URL (→ straight-to-load) when it parses as http(s); otherwise it is a
// typed identifier query (spec 01 §3: "a pasted public URL is no-click straight-to-load").
export function looksLikeUrl(text: string): boolean {
  const t = text.trim();
  if (!/^https?:\/\//i.test(t)) return false;
  try {
    // eslint-disable-next-line no-new
    new URL(t);
    return true;
  } catch {
    return false;
  }
}

// --- editor session (spec 01 §4) -------------------------------------------------------------
export interface LoadedCss {
  template_id: string;
  source: string;
  variant_signature: string;
  content: string;
  defined_classes: string[];
}

export interface LoadedSession {
  pdp_id: string;
  wip_id: string;
  loaded_version_id: string;
  version_kind: string;
  body: string;
  fields: Record<string, unknown>;
  css: LoadedCss;
  admin_context: string | null;
  user_context: string | null;
  user_context_reminder: boolean;
  turn_count: number;
  undo_available: boolean;
  expires_at: string;
  greyed_media: unknown[];
}

export async function loadPdp(storeId: string, pdpId: string): Promise<LoadedSession> {
  return getJson<LoadedSession>(editorLoadPath(storeId, pdpId));
}

// --- the NL turn: SSE over a POST (spec 02 §3's accepted transport shape) --------------------
export type TurnEvent =
  | { event: "accepted"; data: { prompt: string } }
  | { event: "delta"; data: { text: string } }
  | {
      event: "complete";
      data: {
        status: string;
        body: string;
        turn_count: number;
        undo_available: boolean;
        model: string | null;
      };
    }
  | {
      event: "error";
      data: { status: string; reason: string; turn_count: number; undo_available: boolean };
    };

/**
 * Run one NL turn, consuming the Server-Sent-Events stream chunk by chunk. `onEvent` fires for
 * every parsed event as it arrives (the drawer streams `delta`s into the live turn). A turn that
 * fails safely (model error, lost mask token, class-emission violation) arrives as an `error`
 * event with the WIP unchanged — it is never thrown.
 */
export async function runTurn(
  storeId: string,
  pdpId: string,
  prompt: string,
  csrfToken: string,
  onEvent: (event: TurnEvent) => void,
): Promise<void> {
  const res = await fetch(editorTurnPath(storeId, pdpId), {
    method: "POST",
    headers: mutatingHeaders(csrfToken),
    body: JSON.stringify({ prompt }),
  });
  if (!res.ok) {
    throw new ApiError(res.status, await detailOf(res, `turn failed (${res.status})`));
  }
  if (!res.body) {
    // No stream (some test/mock transports) — parse the whole text body as SSE.
    for (const ev of parseSse(await res.text())) onEvent(ev);
    return;
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    // Dispatch every complete event (delimited by a blank line), keep the remainder buffered.
    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      const ev = parseSseBlock(block);
      if (ev) onEvent(ev);
    }
  }
  const tail = parseSseBlock(buffer);
  if (tail) onEvent(tail);
}

function parseSseBlock(block: string): TurnEvent | null {
  if (!block.trim()) return null;
  let event: string | null = null;
  let data: unknown = null;
  for (const line of block.split("\n")) {
    if (line.startsWith("event: ")) event = line.slice("event: ".length).trim();
    else if (line.startsWith("data: ")) {
      try {
        data = JSON.parse(line.slice("data: ".length));
      } catch {
        data = null;
      }
    }
  }
  if (!event) return null;
  return { event, data } as TurnEvent;
}

export function parseSse(text: string): TurnEvent[] {
  const out: TurnEvent[] = [];
  for (const block of text.split("\n\n")) {
    const ev = parseSseBlock(block);
    if (ev) out.push(ev);
  }
  return out;
}

// --- undo (spec 01 §4.2) ---------------------------------------------------------------------
export interface UndoResult {
  undone: boolean;
  body: string;
  turn_count: number;
  undo_available: boolean;
  message: string | null;
}

export async function undoTurn(
  storeId: string,
  pdpId: string,
  csrfToken: string,
): Promise<UndoResult> {
  const res = await fetch(editorUndoPath(storeId, pdpId), {
    method: "POST",
    headers: mutatingHeaders(csrfToken),
  });
  if (!res.ok) throw new ApiError(res.status, await detailOf(res, `undo failed (${res.status})`));
  return (await res.json()) as UndoResult;
}

// --- drafts (spec 01 §4.3 — save is unit 2's route; list/discard are unit 3's) ---------------
export interface DraftSummary {
  version_id: string;
  kind: string;
  content_hash: string;
  created_at: string | null;
  turn_count?: number;
}

// Save-as-draft under the 10-per-PDP cap. A cap-reached backend answers 409 whose `detail` is a
// structured discard prompt (issue #34, landed): `{ reason, message, cap,
// default_discard_version_id, drafts: [{ version_id, content_hash, created_at }] }`. The oldest
// is the one-click discard default; the UI turns that into the cap/discard prompt. Under the cap
// the POST returns the saved DraftOut.
interface DraftCapDetail {
  reason?: string;
  message?: string;
  cap?: number;
  default_discard_version_id?: string | null;
  drafts?: { version_id: string; content_hash: string; created_at: string | null }[];
}

export type SaveDraftResult =
  | { ok: true; draft: DraftSummary }
  | { ok: false; reason: "cap"; oldest: DraftSummary | null; message: string };

export async function saveDraft(
  storeId: string,
  pdpId: string,
  csrfToken: string,
): Promise<SaveDraftResult> {
  const res = await fetch(editorDraftPath(storeId, pdpId), {
    method: "POST",
    headers: mutatingHeaders(csrfToken),
  });
  if (res.ok) {
    return { ok: true, draft: (await res.json()) as DraftSummary };
  }
  if (res.status === 409) {
    let oldest: DraftSummary | null = null;
    let message = "You have 10 saved versions on this page — the cap. Discard one to save this.";
    try {
      const body = (await res.json()) as { detail?: DraftCapDetail | string };
      const detail = body.detail;
      if (typeof detail === "string") {
        message = detail;
      } else if (detail) {
        if (detail.message) message = detail.message;
        // The oldest = the default discard target, resolved out of the returned draft list.
        const defaultId = detail.default_discard_version_id ?? null;
        const match = defaultId
          ? (detail.drafts ?? []).find((d) => d.version_id === defaultId)
          : undefined;
        if (match) {
          oldest = { version_id: match.version_id, kind: "draft", content_hash: match.content_hash, created_at: match.created_at };
        } else if (defaultId) {
          oldest = { version_id: defaultId, kind: "draft", content_hash: "", created_at: null };
        }
      }
    } catch {
      /* keep defaults */
    }
    return { ok: false, reason: "cap", oldest, message };
  }
  throw new ApiError(res.status, await detailOf(res, `save failed (${res.status})`));
}

export async function listDrafts(storeId: string, pdpId: string): Promise<DraftSummary[]> {
  const body = await getJson<{ drafts: DraftSummary[] }>(editorDraftsPath(storeId, pdpId));
  return body.drafts;
}

export async function discardDraft(
  storeId: string,
  pdpId: string,
  versionId: string,
  csrfToken: string,
): Promise<void> {
  const res = await fetch(editorDraftItemPath(storeId, pdpId, versionId), {
    method: "DELETE",
    headers: mutatingHeaders(csrfToken),
  });
  if (!res.ok) throw new ApiError(res.status, await detailOf(res, `discard failed (${res.status})`));
}

// --- media (spec 01 §5, issue #34 — additive only, primary frozen) --------------------------
// The UI speaks a two-door placement — "on_page" (place on this PDP) or "stored" (store for
// later). Unit 3's API names those `this_pdp` / `store_for_later`; the boundary translates.
type Placement = "on_page" | "stored";

// The backend's MediaOut (routers/media.py) — the landed create/list response shape.
interface MediaOut {
  id: string;
  pdp_id: string | null;
  draft_version_id: string | null;
  kind: "image" | "youtube_link";
  blob_ref: string | null;
  youtube_url: string | null;
  filename: string | null;
  content_type: string | null;
  added_by_pdpd: boolean;
  state: string;
  position: number | null;
}

// The editor's view of a media item. `placement` is derived: a placed item has a carousel
// position (>= 1, the primary slot 0 is frozen and pdpd never writes it); an unplaced
// store-for-later item has none.
export interface MediaItem {
  media_id: string;
  kind: "image" | "youtube_link";
  placement: Placement;
  position: number | null;
  added_by_pdpd: boolean;
  url: string | null;
  filename: string | null;
}

function toMediaItem(out: MediaOut): MediaItem {
  return {
    media_id: out.id,
    kind: out.kind,
    placement: out.position === null ? "stored" : "on_page",
    position: out.position,
    added_by_pdpd: out.added_by_pdpd,
    url: out.youtube_url ?? out.blob_ref,
    filename: out.filename,
  };
}

function targetOf(placement: Placement): "this_pdp" | "store_for_later" {
  return placement === "on_page" ? "this_pdp" : "store_for_later";
}

// pdpd accepts any file type except video files — a video is refused with the YouTube
// alternative stated (spec 01 §5). This copy is the refusal the UI shows before any upload.
export const VIDEO_REFUSAL_COPY =
  "pdpd doesn't take video files. Add the video as a YouTube link instead — it lands in the " +
  "gallery or the body, and it's the format we recommend.";

const VIDEO_EXT = /\.(mp4|mov|m4v|avi|wmv|mkv|webm|flv|mpe?g|3gp|ogv)$/i;

export function isVideoFile(file: { name: string; type?: string }): boolean {
  if (file.type && file.type.startsWith("video/")) return true;
  return VIDEO_EXT.test(file.name);
}

// The image endpoint takes the bytes as base64 JSON (routers/media.py ImageRequest), not
// multipart — convert the File to a bare base64 string (no data-URI prefix). FileReader is used
// (rather than File.arrayBuffer) so the read works uniformly across browsers and the test DOM.
function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result);
      const comma = result.indexOf(",");
      resolve(comma >= 0 ? result.slice(comma + 1) : result);
    };
    reader.onerror = () => reject(reader.error ?? new Error("could not read the file"));
    reader.readAsDataURL(file);
  });
}

export async function uploadAsset(
  storeId: string,
  pdpId: string,
  csrfToken: string,
  params: { file?: File; youtubeUrl?: string; placement: Placement },
): Promise<MediaItem> {
  // A YouTube link and an image are separate additive endpoints; both are JSON, both carry the
  // chosen placement `target` and this PDP's id (ignored by the backend for store-for-later).
  const target = targetOf(params.placement);
  let res: Response;
  if (params.youtubeUrl) {
    res = await fetch(editorMediaYoutubePath(storeId), {
      method: "POST",
      headers: mutatingHeaders(csrfToken),
      body: JSON.stringify({ youtube_url: params.youtubeUrl, target, pdp_id: pdpId }),
    });
  } else if (params.file) {
    res = await fetch(editorMediaImagePath(storeId), {
      method: "POST",
      headers: mutatingHeaders(csrfToken),
      body: JSON.stringify({
        content_base64: await fileToBase64(params.file),
        filename: params.file.name,
        content_type: params.file.type || null,
        target,
        pdp_id: pdpId,
      }),
    });
  } else {
    throw new ApiError(400, "an upload needs a file or a YouTube link");
  }
  if (!res.ok) throw new ApiError(res.status, await detailOf(res, `upload failed (${res.status})`));
  return toMediaItem((await res.json()) as MediaOut);
}

// --- store-user context (spec 01 §17) --------------------------------------------------------
export interface UserContext {
  store_id: string;
  text: string;
  updated_at: string | null;
  char_cap: number;
  reminder: boolean;
}

export async function fetchUserContext(storeId: string): Promise<UserContext> {
  return getJson<UserContext>(userContextPath(storeId));
}

export async function saveUserContext(
  storeId: string,
  csrfToken: string,
  text: string,
): Promise<UserContext> {
  const res = await fetch(userContextPath(storeId), {
    method: "PUT",
    headers: mutatingHeaders(csrfToken),
    body: JSON.stringify({ text }),
  });
  if (!res.ok) {
    throw new ApiError(res.status, await detailOf(res, `saving instructions failed (${res.status})`));
  }
  return (await res.json()) as UserContext;
}
