# Component Inventory

> **Status:** **written** — v1.0.0 design batch, 2026-07-16. The list is derived from the
> [key flows](04-key-flows.md); build-source calls (off-the-shelf vs. bespoke) follow
> [ADR 0009](../decisions/0009-v1-application-stack.md) and are proposals.
> **Built from:** [04-key-flows.md](04-key-flows.md) ·
> [03-design-system.md](03-design-system.md) ·
> [summary 03 §7](../pre-planning/summaries/03-mobile-build-1-scope.md) · the
> [sketches](references/sketches/README.md).

## Purpose

Every component the flows need, listed once — a finite build target and the design system's
definition of done. States per component follow the system conventions
([03 §5](03-design-system.md)): rest/hover/focus/selected/disabled/loading, plus the
empty/error states named here.

## 1. Global chrome

| Component | Key states & notes | Source | Flows |
|---|---|---|---|
| **Topbar omnibox** | idle hint ("paste a product URL…") · URL-recognized (instant load) · search results list · not-in-this-store · unconnected-store refusal | bespoke | A7, B1 |
| Store switcher | store list w/ tier badges; single-store collapses to a label | bespoke | all |
| Spend-today chip | live amount; nears-cap emphasis; tap → Usage | bespoke | B, C |
| Notification bell + digest list | unread; digest rows (one per watch-run) | bespoke | G3 |
| Left rail | collapsed default; hover-expand **over** preview; role-gated entries (Metrics hidden without grant) | bespoke | all |
| Test-instance badge | coral outline chip; always visible on a test instance | bespoke | spec 07 |
| Toast / two-register error banner | safe-state line first on live-page contexts | bespoke | all |

## 2. The editor

| Component | Key states & notes | Source | Flows |
|---|---|---|---|
| **Preview pane** | exactly-as-live (merchant CSS isolation — no pdpd token leaks in); loading skeleton; greyed-out (free-tier post-copy) | bespoke (iframe/shadow isolation) | B |
| Device-frame toggle | desktop/mobile, upper-left; reflows preview; ~375–430px frame [PROPOSED] | bespoke | B3 |
| **Carousel compare** | 2 states only (WIP ↔ live published; loaded-version variant); position indicator | bespoke | B3 |
| Side-by-side compare | fixed aspect; **linked-scroll toggle** (visible only here; resets to linked on WIP change) | bespoke | B3 |
| **Chat drawer (Petey)** | resizable ≤50%; collapsible (= no NL functions); slots: store instructions → source chips → conversation → prompt; avatar placeholder slot (F3) | bespoke | B |
| Prompt input | streaming turn state; interrupted-turn recovery | bespoke | B2 |
| **Diff card (chat)** | GitHub-style text diff, on request only | off-the-shelf diff lib + themed | B3 |
| **Judge findings / Preservation Report card** | pass · soft-fail (accept = one click, logged) · hard-fail (grouped by cause; Fix automatically / Edit / Skip; **per-product typed override — never bulk**) | bespoke | B4, C |
| Publish button + field-list confirm | states exactly which mapped fields will be written; free-tier variant = copy-to-clipboard w/ paste instructions | bespoke | B5 |
| "I pasted and launched, now check" panel | greyed preview overlay; keep-working / check; check pass/fail results | bespoke | B5 |
| **Draft PDP tray** | ≤10; 11th triggers discard prompt (oldest = one-click default); lifetime hints (30d/3d) | bespoke | B2 |
| Undo affordance | per-turn; empty-stack state | bespoke | B2 |
| Asset uploader + placement prompt | video-file refusal w/ YouTube alternative; "where should this go?" conversational prompt | off-the-shelf dropzone + bespoke prompt | B, §5 spec 01 |
| **Greyed-media chip** | ↩ restore / ✕ confirm removed; invisible-to-everything styling; publish-confirms-removal behavior | bespoke | B, spec 01 §5 |
| Field-mapping panel | discovery-populated pickers; **no defaults — unmapped = untouched**; title mapping read-only flag | bespoke | A5, B5 |
| Context-reminder indicator | non-blank store-user context at session start [PROPOSED] | bespoke | F3 |
| SEO offer card | post-publish offer; mapped-field statement | bespoke | B5 |

## 3. Version Manager

| Component | Key states & notes | Source | Flows |
|---|---|---|---|
| Changed-products table | dense grammar; identity cols + live-link ↗; empty state ("nothing changed yet") | TanStack Table + theme | D |
| **Version dropdown** | always present (baseline row); provenance + bulk-run tags | bespoke | D |
| Version row actions | Preview ↗ · Revert (confirm) · 3-dot (metrics / edit-this-draft w/ unsaved-WIP warning [PROPOSED]) | bespoke | D |
| Revert confirmation | two-register copy; run-scope variant ("revert this entire run") | bespoke | D, E4 |

## 4. Bulk

| Component | Key states & notes | Source | Flows |
|---|---|---|---|
| Saved-bulk-actions list | autosave row always present; stale count/estimate re-check states | TanStack Table + theme | C |
| **Run queue table** | state chips (pending evidence → … → done); progress; spend | TanStack Table + theme | C |
| Evidence-gate panel | instructions; exemplar picker/URL paste; the approval | bespoke | C2 |
| **Bucket cards (ordered list)** | merchant-vocabulary names + counts; **drag-reorder only — never editable**; size-fallback announcement variant | bespoke (dnd lib) | C3 |
| Cost estimate / **three-doors dialog** | pre-buy CTA (25% off) · run-to-cap · save-and-get-approval | bespoke | C4 |
| Run detail (mirror grid) | bucket rail + per-page outcome chips; **between-bucket pause bar** ("take a look, then continue") | bespoke over TanStack | C5 |
| Confidence-sample review | ~25 stratified; side-by-side per page; *never labeled QA* | bespoke | C6 |
| Review-bucket list | per-page reason; opens in editor | TanStack + bespoke | C7 |
| Run report | totals by bucket; revert-run entry | bespoke | C7 |

## 5. Metrics (the ruled tracker)

| Component | Key states & notes | Source | Flows |
|---|---|---|---|
| **Metrics table** | sortable asc/desc every column; narrow identity cols; windows 30/90/1y/2y (one visible); **Δ% cell**: arrow, positive green / negative coral never red; tabular numerals | TanStack Table + theme | E1, D 3-dot |
| Columns button-dropdown | defaults SKU · title · live-link · part # · brand; off-by-default extras | bespoke | |
| Filter rule builder | brand / negative-Δ / positive-Δ rules | bespoke | |
| **Three fixed hot filters** | top-50 revenue · biggest +Δ% · biggest −Δ% — not user-editable in build 1; **no saved filter sets** | bespoke | |
| Per-SKU detail | baseline vs. now; windows per tier | bespoke | |

## 6. Settings & money

| Component | Key states & notes | Source | Flows |
|---|---|---|---|
| Usage dashboard | today / month-to-date vs. caps; by bulk runs / publishes / credits | bespoke | spec 01 §15 |
| Cap editor | daily/monthly; default-floor explanation; deliberate-removal act | bespoke | |
| Credit balance + ledger | never-expire statement; pre-buy entry | bespoke | |
| Pre-buy / checkout | Stripe Checkout/Elements | off-the-shelf | C4 |
| Team panel (admin) | seats per store; roles; metrics grants; mobile remote-edit parity | bespoke | E3 |
| AI settings (admin) | store context field w/ 2,000 counter; guardrail-relevant settings | bespoke | F1 |
| Store instructions (user, in drawer) | same field grammar, self-only | bespoke | F2 |
| Trial pull / tier change | once-ever trial state; downgrade-keeps-everything copy | bespoke | spec 01 §19 |

## 7. Sources (add-on)

| Component | Key states & notes | Source | Flows |
|---|---|---|---|
| Source connect panel | type picker w/ ruled guidance; attestation checkbox; usability verdict (rejection + legal workarounds); blocklist refusal | bespoke | G1 |
| **Source chips (drawer)** | connected types (PDF · XLSX · CSV · PSV · TXT · JSON · MD per the sketch); manufacturer marker | bespoke | G1 |
| Field-binding prompt | one-or-two-at-a-time additive UI — not an importer | bespoke | G1 |
| Watch scheduler | 3 presets + day/month-set; look-for-changes-now (single/bulk) | bespoke | G2 |
| Watch digest → review list | bulk-approve; supersession detail (previous-part-numbers line) | bespoke | G3 |
| Needs-review queue | judge-flagged pages; clears without stalling runs | TanStack + bespoke | G3 |
| Group-rule builder | brand/URL/title selectors; dynamic-rule explanation | bespoke | G |

## 8. Onboarding wizard

Wizard shell (blocking, step rail, resumable) · why-connect step (plagiarism gate,
read-only promise, "data is power!") · platform picker · OAuth hand-off/return · connection
proof card (F2 ladder variants) · catalog-learning progress · title-mapping step ·
invisible-code recommendation (per-platform help-doc links) — all bespoke; flows A1–A7.

## 9. Mobile components (summary 03 §7 + flows E)

| Component | Shares with desktop | Notes |
|---|---|---|
| Mobile tab bar / nav | — | five surfaces; role-gated Team tab |
| **Metric cards** | Δ% cell grammar (§5) | tap-through to SKU |
| File-browser PDP list | identity-column grammar | live ↗ new tab |
| In-app version viewer | preview rendering | view-only, past versions |
| Jobs / activity list | job state chips (§4) | the security/debug surface |
| **Revert confirmation (mobile)** | desktop revert copy | one-handed, ≥44px, the only friction in the emergency flow |
| Team settings editor | Team panel fields | admin-only |
| PWA install affordance + offline state | — | online-only honesty |

## 10. Accessibility requirements (all components)

AA contrast on every token pairing (the palette pre-clears the named ones; **text on coral
is navy**); full keyboard operability — the coral focus ring is the visible path; tables:
real `<th>`/scope, sort-state announced; drag-reorder (buckets) has a keyboard alternative
(move up/down) **[PROPOSED]**; carousel/compare operable and announced (position "1 of 2");
live regions for streaming turns, job progress, and two-register errors (safe-state line
read first); modals trap focus, `Esc` cancels — except typed-override confirms, which
require the typed act; touch targets ≥44px on every mobile component; `prefers-reduced-
motion` respected on carousel/drawer animations **[PROPOSED]**.

## 11. Off-the-shelf vs. bespoke — the split in one line

Off-the-shelf: table engine (TanStack), text-diff rendering, dropzone, drag-reorder
primitive, Stripe surfaces. **Bespoke: everything that carries a ruling** — preview
isolation, compare behaviors, judge/report cards, bucket ordering, three-doors, greyed
media, the omnibox. The rulings are exactly the parts no library ships.

## Open questions

- [ ] `[PROPOSED]` items: keyboard alternative for reorder, reduced-motion scope, frame
  width — ratify in UI testing.
- [ ] Unruled sketch riffs (version chip, diff-card Apply/Revise/Discard buttons,
  edited-text highlight, Catalog/Metrics rail items) — **awaiting a ruling; not in this
  inventory as commitments** (sketches README).
