# 05 — Design Direction Rulings (build 1)

| | |
|---|---|
| **Source** | Ry's rulings, 2026-07-16 — twelve inline comments on the [Supply design direction for pdpd](https://app.notion.com/p/39dc70e5c7b481d8a7dcde872ea7d1c3) Notion task, plus a same-day chat follow-up batch (seven answers + two ruling replies). **Not a Loom transcript** — same precedent as [`03-mobile-build-1-scope.md`](03-mobile-build-1-scope.md) and [`04-store-context-memory.md`](04-store-context-memory.md). |
| **Recorded** | 2026-07-16 (rulings, in writing) |
| **Summarized** | 2026-07-16 |
| **Status** | draft → under review → **settled** (2026-07-16) |

> ✅ **Settled at birth.** Every statement below is a direct Ry ruling or an explicit Ry
> delegation, delivered in writing the same day. [`planning/`](../../planning/),
> [`spec/`](../../spec/), and [`design/`](../../design/) may build on it. Re-open by adding
> a dated round if a future transcript or ruling touches these surfaces.
>
> **Why this document exists:** the design-direction task closed most of the open design
> rulings (Q23's detail, the diff policy, version history, finding-a-PDP, onboarding,
> theming, brand) via Notion inline comments and chat — none of it appears in a transcript.
> Those rulings need a pre-planning home; this is it.

## Conviction key

All points are **[DECIDED]** unless tagged otherwise. **[DELEGATED]** — Ry explicitly handed
the decision to Claude, with stated constraints. **[PROPOSED]** — a default Claude chose
under a delegation or that Ry has seen without objection; treat as a default, not a fixture.

---

## 1. Terminology — "work-in-progress PDP," not "draft"

The in-progress edited version in the editor is the **work-in-progress PDP** (**WIP PDP**)
from now on — *"to distinguish from the multiple draft functions"* (Ry, chat, 2026-07-16).
"Draft" is no longer the name for the thing being edited; reserve it for the version-manager
sense (a saved, unpublished version). All docs and UI copy follow this. **[DECIDED]**

## 2. The editing screen — before/after (Q23, now in full detail)

R7 already ruled *carousel default, side-by-side optional*; the 2026-07-16 comments supply
the behavior. **All [DECIDED]:**

- The primary screen shows the **currently loaded WIP PDP** by default. Nothing edited yet →
  the user sees exactly what their public site shows.
- Comparison defaults to a **carousel** on both desktop and mobile, cycling between **two
  states only: WIP PDP ↔ live published PDP**. Historical versions never enter the carousel;
  the past lives in the Version Manager.
- If the user loads an old version (a prior draft or previously published version) into the
  editor from the Version Manager, the carousel cycles **loaded-previous-version ↔ live
  published PDP**.
- **Toggle to side-by-side.** Side-by-side window size is **fixed** so the public-vs-WIP
  aspect ratios line up.
- **Scrolling is linked by default** (scroll one, scroll both) with an easy **"unlink
  scroll"** toggle — visible **only** in side-by-side view, and **reset to linked** whenever
  the loaded WIP/draft changes.

## 3. Diff policy — the preview is exactly-as-live

- The preview pane renders the PDP **exactly as it will look on the merchant's site** —
  **never** highlighting, strikethrough, or any diff annotation. **[DECIDED]**
- A diff is **on-request**: the user asks in the NL prompt and gets a **GitHub-style
  text diff in the conversation pane**. **[DECIDED]**
- **No in-preview visual diff in build 1.** Ry leaned this way and asked for Claude's
  complexity assessment; the assessment agreed (the cost is mapping changed fields to
  rendered regions across arbitrary platform themes — and any overlay contradicts the
  exactly-as-live ruling by definition), so the lean stands. A v2+ "highlight what changed"
  mode remains *possible* because pdpd generates the edits and knows what changed —
  demand-test it before building. **[DECIDED for build 1]**

## 4. Version history / Version Manager

The desktop rollback surface, ruled end-to-end (Ry, inline comment, 2026-07-16).
**All [DECIDED]:**

- The list holds **only products pdpd has changed since account inception**. Each line is a
  listing, showing the **published** version with a link to see it live in a new tab.
- A line expands into a **dropdown of that listing's versions**. The **baseline** (pre-pdpd)
  version always exists, so there is **always a dropdown**.
- Per version: **Preview** (opens that version in a new tab) and **Revert** (asks *are you
  sure*; on yes, publishes the old version to the site — the safety judges run invisibly in
  the background, but an **error surfaces if a judge fails**).
- Per version, a **3-dot menu** with at least: **go to metrics for this SKU**, and **edit
  this draft** — which loads that past version into the main editing screen to edit and
  compare against the live published version (see §2, carousel behavior).

**Edge cases — delegated.** Ry: *"choose the simplest route here, we will need to test this
with the built UI, impossible to choose now."* **[DELEGATED]** Claude's simplest picks,
subject to UI testing:

- **Revert appends a new version entry** at the top of the history (git-revert style —
  history is append-only and never rewinds). **[PROPOSED]**
- **Loading a past version into the editor replaces the current WIP PDP** after a
  confirmation warning if an unsaved WIP exists. **[PROPOSED]**

## 5. Finding a PDP among millions

- During onboarding pdpd **reads the whole catalog** and stores core identifiers in its own
  backend: **variant id, parent id, SKU, UPC, title, URL** — *"and maybe a few more core
  identifiers."* **[DECIDED]**
- Reaching a page: **paste the public URL → no-click, straight-to-load — the desired
  action.** The user is assumed to have their public site open in another tab; an exact URL
  is *"most foolproof with least liability for us."* Alternatively, **search any stored
  identifier**. **[DECIDED]**
- Surface: a **topbar omnibox** — paste a URL to load instantly, type to search identifiers
  (confirmed by Ry in chat, replacing the sketch's invented PDP selector). **[DECIDED]**
- During onboarding the user **maps which of their fields is Title** — it could be a
  metafield. **[DECIDED]**

## 6. Connect-store / first-ingest onboarding

- A **blocking wizard** — *"the app will do nothing without an authorized store
  connection."* **[DECIDED]**
- A walkthrough cut down to **very basic steps**; the user is assumed proficient with
  browser-based apps. Navy-dark look (§8). **[DECIDED]**
- **Leave nothing to assumption.** Preemptively answer *"why do I need to connect my
  store"*: mention the **plagiarism gate**; state that pdpd takes **read-only permission
  until the user is ready for their first publish**; explain why reporting access is needed
  (SKU-level trends + ROI on changes published through pdpd — *"data is power!"*).
  **[DECIDED]**
- Shopify may require installing an **app** — likely preferable anyway (and per
  [ADR 0001](../../decisions/0001-v1-platform-support.md), Shopify's app rails are part of
  why it's a v1 platform). Other platforms' mechanics TBD in the adapters spec. **[DECIDED]**
- **Connection proof:** query **90-day revenue by SKU** and present the **#1 best seller** —
  *"here's a best seller PDP to show you we're connected"* — then fire the
  **catalog-dimension agent flow** to learn the site and load SKUs → metrics. **[DECIDED]**
- How the proof degrades on platforms with thinner native reporting (WooCommerce,
  BigCommerce) is **not yet ruled** — see Open questions.

## 7. The bulk queue — delegated

Ry handed the build-1 bulk-queue design to Claude: use **Shopify Plus's native bulk-actions
interface** as layout **and** functionality inspiration — worked from **public docs** (*"it
should look like a mirror"*) — drawing look-and-feel from the locked metrics page.
**[DELEGATED — proposal pending]**

## 8. Theming

- **Navy-dark is the default** chrome. **[DECIDED]**
- A **light theme** ships too — the navies + coral as accents on a white background — **in a
  later build, but it is a priority**. Token derivation belongs in
  [`design/03-design-system.md`](../../design/03-design-system.md). **[DECIDED]**

## 9. Brand

- **Name: pdpd** (pdpd.ai). **[DECIDED]**
- **Visual direction:** the committed [sketches](../../design/references/sketches/) built on
  the [ai-coaching-intake](../../design/references/apps/ai-coaching-intake.md) brand tokens.
  **[DECIDED]**
- **Anti-references** — pdpd must **not** feel like: **ChannelAdvisor/Rithum, Salesforce,
  SAP, Windows, or macOS**. It must **not feel complicated**, must **not feel like "a new AI
  chat to figure out,"** and must **not look like Shopify's admin**. **[DECIDED]**
- **Tone of voice — ruled** (Ry, one-question-at-a-time chat Q&A, 2026-07-16). All five
  **[DECIDED]:**
  - **Voice: sharp coworker.** Direct, confident, plainspoken, with real energy — talks
    like a person, never like a system. (*"here's a best seller PDP to show you we're
    connected"*, *"data is power!"* are the register.)
  - **Persona: named — "Petey" (Petey the PDP maker).** The chat assistant is Petey, an
    identity distinct from the product.
  - **Bad news is safety-first, two registers.** When a live page or revenue is involved,
    lead with what's safe (*"Your live site is untouched"*), then what broke and the next
    step. Everywhere else: plain and fix-forward, no apology padding.
  - **Personality at the edges.** Wit and energy in wins, onboarding, and idle moments;
    dead straight during edits, reviews, publishes, and every error. Personality never
    costs clarity or trust. No emoji in workflow copy.
  - **Vocabulary: merchant-native.** E-commerce operator words flow freely (SKU, PDP,
    variant, metafield, conversion, revenue); **zero developer/git/AI jargon in UI copy** —
    "publish" not "deploy", "version" not "commit", "safety check" not "judge", and nobody
    sees the word "agent". A user who asks for a "diff" in chat gets one — they opted into
    the word.

## 10. Scope confirmations

| Ruling | Status |
|---|---|
| **A/B testing is v2, and only maybe** | Confirmed by Ry 2026-07-16 — prune from build-1 flows; scope/roadmap carry it as parked. **[DECIDED]** |
| **Small kill/keep calls** — version chip · edit-text highlight · context-memory reminder placement · mobile preview frame width | **Deferred: post-build-1 questions.** **[DECIDED]** |
| **Q25 — who sees metrics/ROI** | Already resolved in **R7 (2026-07-15)**: admin surface by default, off for regular users, admin can enable per-user — see [summary 01 §4.11 / Q25](01-vision-and-core-concept.md). Not re-ruled here. |

## 11. Open questions & follow-ups

- [x] **Brand tone** — ruled via the chat Q&A, 2026-07-16 → §9.
- [ ] **Connection-proof degradation** on WooCommerce/BigCommerce (thinner native reporting
  than Shopify) — proposed: fall back gracefully (e.g. best seller by units or catalog
  signal); unruled.
- [ ] **Bulk-queue proposal** (Claude, per the §7 delegation).
- [ ] **Version Manager desktop sketch** built from §4.

## 12. Notable verbatim

> "The point of the preview pane is it's exactly how it will look on their site, so there
> shouldn't be highlighting or strike through text." *(Ry, inline comment, 2026-07-16)*

> "we should use different terminology from 'draft' when meaning the
> in-progress-edited-version. let's call that the 'work-in-progress-PDP' from now on to
> distinguish from the multiple draft functions" *(Ry, chat, 2026-07-16)*

> "if they paste a URL, that's a no-click-straight-to-load, and the desired action."
> *(Ry, inline comment, 2026-07-16)*

> "exclaim that we are only getting read permission for their store until they're ready for
> their first publish … and say data is power!" *(Ry, inline comment, 2026-07-16)*

> "it should not feel like channeladvisor/rithum or salesforce or SAP or windows or MacOS.
> it should not feel complicated. it should not feel like a new AI chat to figure out. It
> should not look like Shopify's admin." *(Ry, inline comment, 2026-07-16)*
