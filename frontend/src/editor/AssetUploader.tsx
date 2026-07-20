import { useRef, useState } from "react";

import { isVideoFile, uploadAsset, VIDEO_REFUSAL_COPY, type MediaItem } from "../api/editor";

interface Props {
  storeId: string;
  pdpId: string;
  csrfToken: string;
}

// A chosen asset waiting on the "where should this go?" placement answer (spec 01 §5).
type Pending =
  | { source: "file"; file: File; name: string }
  | { source: "youtube"; url: string; name: string }
  | null;

/**
 * The asset uploader (component inventory §2, spec 01 §5). Any file type EXCEPT video files;
 * a video is refused with the YouTube alternative stated (and encouraged). On a valid pick, the
 * conversational **placement prompt** asks "add it to this page, or store it for later?" — media
 * is additive only (appended after existing media, the primary image untouched), enforced by the
 * backend; this UI never offers a primary-slot or reorder-of-primary action.
 */
export function AssetUploader({ storeId, pdpId, csrfToken }: Props) {
  const [pending, setPending] = useState<Pending>(null);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [youtube, setYoutube] = useState("");
  const [added, setAdded] = useState<MediaItem | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  function chooseFile(file: File | undefined) {
    setError(null);
    setAdded(null);
    if (!file) return;
    if (isVideoFile(file)) {
      // Video files are refused — the one hard "no" in uploads, with the YouTube path offered.
      setRefusal(VIDEO_REFUSAL_COPY);
      setPending(null);
      return;
    }
    setRefusal(null);
    setPending({ source: "file", file, name: file.name });
  }

  function addYoutube() {
    const url = youtube.trim();
    if (!url) return;
    setRefusal(null);
    setError(null);
    setAdded(null);
    setPending({ source: "youtube", url, name: url });
    setYoutube("");
  }

  async function place(placement: "on_page" | "stored") {
    if (!pending || busy) return;
    setBusy(true);
    setError(null);
    try {
      const item = await uploadAsset(storeId, pdpId, csrfToken, {
        file: pending.source === "file" ? pending.file : undefined,
        youtubeUrl: pending.source === "youtube" ? pending.url : undefined,
        placement,
      });
      setAdded(item);
      setPending(null);
      if (fileRef.current) fileRef.current.value = "";
    } catch {
      setError("Couldn't add that. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="asset-uploader" aria-label="Add media">
      <span className="section-title">Add media</span>

      <div className="asset-inputs">
        <label className="asset-file">
          <span className="asset-file-label">Upload an image or file</span>
          <input
            ref={fileRef}
            type="file"
            className="asset-file-input"
            aria-label="Upload an image or file"
            onChange={(e) => chooseFile(e.target.files?.[0])}
          />
        </label>

        <div className="asset-youtube">
          <input
            type="text"
            className="input"
            aria-label="YouTube link"
            placeholder="Paste a YouTube link"
            value={youtube}
            onChange={(e) => setYoutube(e.target.value)}
          />
          <button type="button" className="btn btn-secondary" onClick={addYoutube}>
            Add video link
          </button>
        </div>
      </div>

      {refusal && (
        <p className="asset-refusal" role="status">
          {refusal}
        </p>
      )}

      {pending && (
        <div className="placement-prompt" role="group" aria-label="Where should this go?">
          <p className="placement-copy">
            Where should <strong>{pending.name}</strong> go? It'll be added after your existing
            media — your main image stays exactly where it is.
          </p>
          <div className="placement-actions">
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy}
              onClick={() => void place("on_page")}
            >
              Add it to this page
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busy}
              onClick={() => void place("stored")}
            >
              Store it for later
            </button>
          </div>
        </div>
      )}

      {added && (
        <p className="asset-added" role="status">
          {added.kind === "youtube_link" ? "Video link added" : "Media added"}
          {added.placement === "stored" ? " — stored for later." : " to this page."}
        </p>
      )}

      {error && (
        <p className="asset-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
