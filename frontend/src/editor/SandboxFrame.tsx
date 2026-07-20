import { useEffect, useRef } from "react";

interface Props {
  // The PDP body markup to render — the WIP PDP, a draft, or the live published page.
  html: string;
  // The merchant's OWN stylesheet — the only CSS inside this frame.
  css: string;
  // Constrained frame width in px (the mobile-width toggle) or null for the desktop frame.
  frameWidth: number | null;
  // Mirrored scroll position (side-by-side linked scrolling); undefined = uncontrolled.
  scrollTop?: number;
  onScroll?: (scrollTop: number) => void;
  testId?: string;
  label: string;
}

/**
 * THE preview isolation primitive (design principle 1, component inventory §2). The PDP renders
 * **exactly-as-live in the merchant's own CSS**, inside a Shadow DOM so:
 *
 *   * no pdpd token or class leaks IN (the shadow boundary blocks pdpd's chrome styles), and
 *   * the merchant's CSS never leaks OUT into pdpd's chrome.
 *
 * The frame is **never annotated** — no highlight, badge, strikethrough, or diff overlay is ever
 * injected here (a diff is a conversation artifact, not a preview overlay). The mobile-width
 * toggle only constrains the frame's width; the content inside stays the merchant's CSS.
 */
export function SandboxFrame({
  html,
  css,
  frameWidth,
  scrollTop,
  onScroll,
  testId,
  label,
}: Props) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const shadowRef = useRef<ShadowRoot | null>(null);

  // Attach the shadow root once.
  useEffect(() => {
    const host = hostRef.current;
    if (host && !shadowRef.current) {
      shadowRef.current = host.attachShadow({ mode: "open" });
    }
  }, []);

  // Paint the merchant CSS + the body into the shadow root whenever either changes. Setting
  // innerHTML (rather than React children) is deliberate: this content is NOT pdpd's DOM — it is
  // the merchant's page, isolated from React's tree exactly like the live store.
  useEffect(() => {
    const shadow = shadowRef.current;
    if (!shadow) return;
    // The merchant's stylesheet, then the merchant's markup as direct children — no pdpd wrapper
    // class inside the frame, so the content is purely the merchant's page (exactly-as-live).
    shadow.innerHTML = `<style>${css}</style>${html}`;
  }, [html, css]);

  // Linked scrolling (side-by-side): apply the mirrored position without echoing back a scroll.
  const applying = useRef(false);
  useEffect(() => {
    const host = hostRef.current;
    if (!host || scrollTop === undefined) return;
    if (host.scrollTop !== scrollTop) {
      applying.current = true;
      host.scrollTop = scrollTop;
      applying.current = false;
    }
  }, [scrollTop, html]);

  return (
    <div
      ref={hostRef}
      className="sandbox-frame"
      data-testid={testId}
      aria-label={label}
      style={frameWidth ? { width: `${frameWidth}px`, maxWidth: "100%" } : undefined}
      onScroll={(e) => {
        if (applying.current) return;
        onScroll?.(e.currentTarget.scrollTop);
      }}
    />
  );
}
