import { useState } from "react";

import {
  frameWidth,
  nextSlot,
  setMode,
  slotPosition,
  toggleDevice,
  toggleLinkedScroll,
  type PreviewState,
} from "./preview-mode";
import { SandboxFrame } from "./SandboxFrame";

interface Props {
  // The edited side: the WIP PDP, or a loaded past version that replaces it.
  editedHtml: string;
  editedLabel: string;
  // The live published PDP — the always-available compare target.
  liveHtml: string;
  css: string;
  state: PreviewState;
  onStateChange: (s: PreviewState) => void;
}

/**
 * The center of the editor — the preview (component inventory §2). Carousel is the default
 * compare (two states: the edited side ↔ the live published PDP); side-by-side is a toggle with a
 * fixed window and linked scrolling. The mobile-width device toggle sits upper-left. Everything
 * renders **exactly-as-live** in the merchant's CSS (design principle 1) — the chrome here draws
 * the frame and the controls, never touches the content.
 */
export function PreviewPane({
  editedHtml,
  editedLabel,
  liveHtml,
  css,
  state,
  onStateChange,
}: Props) {
  const width = frameWidth(state.device);
  const [linkedPos, setLinkedPos] = useState(0);

  // Side-by-side linked scroll: mirror one frame's scroll onto both when linked.
  const scrollProps = (which: "edited" | "live") =>
    state.mode === "side_by_side" && state.linkedScroll
      ? {
          scrollTop: linkedPos,
          onScroll: (top: number) => setLinkedPos(top),
        }
      : which === "edited"
        ? { onScroll: () => {} }
        : { onScroll: () => {} };

  return (
    <section className="preview-pane" aria-label="Preview">
      <div className="preview-toolbar">
        {/* Device toggle — upper-left (component inventory §2). */}
        <div className="preview-device" role="group" aria-label="Preview width">
          <button
            type="button"
            className={`device-btn${state.device === "desktop" ? " is-active" : ""}`}
            aria-pressed={state.device === "desktop"}
            onClick={() => state.device !== "desktop" && onStateChange(toggleDevice(state))}
          >
            Desktop
          </button>
          <button
            type="button"
            className={`device-btn${state.device === "mobile" ? " is-active" : ""}`}
            aria-pressed={state.device === "mobile"}
            onClick={() => state.device !== "mobile" && onStateChange(toggleDevice(state))}
          >
            Phone
          </button>
        </div>

        {/* Compare-mode toggle: carousel (default) vs side-by-side. */}
        <div className="preview-compare" role="group" aria-label="Compare">
          <button
            type="button"
            className={`compare-btn${state.mode === "carousel" ? " is-active" : ""}`}
            aria-pressed={state.mode === "carousel"}
            onClick={() => onStateChange(setMode(state, "carousel"))}
          >
            Carousel
          </button>
          <button
            type="button"
            className={`compare-btn${state.mode === "side_by_side" ? " is-active" : ""}`}
            aria-pressed={state.mode === "side_by_side"}
            onClick={() => onStateChange(setMode(state, "side_by_side"))}
          >
            Side by side
          </button>
          {/* The unlink toggle is visible ONLY in side-by-side (design 03 §6). */}
          {state.mode === "side_by_side" && (
            <button
              type="button"
              className={`compare-btn link-toggle${state.linkedScroll ? " is-active" : ""}`}
              aria-pressed={state.linkedScroll}
              onClick={() => onStateChange(toggleLinkedScroll(state))}
            >
              {state.linkedScroll ? "Scrolling together" : "Scroll separately"}
            </button>
          )}
        </div>
      </div>

      {state.mode === "carousel" ? (
        <div className="preview-stage carousel" data-device={state.device}>
          <div className="carousel-frame">
            <div className="frame-caption">
              {state.slot === "edited" ? editedLabel : "Live on your site"}
            </div>
            {state.slot === "edited" ? (
              <SandboxFrame
                html={editedHtml}
                css={css}
                frameWidth={width}
                testId="preview-frame-edited"
                label={editedLabel}
              />
            ) : (
              <SandboxFrame
                html={liveHtml}
                css={css}
                frameWidth={width}
                testId="preview-frame-live"
                label="Live on your site"
              />
            )}
          </div>
          <div className="carousel-controls">
            <button
              type="button"
              className="btn btn-secondary carousel-flip"
              onClick={() => onStateChange(nextSlot(state))}
            >
              {state.slot === "edited" ? "Show live page" : "Show your version"}
            </button>
            <span className="carousel-position" aria-live="polite">
              {slotPosition(state.slot)}
            </span>
          </div>
        </div>
      ) : (
        <div className="preview-stage side-by-side" data-device={state.device}>
          <div className="sbs-frame">
            <div className="frame-caption">{editedLabel}</div>
            <SandboxFrame
              html={editedHtml}
              css={css}
              frameWidth={width}
              testId="preview-frame-edited"
              label={editedLabel}
              {...scrollProps("edited")}
            />
          </div>
          <div className="sbs-frame">
            <div className="frame-caption">Live on your site</div>
            <SandboxFrame
              html={liveHtml}
              css={css}
              frameWidth={width}
              testId="preview-frame-live"
              label="Live on your site"
              {...scrollProps("live")}
            />
          </div>
        </div>
      )}
    </section>
  );
}
