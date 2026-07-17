# Design System

> **Status:** **written** — v1.0.0 design batch, 2026-07-16. Brand tokens are ruled (the
> ai-coaching-intake teardown); the light-theme derivation and component conventions are
> proposals marked as such.
> **Built from:** [summary 05 §8–9](../pre-planning/summaries/05-design-direction-rulings.md) ·
> [the brand teardown](references/apps/ai-coaching-intake.md) ·
> [the sketches](references/sketches/README.md) · [ADR 0005](../decisions/0005-mobile-support.md).

## Purpose

pdpd's **own** visual language. Distinct from the merchant's ingested design system, which
the product consumes as *data* so previews render exactly-as-live — never conflate the two.
Concretely: **no pdpd token may leak into the preview pane's content area** — the preview
is the merchant's CSS, full stop.

## 1. Color — navy-dark, ruled

The wolfstrategyllc.com brand tokens, verbatim from the
[teardown](references/apps/ai-coaching-intake.md):

| Token | Hex | Role |
|---|---|---|
| `navy` | `#000B29` | the chrome itself — dominant |
| `coral` | `#F95954` | THE accent — rationed (below) |
| `white` | `#FFFFFF` | primary text on navy |
| `light-grey` | `#BFC2CA` | secondary copy, rules, input borders |
| `grey` | `#808594` | de-emphasized copy (5.3:1 on navy — AA) |
| `surface` | `#0A1435` | input/panel backgrounds — a lift, not a new color |
| `surface-hi` | `#101B3F` | surface hover |
| `hairline` | `#222E52` | borders at rest |
| `placeholder` | `#5A6076` | placeholder text |
| `foot` | `#4A5170` | faintest text |

Radius: `4px`. Implemented as CSS custom properties (ADR 0009).

**Coral discipline (ruled):** coral is allowed on the **primary action**, **selected/active
states**, and the **focus ring** — never as decoration. **Text on coral is navy, never
white** (6:1 vs. a failing 3.2:1).

**Semantic extensions [PROPOSED]:**

- **Positive Δ / success:** green — `#2FBF71` on navy (AA) **[PROPOSED hex]**.
- **Negative Δ / caution:** **theme coral, never red** (ruled — metrics sketch). Coral's
  accent role and its negative-Δ role coexist because context disambiguates (a Δ cell vs. a
  button); if testing shows confusion, negative-Δ gets a dedicated tint.
- **Destructive confirmations** (revert, discard, confirm-removed): coral primary with navy
  text — destruction is an *accented deliberate act*, not a red alarm.
- **Greyed-out media / stale states:** `grey` at reduced opacity with `hairline` borders.
- **Test-instance badge:** `coral` outline chip in the topbar ([spec 07 §3](../spec/07-test-instance.md)).

## 2. The light theme — derived now, shipped later

Ruled: navy-dark is the default; a light theme — **the navies + coral as accents on a
white background** — ships in a later build but is a priority, and the derivation belongs
here (summary 05 §8). **[PROPOSED derivation]:**

| Dark token | Light value | Note |
|---|---|---|
| `navy` (chrome bg) | `#FFFFFF` page, `navy` as **text** | The inversion: navy becomes ink |
| `surface` | `#F4F5F8` | panels a lift off white |
| `surface-hi` | `#EBEDF2` | hover |
| `hairline` | `#D8DBE3` | borders at rest |
| `light-grey` → secondary text | `#5A6076` | reuse of `placeholder` as light-mode secondary |
| `grey` → de-emphasized | `#808594` | passes on white (4.6:1) |
| `coral` | `#F95954` unchanged | same discipline; text on coral still navy |
| Focus/selected | coral, unchanged | |

Tokens ship as the second value set of the same custom properties from day one — the
later build flips a class, not a codebase.

## 3. Type

| Face | Weights | Role |
|---|---|---|
| **Montserrat** (variable, self-hosted woff2) | 400 / 500 / 600 | body & UI text |
| **Roboto** | 700 | headings, section titles (13px uppercase, 0.16em tracking, hairline underline), buttons |

Base 16px (never smaller — stops iOS zoom-on-focus), line-height 1.6.
**Scale [PROPOSED]:** 13 (section titles/meta) · 14 (dense table cells) · 16 (body) ·
20 / 24 / 32 (headings). **Numbers in metrics cells are tabular-lining** (`font-variant-
numeric: tabular-nums`) so Δ columns align.

## 4. Spacing, grid, density

**[PROPOSED]** 4px base unit; component paddings on 8/12/16; page gutters 24. This is a
**data-dense tool** — density presets: *comfortable* (editor surfaces) and *dense* (metrics
table, Version Manager, bulk grids; 32px row height). The preview owns the center at every
width; chrome never squeezes it (rail overlays; drawer capped at 50%).

## 5. Core components & states

The inventory is [05-component-inventory.md](05-component-inventory.md)'s job; the
system-level conventions:

- **Every interactive component defines:** rest / hover (`surface-hi`) / focus (coral
  ring, 2px, offset 2) / selected (coral) / disabled (grey at 50%, no pointer) / loading.
- **Buttons:** primary (coral bg, navy text, Roboto 700) — **one per view**; secondary
  (`surface` bg, `hairline` border, white text); tertiary/quiet (text only). Destructive =
  primary coral + explicit verb ("Revert this PDP", never "OK").
- **Inputs:** `surface` bg, `hairline` border, `light-grey` border on hover, coral focus
  ring; 16px text. Char-capped fields (context memory, 2,000) show a live counter.
- **Cards in chat** (diff card, judge findings, cost forecast): `surface` bg, 4px radius,
  section-title header — conversation artifacts, visually distinct from the preview.

## 6. Diff, preview & before/after — the signature interaction (ruled)

- The preview renders **exactly-as-live** — no annotation, ever (principle 1).
- **Carousel is the default** compare: two states only — WIP PDP ↔ live published (a loaded
  past version replaces the WIP side). Historical versions never enter the carousel.
- **Side-by-side** is a toggle: **fixed window size** so aspect ratios line up; **linked
  scrolling by default** with an "unlink scroll" toggle visible only in side-by-side, reset
  to linked whenever the loaded WIP/draft changes.
- **Text diffs are chat artifacts:** GitHub-style, on request, in the conversation pane.
  Added = green, removed = coral **[PROPOSED — colors]**.
- **The mobile-width preview** (desktop editor): device-frame toggle upper-left; constrained
  viewport **~375–430px [PROPOSED per summary 03 §6]**; the frame is chrome-drawn — the
  content inside stays the merchant's CSS.

## 7. Data visualization (metrics & results)

From the ruled metrics sketch: tables before charts — sortable/filterable, windowed
(30/90/1y/2y), one window visible at a time. **Δ% cells:** arrow + value; positive green,
**negative coral, never red**. Identity columns narrow so metrics read to the right. Charts,
where they appear **[PROPOSED]:** single-series line on `surface`, coral for the focused
series, grey for comparisons; no gradients, no 3D, no dual axes — reports are for showing
your boss, legible at a glance.

## 8. The mobile view's visual language

Same tokens, phone breakpoints only (**no tablet targets in v1.0.0** — ADR 0005): PWA-lite
(home-screen icon, standalone window); touch targets **≥44px**; single-column; the
metric-card/list grammar from the mobile components inventory; type floor stays 16px.
Breakpoints **[PROPOSED]:** ≤430px = the mobile view's own layouts; the desktop app makes
no responsive promise below ~1024px (tablets are told, not left to degrade — an explicit
"pdpd works on desktop and phones" screen **[PROPOSED]**).

## Open questions

- [ ] `[PROPOSED]` items: success green hex, light-theme values, type scale, density
  numbers, diff colors, chart conventions, breakpoints, tablet interstitial — defaults for
  UI testing.
- [ ] Petey's visual identity — **placeholder slot in build 1** (summary 06 F3): a reserved
  avatar circle in the chat header, monogram "P" on `surface` **[PROPOSED]**.
