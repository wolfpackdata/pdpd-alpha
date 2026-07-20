import { describe, expect, it } from "vitest";

import {
  frameWidth,
  initialPreviewState,
  MOBILE_FRAME_WIDTH,
  nextSlot,
  onLoadChange,
  setMode,
  slotPosition,
  toggleDevice,
  toggleLinkedScroll,
  toggleMode,
} from "./preview-mode";

describe("preview-mode logic (design 03 §6)", () => {
  it("defaults to carousel, desktop, edited slot, linked scroll", () => {
    const s = initialPreviewState();
    expect(s.mode).toBe("carousel");
    expect(s.device).toBe("desktop");
    expect(s.slot).toBe("edited");
    expect(s.linkedScroll).toBe(true);
  });

  it("carousel has exactly two states and flips between them", () => {
    let s = initialPreviewState();
    expect(slotPosition(s.slot)).toBe("1 of 2");
    s = nextSlot(s);
    expect(s.slot).toBe("live");
    expect(slotPosition(s.slot)).toBe("2 of 2");
    s = nextSlot(s);
    expect(s.slot).toBe("edited"); // only two states — it cycles back
  });

  it("toggles compare mode carousel ↔ side-by-side", () => {
    const s = toggleMode(initialPreviewState());
    expect(s.mode).toBe("side_by_side");
    expect(toggleMode(s).mode).toBe("carousel");
  });

  it("the mobile device toggle constrains the frame to phone width; desktop is unconstrained", () => {
    const s = toggleDevice(initialPreviewState());
    expect(s.device).toBe("mobile");
    expect(frameWidth(s.device)).toBe(MOBILE_FRAME_WIDTH);
    expect(MOBILE_FRAME_WIDTH).toBeGreaterThanOrEqual(375);
    expect(MOBILE_FRAME_WIDTH).toBeLessThanOrEqual(430);
    expect(frameWidth("desktop")).toBeNull();
  });

  it("unlink-scroll toggles only the linked flag", () => {
    const s = toggleLinkedScroll(initialPreviewState());
    expect(s.linkedScroll).toBe(false);
    expect(toggleLinkedScroll(s).linkedScroll).toBe(true);
  });

  it("a load change RESETS linked scroll to linked and returns to the edited slot", () => {
    // User unlinked scroll, flipped to the live slot, in side-by-side.
    let s = setMode(initialPreviewState(), "side_by_side");
    s = toggleLinkedScroll(s); // unlinked
    s = nextSlot(s); // showing live
    s = toggleDevice(s); // and on phone width
    const reset = onLoadChange(s);
    // The ruling: linked resets on a load change; the edited side shows first.
    expect(reset.linkedScroll).toBe(true);
    expect(reset.slot).toBe("edited");
    // Standing user choices — mode and device — are untouched.
    expect(reset.mode).toBe("side_by_side");
    expect(reset.device).toBe("mobile");
  });
});
