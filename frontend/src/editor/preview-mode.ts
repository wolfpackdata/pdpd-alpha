// The preview pane's compare-mode logic, as pure state (design 03 §6, spec 01 §4.4). Kept out
// of the component so the ruled behaviors are unit-testable without a DOM:
//
//   * carousel is the DEFAULT compare — two states only: the edited side (the WIP PDP, or a
//     loaded past version that replaces it) ↔ the live published PDP;
//   * side-by-side is a toggle with a fixed window (aspect ratios line up) and linked scrolling;
//   * the "unlink scroll" toggle is visible ONLY in side-by-side and RESETS to linked whenever
//     the loaded WIP/draft changes (the ruling);
//   * the mobile-width device toggle constrains the frame to phone width — the content inside
//     stays exactly-as-live (the frame is chrome-drawn, never an annotation).
//
// The preview is never annotated (design principle 1): nothing here adds highlight/badge/diff —
// a diff is a conversation artifact (see diff.ts), never a preview overlay.

export type CompareMode = "carousel" | "side_by_side";
export type Device = "desktop" | "mobile";
// The two carousel slots — the only two states the carousel ever shows.
export type CarouselSlot = "edited" | "live";

// The mobile-width frame (design 03 §6 / summary 03 §6: ~375–430px). 390px sits mid-range
// (iPhone-class); the desktop frame is unconstrained.
export const MOBILE_FRAME_WIDTH = 390;

export interface PreviewState {
  mode: CompareMode;
  device: Device;
  // Which carousel slot is showing (carousel mode only); the indicator reads "1 of 2".
  slot: CarouselSlot;
  // Linked scrolling in side-by-side; meaningless in carousel. Resets to true on a load change.
  linkedScroll: boolean;
}

export function initialPreviewState(): PreviewState {
  return { mode: "carousel", device: "desktop", slot: "edited", linkedScroll: true };
}

export function toggleMode(s: PreviewState): PreviewState {
  return { ...s, mode: s.mode === "carousel" ? "side_by_side" : "carousel" };
}

export function setMode(s: PreviewState, mode: CompareMode): PreviewState {
  return { ...s, mode };
}

export function toggleDevice(s: PreviewState): PreviewState {
  return { ...s, device: s.device === "desktop" ? "mobile" : "desktop" };
}

export function setSlot(s: PreviewState, slot: CarouselSlot): PreviewState {
  return { ...s, slot };
}

/** Flip the carousel to the other of its two states. */
export function nextSlot(s: PreviewState): PreviewState {
  return { ...s, slot: s.slot === "edited" ? "live" : "edited" };
}

/** The "unlink scroll" toggle — visible only in side-by-side. */
export function toggleLinkedScroll(s: PreviewState): PreviewState {
  return { ...s, linkedScroll: !s.linkedScroll };
}

/**
 * A new WIP/draft was loaded (a turn, an undo, a draft opened, a version loaded). The ruled
 * reset: linked scrolling returns to linked, and the carousel returns to the edited slot so the
 * user sees their change first. Mode and device are the user's standing choices — untouched.
 */
export function onLoadChange(s: PreviewState): PreviewState {
  return { ...s, linkedScroll: true, slot: "edited" };
}

/** The frame width the preview renders at, given the device toggle. `null` = unconstrained. */
export function frameWidth(device: Device): number | null {
  return device === "mobile" ? MOBILE_FRAME_WIDTH : null;
}

/** The position indicator copy for the carousel ("1 of 2" / "2 of 2"), accessibility §10. */
export function slotPosition(slot: CarouselSlot): string {
  return slot === "edited" ? "1 of 2" : "2 of 2";
}
