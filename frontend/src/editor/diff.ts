// The text diff — a CONVERSATION artifact, never a preview overlay (design principle 1, spec 01
// §4.4: "a text diff appears in the conversation pane on request"). GitHub-style, word-level over
// the *visible text* (markup stripped): the merchant asked to see what changed in their copy, not
// a diff of HTML. Added = green, removed = coral (design 03 §6). Pure, so it is unit-testable.

export type DiffOp = "same" | "add" | "remove";

export interface DiffSegment {
  op: DiffOp;
  text: string;
}

/** Strip tags and collapse whitespace to the reading text — what the shopper actually sees. */
export function visibleText(html: string): string {
  return html
    .replace(/<[^>]*>/g, " ") // tags → a space, so words never merge across element boundaries
    .replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/\s+/g, " ")
    .replace(/\s+([.,;:!?)])/g, "$1") // ...but drop the space a stripped inline tag left before punctuation
    .trim();
}

// Split into diffable tokens: words and the whitespace between them, so re-joining is lossless
// and single-word edits read tightly.
function tokenize(text: string): string[] {
  return text.match(/\S+|\s+/g) ?? [];
}

/**
 * Word-level diff of two HTML fragments' visible text. Returns the merged segment list (same /
 * add / remove) in reading order — the shape the diff card renders. An LCS walk keeps unchanged
 * runs shared and marks only what actually moved.
 */
export function textDiff(beforeHtml: string, afterHtml: string): DiffSegment[] {
  const a = tokenize(visibleText(beforeHtml));
  const b = tokenize(visibleText(afterHtml));
  const n = a.length;
  const m = b.length;

  // LCS length table.
  const lcs: number[][] = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      lcs[i]![j] = a[i] === b[j] ? lcs[i + 1]![j + 1]! + 1 : Math.max(lcs[i + 1]![j]!, lcs[i]![j + 1]!);
    }
  }

  const raw: DiffSegment[] = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) {
      raw.push({ op: "same", text: a[i]! });
      i++;
      j++;
    } else if (lcs[i + 1]![j]! >= lcs[i]![j + 1]!) {
      raw.push({ op: "remove", text: a[i]! });
      i++;
    } else {
      raw.push({ op: "add", text: b[j]! });
      j++;
    }
  }
  while (i < n) raw.push({ op: "remove", text: a[i++]! });
  while (j < m) raw.push({ op: "add", text: b[j++]! });

  return coalesce(raw);
}

// Merge adjacent same-op segments so the rendered card has clean runs, not one span per word.
function coalesce(segments: DiffSegment[]): DiffSegment[] {
  const out: DiffSegment[] = [];
  for (const seg of segments) {
    const last = out[out.length - 1];
    if (last && last.op === seg.op) last.text += seg.text;
    else out.push({ ...seg });
  }
  return out;
}

/** True when the two fragments read identically — the card says "no text changes" instead. */
export function isUnchanged(beforeHtml: string, afterHtml: string): boolean {
  return visibleText(beforeHtml) === visibleText(afterHtml);
}
