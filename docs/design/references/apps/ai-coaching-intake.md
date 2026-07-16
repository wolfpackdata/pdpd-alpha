# ai-coaching-intake (wolfstrategyllc.com brand source)

**What it is.** Ry's AI-coaching intake form (`C:\wp\ai-coaching-intake`, hosted static
site). Its stylesheet (`css/intake.css`) is a faithful, commented capture of the
**wolfstrategyllc.com brand** — "palette and type are the live site's own values, not
lookalikes." Supplied by Ry 2026-07-16 as the color/type direction for pdpd's own chrome.

**What to take: the brand tokens.** Recorded here verbatim so the design system
([../../03-design-system.md](../../03-design-system.md)) can build from them.

## Palette

| Token | Hex | Role |
|---|---|---|
| navy | `#000B29` | the dominant color — the page/chrome itself |
| coral | `#F95954` | THE accent — rationed (see discipline note) |
| white | `#FFFFFF` | primary text on navy |
| light-grey | `#BFC2CA` | secondary copy, rules, input borders |
| grey | `#808594` | de-emphasised copy (5.3:1 on navy — passes AA) |
| surface | `#0A1435` | input/panel backgrounds — a lift off the navy, not a new color |
| surface-hi | `#101B3F` | hover state of surface |
| hairline | `#222E52` | borders at rest — visible, not loud |
| placeholder | `#5A6076` | placeholder text |
| foot | `#4A5170` | faintest text (footer) |

Radius: `4px`.

## Coral discipline — the rule that makes the accent work

The site rations coral, which is exactly why it reads as an accent. In the intake form it
is allowed on precisely three things: the **focus ring**, the **selected state** of a
control, and the **submit (primary) button**. Nothing else. pdpd should carry the same
discipline: coral for the primary action, active/selected states, and focus — never as
decoration.

**Contrast rule:** text on coral is **navy, not white** — navy on coral is 6:1; white on
coral is 3.2:1 and fails AA.

## Type

| Face | Weights used | Role |
|---|---|---|
| **Montserrat** (variable) | 400 / 500 / 600 | body and UI text |
| **Roboto** | 700 | headings, section titles (uppercase, 0.16em tracking), buttons |

- Fonts are **self-hosted** in that repo (`fonts/*.woff2`, latin + extended subsets;
  `css/fonts.css` carries the `@font-face` blocks). The same woff2 file serves Montserrat
  400/500/600 — it is the variable font.
- Base body size 16px (never smaller — stops iOS zoom-on-focus), line-height 1.6.
- Section-title treatment: Roboto 700, 13px, uppercase, `letter-spacing: 0.16em`, hairline
  bottom border.

## What to leave

- The single-column 660px `--measure` — right for a long form, irrelevant to a
  preview-dominant editor layout.
- Form-specific patterns (honeypot, 1–5 scale, choice rows) — good craft, not chrome.

## Mobile

A single-column form that stays single-column; no pattern pdpd's mobile view
([ADR 0005](../../../decisions/0005-mobile-support.md)) needs to steal beyond the ≥44px
touch-target floor, which it already carries.
