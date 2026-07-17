# Information Architecture

> **Status:** **written** — v1.0.0 design batch, 2026-07-16. Rail composition beyond the
> ruled surfaces is proposed and marked. **Built from:**
> [summary 05](../pre-planning/summaries/05-design-direction-rulings.md) (omnibox, rail
> behavior via the sketches, Version Manager) ·
> [summary 03](../pre-planning/summaries/03-mobile-build-1-scope.md) (mobile IA) ·
> [summary 01](../pre-planning/summaries/01-vision-and-core-concept.md) (bulk queue as a
> first-class object, metrics audiences) · the [sketches](references/sketches/README.md).

## Purpose

How the product is organized: what the merchant sees first, how they get to a page among
millions, and where each capability lives.

## 1. The mental model

**pdpd is your catalog, one page at a time — with the page, not a dashboard, at the
center.** The user is assumed to have their public site open in another tab; pdpd meets
them there (paste the URL). The desktop app is **preview-dominant** (Wix teardown ruling
baked into the sketches): the merchant's page fills the screen; pdpd's own chrome stays at
the edges.

## 2. Desktop layout

From the ruled sketch (`pdp-edit-publish-nl-chat.html`):

- **Topbar:** the **omnibox** (paste a public URL → no-click straight-to-load; type →
  identifier search), the store switcher (the account layer's only job), spend-today, the
  instance badge (test instance), notifications.
- **Left rail:** collapsed by default; hover-expands **over** the preview (never squeezes
  it). Entries — **Editor** · **Version Manager** · **Metrics** · **Bulk** · **Sources**
  (add-on) · **Settings** (View Options live in the lower settings group). **No A/B entry**
  (v2-maybe). **[PROPOSED — rail composition beyond the sketched items]**
- **Center: the preview** — the WIP PDP exactly-as-live, carousel default, desktop/mobile
  device toggle upper-left (reflows the preview).
- **Right: the chat drawer (Petey)** — resizable to ≤50% of the preview area, collapsible
  (collapsed = no NL functions). Internal order: store instructions → external-source chips
  → conversation → prompt.

## 3. Where each capability lives

| Capability | Lives | Why there |
|---|---|---|
| Fix / generate / beautify (NL editing) | The Editor — chat drawer against the preview | The core loop is one screen; no mode switch between "asking" and "seeing" |
| Find a PDP at any scale | The **omnibox**, globally | Million-page catalogs are navigated by paste/search, never by browsing a tree — pdpd has no catalog-browser surface in v1.0.0 **[PROPOSED]** |
| Review & approve (single) | **In the conversation**: judge findings as a chat card + the carousel/side-by-side — *no in-preview diff* | Ruled (summary 05 §3); review is where the dialogue already is |
| Review & approve (bulk) | The **Bulk** page — a primary surface, never a modal | The bulk queue is a first-class object with states (summary 01 §8); design in [04 §C](04-key-flows.md) |
| Version history / rollback | **Version Manager** page | Ruled end-to-end (summary 05 §4) |
| Measure | **Metrics** page — the ruled tracker table | Admin-by-default; per-user grants (R7 Q25) |
| External sources | Chips in the chat drawer (per-PDP) + the **Sources** page (watches, group rules, needs-review queue) **[PROPOSED — page]** | The binding is a conversation act; the schedules/rules are management |
| SEO generation | Offered in-conversation post-settle | It is a step of the loop, not a destination |
| Context memory | Admin layer → Settings (admin); user layer → from inside the chat drawer ("store instructions") | Ruled placement (summary 04; sketch) |
| Spend / usage / caps / credits | Settings → Usage, **plus** spend-today in the topbar and forecasts in-flow | The meter is on the table (principle 8) |
| Team & seats | Settings → Team (admin) | Store-scoped (B1) |
| Review-before-apply bucket (bulk skips) | Inside the run's report on the Bulk page | It belongs to the run that produced it |

## 4. Navigation truths

- **The editor is home.** Login lands on the Editor with the last PDP (or the empty state
  inviting a URL paste). Never a dashboard. **[PROPOSED]**
- **Nothing is more than one click from the preview** — rail pages are siblings, not
  descendants.
- **The omnibox is the only "find" mechanism** — search-in-page-lists exists per page
  (metrics filters, Version Manager list), but *finding a PDP* is always the omnibox.
- **Onboarding is a blocking wizard** (summary 05 §6) — the app shows nothing else until a
  store connection exists.

## 5. The mobile IA — a distinct limited surface

**Not the desktop panels collapsed** (summary 03; ADR 0005). Bottom-tab or list IA
**[PROPOSED — tabs]** over exactly five surfaces after returning login:

1. **Reporting** — the tracked-SKU metrics viewer.
2. **PDPs** — the file-browser: live version → new tab; past versions → in-app, view-only.
3. **Activity** — background jobs + activity log.
4. **Revert** — reached from a PDP's versions or a batch run in Activity; the only write
   that touches the site; always behind its confirmation.
5. **Team settings** — admin-only, with the remote-edit write.

No NL prompt, no batch creation, no publish/approve surfaces, no route to the desktop UI.

## 6. Two audiences, one IA

Metrics/ROI is **on for admins, off by default for regular users** (enable per-user) — the
rail simply lacks Metrics for a user without the grant; nothing is teased-and-locked
**[PROPOSED — hide rather than lock]**. The same rule governs Settings' admin groups (AI
settings, team, guardrails): absent, not disabled, for regular users.

## Open questions

- [ ] `[PROPOSED]` items: rail composition, Sources page, editor-as-home, no
  catalog-browser, mobile tabs, hide-vs-lock — defaults for UI testing, per the summary 05
  pattern of testing against the built UI.
