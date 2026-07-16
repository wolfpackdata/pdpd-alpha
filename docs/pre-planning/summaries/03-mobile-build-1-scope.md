# 03 — Mobile: Build-1 Scope

| | |
|---|---|
| **Source** | Ry's rulings, 2026-07-16 — delivered on the [Add mobile functionality to build plan](https://app.notion.com/p/39fc70e5c7b481c483c3eb08ed0e7c1e) Notion task (task body iterations, an inline comment, and a four-question clarifying batch). **Not a Loom transcript** — same precedent as [`../../test-sites/00-overview.md`](../../test-sites/00-overview.md) ("Ry's notes"). |
| **Recorded** | 2026-07-16 (rulings, in writing) |
| **Summarized** | 2026-07-16 |
| **Status** | draft → under review → **settled** (2026-07-16) |

> ✅ **Settled at birth.** Every statement in this document is a direct Ry ruling — there was
> no stream-of-consciousness layer to interpret, so there is no draft/review gap to close.
> [`planning/`](../../planning/), [`spec/`](../../spec/), and [`design/`](../../design/) may
> build on it. The strategy decision is pinned in
> [ADR 0005](../../decisions/0005-mobile-support.md). Re-open by adding a dated round if a
> future transcript or ruling touches mobile.
>
> **Why this document exists:** mobile appears in **no transcript** — the subject entered the
> project through the Notion task above (drafted 2026-07-15, ruled 2026-07-16). The docs rule
> that every downstream doc traces upward to a sanctioned source means those rulings need a
> pre-planning home; this is it.

## Conviction key

All points below are **[DECIDED]** unless tagged otherwise — they are rulings, not musings.
The one softer tag used: **[PROPOSED]** — a detail Claude proposed that Ry has seen on the
task without objection, but has not explicitly ruled; the spec/design docs should treat these
as defaults, not fixtures.

---

## 1. The ruling in one paragraph

Build-1 mobile is **deliberately, extremely limited**: a **dedicated mobile view that feels
like an app but runs in the browser** — *"no option to see/use desktop version"* (Ry, inline
comment) — offering exactly three things: **a metrics viewer, a viewer of current and past
PDPs, and a viewer-and-revert tool for version control.** No editing of any kind happens from
a phone. **[DECIDED]**

## 2. Why — the rationale is the restriction

> "This is a hard restriction for version one and the reason is because the desktop version
> is so strong with external sources and utilizing natural language — we don't want to have
> some weak version and claim that it has any features." *(Ry, 2026-07-16, lightly cleaned
> from chat)*

A watered-down phone edition of the NL editor would dilute the desktop product's claim. So
mobile ships **no editing at all** rather than weak editing. **[DECIDED]**

## 3. What mobile IS in build 1

1. **Returning login only.** A clean mobile experience the user can log into **after** they
   have already logged in the first time elsewhere — **onboarding / first login cannot happen
   from a phone.** **[DECIDED]**
2. **Catalog reporting viewer** — the revenue + metrics from pdpd's reporting, over the
   tier's tracked-SKU population as ruled in **summary 01, Round 8** (also 2026-07-16):
   **free** = every SKU with ≥1 sale in the trailing **30 days**; **paid** = ≥1 sale in the
   trailing **2 years**; **every tier** additionally tracks **every SKU published through
   pdpd**, sold or not (the standing-test-SKU exception). The mobile view *displays* that
   reporting — it does not define its own population. **[DECIDED]**
3. **Team settings, admin-only.** An administrator can view their team's settings and
   **remotely update a setting for a teammate** (the on-the-road unblock). **[DECIDED]**
4. **PDP viewer** — a **file-browser-style interface** over every PDP published from pdpd:
   - tap the **live version** → opens the live published site **in a new tab**;
   - tap a **past version** → view it **in-app**;
   - **view-only** — no other interaction with past versions. **[DECIDED]**
5. **Background jobs + activity log viewer** — **a requirement, for debugging and
   security.** Pairs naturally with batch revert: watch the batch land, see the damage,
   revert it. **[DECIDED]**
6. **Revert** — the **only** mobile action that touches the live site: revert **one PDP or an
   entire batch run** to any past version or the pristine baseline. The motivating case:
   *on the road, sees that the last batch published an error, reverts it from the phone.*
   Consistent with the version-control rulings (summary 01 R7: Q18, Q22;
   [ADR 0002](../../decisions/0002-version-control-storage.md)) — revert re-pushes a stored
   version and **costs no credits**. **[DECIDED]**

## 4. What mobile IS NOT in build 1 — hard restrictions

- **No onboarding / first login.** **[DECIDED]**
- **No natural-language prompt anywhere in the phone app.** **[DECIDED]**
- **No creating batch runs.** Batch *revert* survives; batch *creation* does not. **[DECIDED]**
- **Nothing that publishes to the site except revert.** So also: no review/approve queue on
  mobile — nothing publishes from the phone, so there is nothing to approve there. **[DECIDED]**
- **No desktop access from a phone** — the mobile view is the only thing a phone gets.
  **[DECIDED]**
- **No tablet support in v1 at all** — pushed to a future release. v1 targets are desktop
  browsers (full app) and phones (this limited view); tablets are explicitly unsupported,
  not quietly half-supported. **[DECIDED]**

## 5. Delivery mechanism

**A dedicated mobile view that feels like an app but runs in the browser** — no native app,
no app store. **[DECIDED]** Depth: **installable PWA-lite** — web manifest with home-screen
icon and standalone full-screen window, **online-only** (no offline caching or push in v1).
**[DECIDED — from the clarifying batch]** Full-PWA affordances (offline, push notifications —
which would pair well with job monitoring) are a later-release candidate, not v1.

## 6. Mobile PDP *preview* (the other scope — inside the desktop app)

Distinct from everything above: rendering a **merchant's PDP at phone width inside the
desktop editor**, so a change can be checked at mobile width before publishing.

- **Mobile-layout QA is preview-only, human judgment, in v1.** The breakpoint-aware
  preview/before-after carousel **is** the mobile QA — the user eyeballs the mobile render
  before approving. **No automated visual check in v1** — consistent with the preservation
  judge staying text/link-based and never rendering pixels (summary 01 R7: Q17). **[DECIDED]**
- That ruling presupposes the preview **can** render at mobile width, so a mobile-width
  preview mode is in scope for the desktop editor. **[DECIDED — implied by the QA ruling]**
- Details — a Desktop/Mobile device-frame toggle on the preview pane, a ~375–430 px
  constrained viewport, mobile-viewport captures in A/B + metrics output. **[PROPOSED]**

## 7. Scope calls

| In v1 | Deliberately out (v1) | Later / maybe |
|---|---|---|
| Dedicated in-browser mobile view (PWA-lite, installable, online-only) | Mobile onboarding / first login | Tablet support (pushed to a future release) |
| Mobile reporting viewer (tracked-SKU population per summary 01 R8) | Any NL prompt on the phone | Automated mobile visual QA (tap targets, overflow) |
| Admin team-settings view + remote edit | Creating batch runs from the phone | Full PWA: offline, push notifications (pairs with job monitoring) |
| PDP file-browser: live → new tab, past versions in-app, view-only | Publishing anything from the phone except revert | Richer mobile version-control interaction beyond view + revert |
| Background jobs + activity log (debugging + security) | Review/approve queue on mobile | |
| Revert: one PDP or an entire batch run, to any version or baseline | Desktop UI on a phone | |
| Mobile-width PDP preview in the desktop editor (QA = human judgment) | Tablet anything | |

## 8. Open questions & contradictions

- [ ] _(none — every question raised on the task was ruled 2026-07-16)_

## 9. Notable verbatim

> "dedicated mobile view so it feels like an app but running in browser. no option to
> see/use desktop version" *(Ry, inline comment on the Notion task, 2026-07-16)*

> "…it's a metrics viewer, a viewer of current and past PDPs, and a viewer-and-revert tool
> for version control." *(Ry, 2026-07-16, lightly cleaned from chat — the one-line summary
> of the whole surface)*
