import { useEffect, useRef, useState } from "react";

import {
  looksLikeUrl,
  resolveUrl,
  searchIdentifiers,
  type PdpMatch,
  type SearchHit,
} from "../api/editor";

interface Props {
  storeId: string;
  onLoad: (pdp: PdpMatch) => void;
}

type Notice = { kind: "info" | "refused"; text: string } | null;

/**
 * The topbar omnibox (spec 01 §3, component inventory §1). Two behaviors from one field:
 *
 *   * a pasted public URL is **no-click straight-to-load** — resolve fires the moment a URL is
 *     recognized in the field; and
 *   * typed text searches the ingested identifier index (SKU, UPC, variant/parent id, title,
 *     URL) and offers ranked matches.
 *
 * Failure copy is merchant-native: a page not in this store says so (with a switch hint when it
 * belongs to another connected store), and a page on an unconnected store is refused — the
 * plagiarism gate, stated as the reason it exists.
 */
export function Omnibox({ storeId, onLoad }: Props) {
  const [text, setText] = useState("");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [notice, setNotice] = useState<Notice>(null);
  const [busy, setBusy] = useState(false);
  const pastedRef = useRef(false);

  // Debounced identifier search for typed (non-URL) text.
  useEffect(() => {
    const q = text.trim();
    if (!q || looksLikeUrl(q)) {
      setHits([]);
      return;
    }
    let cancelled = false;
    const t = setTimeout(async () => {
      try {
        const matches = await searchIdentifiers(storeId, q);
        if (!cancelled) setHits(matches);
      } catch {
        if (!cancelled) setHits([]);
      }
    }, 180);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [text, storeId]);

  async function straightToLoad(url: string) {
    setBusy(true);
    setNotice(null);
    try {
      const result = await resolveUrl(storeId, url);
      if (result.outcome === "loaded" && result.pdp) {
        setText("");
        setHits([]);
        onLoad(result.pdp);
      } else if (result.outcome === "not_in_this_store") {
        setNotice({
          kind: "info",
          text:
            result.message ??
            (result.switch_to_store_id
              ? "That page is on another store you're connected to — switch stores to open it."
              : "That page isn't in this store."),
        });
      } else {
        setNotice({
          kind: "refused",
          text:
            result.message ??
            "pdpd only opens pages from a store you've proven is yours. This one isn't connected.",
        });
      }
    } catch {
      setNotice({ kind: "info", text: "Couldn't reach that page. Try again." });
    } finally {
      setBusy(false);
    }
  }

  // Paste = straight-to-load: if the pasted content is a URL, resolve immediately (no click).
  function handlePaste(e: React.ClipboardEvent<HTMLInputElement>) {
    const pasted = e.clipboardData.getData("text").trim();
    if (looksLikeUrl(pasted)) {
      e.preventDefault();
      pastedRef.current = true;
      setText(pasted);
      void straightToLoad(pasted);
    }
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const q = text.trim();
    if (!q) return;
    if (looksLikeUrl(q)) void straightToLoad(q);
    else if (hits[0]) onLoad(hits[0].pdp);
  }

  return (
    <form className="omnibox" role="search" onSubmit={handleSubmit}>
      <input
        type="text"
        className="input omnibox-input"
        aria-label="Load a product page"
        placeholder="Paste a product URL from your site, or search by SKU, title, or ID"
        value={text}
        disabled={busy}
        onChange={(e) => setText(e.target.value)}
        onPaste={handlePaste}
      />

      {notice && (
        <div className={`omnibox-notice ${notice.kind}`} role="status">
          {notice.text}
        </div>
      )}

      {hits.length > 0 && (
        <ul className="omnibox-results" role="listbox" aria-label="Matches">
          {hits.map((h) => (
            <li key={h.pdp.pdp_id} role="option" aria-selected={false}>
              <button
                type="button"
                className="omnibox-result"
                onClick={() => {
                  setText("");
                  setHits([]);
                  onLoad(h.pdp);
                }}
              >
                <span className="result-title">{h.pdp.title ?? h.pdp.platform_product_id}</span>
                <span className="result-meta">
                  {h.pdp.sku ? `SKU ${h.pdp.sku}` : h.matched_field}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </form>
  );
}
