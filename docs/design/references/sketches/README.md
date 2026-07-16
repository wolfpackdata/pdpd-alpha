# Sketches

Interactive HTML sketches of pdpd screens — rough drafts riffed with gen-AI during design
pre-planning. Self-contained files (fonts embedded): open one in a browser, no build step.
These are **inspiration-grade, not specs** — the design docs in [`../../`](../../) are what
gets built from.

| Sketch | Covers | Ry's rulings baked in |
|---|---|---|
| [`pdp-edit-publish-nl-chat.html`](pdp-edit-publish-nl-chat.html) | The main **PDP Edit & Publish** page and the **NL chat** drawer | Preview-dominant layout ([Wix teardown](../apps/wix-editor.md)); desktop/mobile toggle upper-left, reflows the preview; left rail collapsed by default, hover-expands **over** the preview (never squeezes it), with View Options in the lower settings group; **no A/B on the rail** (A/B pushed to v2 as a maybe, Ry 2026-07-16); right chat drawer resizable to ≤50% of preview area, collapsible (collapsed = no NL functions); store instructions → external sources (collapses to connected chips; PDF · XLSX · CSV · PSV · TXT · JSON · MD) → conversation → prompt; wolfstrategyllc.com brand tokens ([teardown](../apps/ai-coaching-intake.md)) |
| [`metrics-tracker.html`](metrics-tracker.html) | The **Metrics tracker** page — **ruled for build 1** (Ry, 2026-07-16) | Build 1 = a React sortable + filterable table; identity columns kept narrow so metrics read to the right — defaults SKU · Item title · Live-listing link (new tab) · Part # · Brand, choosable/editable via a Columns button-dropdown at top; metrics = **Revenue · Units · Unique visitors**, each with a **Δ%** computed within the selected window; windows **Past 30 days / 90 days / 1 year / 2 years**, one visible at a time; Δ% colored with up/down arrow — positive green, **negative = theme coral, never red**; every column sorts asc/desc; a Filter button opens a rule builder (e.g. one brand, only negative-Δ SKUs, only positive-Δ SKUs); **three fixed hot-filter buttons** (not user-editable in build 1): Top 50 SKUs by revenue desc · biggest positive Δ% first · biggest negative Δ% first; **no saved filter sets in build 1** |

Provenance: both iterated as Claude artifacts on 2026-07-16 — PDP Edit & Publish:
https://claude.ai/code/artifact/8c17f8cb-5b1d-4ab9-a9ff-e80c04a22586 · Metrics tracker:
https://claude.ai/code/artifact/67b5258a-8d98-4434-b497-ee80c5d08d01 — the committed files
are the artifacts' HTML verbatim.

Unruled riffs — sketch inventions awaiting a ruling, don't treat them as decided:

- *PDP Edit & Publish:* version chip, diff-card Apply/Revise/Discard, edited-text
  highlight, Catalog/Metrics rail items.
- *Metrics tracker* (accepted by default with the build-1 ruling, but not individually
  ruled): Part # on by default; Δ% computed within the window (not vs. the prior window);
  gainers/decliners hot filters rank by revenue Δ%; the quick-search box; the off-by-default
  extras in the column picker (Category · Price · Last published).
