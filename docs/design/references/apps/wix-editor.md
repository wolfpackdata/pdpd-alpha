# Wix site editor (non-AI editor)

**What it is.** Wix's classic drag-and-drop site editor — the chrome around the page canvas,
not the editing model. Supplied by Ry 2026-07-16 as inspiration for the main pdpd desktop
web interface, from a screenshot of his own Wolfpack site in the editor
(`../screenshots/wix-editor-page-preview.png`).

## What to take

- **Preview real estate.** The page previewer gets almost the entire viewport; all chrome is
  thin (one top bar, one slim left rail). The page being worked on *is* the interface. pdpd's
  PDP preview should dominate the same way.
- **Desktop/mobile toggle, prominent, upper-left.** A two-icon toggle right next to the page
  selector. E-commerce is designed mobile-first, so pdpd users will flip this constantly —
  it earns the prime position, not a buried menu item.
- **Svelte left menu drawer, collapsed by default.** A narrow icon-only rail with clean
  icons, expanding on demand. pdpd's rail carries its function groups — **Bulk Actions**,
  **Version Manager**, **PDPD Media Library**, **Help** — without eating preview width.

## What to leave

- The drag-and-drop section/element editing model itself — pdpd edits PDPs through the NL
  chat and structured actions, not freeform canvas manipulation.
- The upsell chrome ("Upgrade", "Hire a Professional").

## What Wix doesn't have that pdpd adds

The **NL chat drawer**, right-docked (see summary 01 / the design spec when it lands):
horizontally resizable up to 50% of the preview area, collapsible. Collapsed = no NL
functions usable. Open = an experience essentially identical to a Claude project session:
store-level instructions (below admin-level store AI settings in the context hierarchy), an
"Add external sources" section (URL or upload: PDF, XLSX, CSV, PSV, TXT, JSON, MD) that
collapses to a connected-sources summary once populated, conversation above, prompt at the
bottom.

## Mobile

Not applicable as a pattern source — the screenshot is the desktop editor, and Wix's mobile
editing story isn't what pdpd's mobile surface (viewer-and-revert,
[ADR 0005](../../../decisions/0005-mobile-support.md)) is modeled on.
