# 02 — External Source Context

| | |
|---|---|
| **Source transcripts** | [`../transcripts/02-external-source-context.md`](../transcripts/02-external-source-context.md) |
| **Recorded** | 2026-07-14 |
| **Summarized** | 2026-07-14 |
| **Status** | draft → under review → **settled** (2026-07-14) |
| **Editing rounds** | **Round 1 — 2026-07-14** (8 questions ruled or scoped) · **settling pass — 2026-07-14** (the two residuals ruled; see the R1 block below) |

> ✅ **Settled (2026-07-14).** Every §13 question is ruled, scoped-and-researched, or resolved.
> [`planning/`](../../planning/), [`spec/`](../../spec/), and [`design/`](../../design/) docs
> **may now be written from this document.** The two research tracks (Q3, Q6) have companion
> options docs that each graduate into an ADR; where this summary says "researched/ratified," the
> ADR is the place the mechanism gets pinned. Re-open by adding a dated round below if new
> transcript material lands.
>
> **Round 1 rulings are folded in below** and marked **[RULED — R1]** (or **[SCOPED — R1]**
> for the two research tracks). All eight §13 questions were addressed in a one-at-a-time
> editing pass with Ry, and the two residuals were closed in a settling pass:
>
> - **Q1 → upload-catalog is IN v1**, and the feature grew: **spreadsheets (CSV/XLSX) are a
>   *preferred* source type**, PDFs acceptable-but-judged ([§4.1](#41-connect-external-sources-to-a-pdp), [§4.2](#42-source-types--the-preference-order)).
> - **Q2 → the add-on is per *store*, flat $10/store/mo**, free on tier 3 — *"per seat" was a
>   slip.* The per-seat-vs-per-store clash is resolved, not open ([§10](#10-business-model)).
> - **Q4 → three scheduled presets** (monthly / every-3-mo / every-6-mo, each with placement
>   controls) plus **on-demand "look for changes now"**, single and bulk ([§4.5](#45-scheduled-source-watch--the-really-tasty-half)).
> - **Q5 → in-app notification always, email optional** via settings; **one digest per
>   watch-run** (grouped by source/run, not one-per-page) — *ruled in the settling pass*
>   ([§4.5](#45-scheduled-source-watch--the-really-tasty-half)).
> - **Q7 → the relevance judge FLAGS** what it can't decide (a needs-review queue), never
>   silently skips ([§7](#7-ai-behavior--guardrails)).
> - **Q8 → detection is *included in the add-on subscription*, not "free"** — not metered
>   per-check; the approved publish meters normally ([§10](#10-business-model)).
> - **Q3 → [SCOPED + ratified]** bulk apply-a-source is a **dynamic rule**, reads **any
>   API-visible field incl. metafields/tags** (metafield auto-populate confirmed feasible), and is
>   **heuristics-first**; the **judge-at-group-scale design was ratified** in the settling pass
>   (heuristics cascade + verdict cache → ADR). This turned into a first-class **"connect a field
>   to an external source"** capability
>   ([§4.3](#43-connect-a-field-to-an-external-source), [§4.7](#47-apply-a-source-to-a-group--the-dynamic-rule)).
> - **Q6 → [SCOPED]** buy PDF reading, **user-provided sources only + Terms attestation**,
>   a **source blocklist** (social/search/marketplaces), **always rate-limit**, and a
>   **close-to-the-legal-line crawl posture** hedged by the mandatory verified-store sign-in
>   ([§6](#6-data-platforms--integrations)).
>
> Two research tracks — **Q3 (bulk source rule / field access)** and **Q6 (ingestion
> feasibility & legality)** — have companion options docs in
> [`../../research/`](../../research/), each to graduate into an ADR.

## Conviction key

- **[DECIDED]** — Ry stated it as a settled call (in the transcript).
- **[RULED — R1]** — settled in the Round 1 editing pass (2026-07-14).
- **[SCOPED — R1]** — direction set in R1, details handed to a research doc.
- **[LEANING]** — a clear preference, but still open to argument.
- **[EXPLORING]** — thinking out loud; no commitment.
- **[UNCLEAR]** — said, but ambiguous or contradicted elsewhere. Needs a ruling.

Citations are timestamps into the transcript, e.g. `[04:31]`.

---

## 1. The idea in one paragraph

**External source context** lets a user, while working a single PDP, connect **authoritative
external catalog data for that product** — a manufacturer's website, a **spreadsheet**, and/or a
**catalog PDF** (manufacturer-hosted, self-hosted, or uploaded). pdpd's AI then asks **what data
from those sources the user wants related to the PDP** — part numbers, inclusions/exclusions and
fit ("this fits / this doesn't fit"), and metadata present in the source but missing from the
PDP (specs, dimensions, bullet/table data). With the sources connected, the user can simply
prompt *"flesh out my description with all of the manufacturer's details."* `[00:00]` `[02:01]`
`[02:34]` `[04:31]` That is the **live, real-time** half of the feature. The **other half —
where Ry says it "gets really tasty"** — is turning that link into a **scheduled watch**: pdpd's
agent re-checks the source on a cadence (monthly, quarterly, or semi-annually), and when it
detects a change it **drafts the updated page and notifies the account**, leaving the human to
approve the diff and publish (singly or in bulk). `[04:31]` `[05:04]` `[06:00]` The headline use
case is **part-number supersession** in technical e-commerce — automotive, electronics,
music/audio — where a manufacturer discontinues a part and pdpd swaps in the new number while
preserving the old one under a *"previous part numbers"* line. `[06:31]` `[07:00]`

The feature also scales sideways: after linking a source to one PDP, the user can **apply it as a
rule across a whole group** (all products of a brand), with pdpd reading **any field the store's
API exposes** — including metafields and tags — to power the comparison. It is a **paid-only,
subscription add-on** — **$10 per store per month, bundled into tier 3.** `[00:00]` `[08:01]`
`[10:30]`

## 2. Problem & who has it

- **Product data drifts, and merchants find out late.** Manufacturers supersede and discontinue
  parts constantly — *"superseding and discontinuation is a huge part… of the game"* — and a
  merchant's PDPs silently fall out of date until someone notices. **[DECIDED]** `[07:00]`
- **The busywork is copying the manufacturer's own data onto your page.** Specs, dimensions,
  fit/compatibility, part numbers already exist authoritatively on the manufacturer's site,
  spreadsheet, or catalog PDF; today a human re-keys them onto each PDP by hand. **[DECIDED]**
  `[03:01]` `[03:30]`
- **A new store standing up whole brands has this at maximum volume.** A store launching new
  brands has to fill out every PDP to its own spec, and the source of truth is the brand's own
  site — doing it *"flat file"* or *"Gen AI one by one"* is the status quo pain. **[DECIDED]**
  `[07:30]`

Who feels it: technical / catalog-heavy e-commerce operators — **automotive, electronics,
music-audio, and the outdoors/adventure market** (the last one for tested-product caveats, not
part numbers). `[03:30]` `[04:00]`

## 3. Users & personas

Same operators as the core product ([§3 there](01-vision-and-core-concept.md#3-users--personas)),
narrowed to those whose catalogs are **tied to an external manufacturer source**:

| Who | Why this feature is for them |
|---|---|
| **Technical-catalog merchants** (automotive, electronics, music/audio) | Live and die by **part numbers, fit, and supersession**; the manufacturer site is the authority. `[03:30]` `[07:00]` |
| **New stores launching brands** | Need to **populate many PDPs from a brand's site fast**, then keep them current, via the group rule. `[07:30]` `[08:01]` |
| **Outdoors / adventure retailers** | Manufacturers add **tested-product caveats and special details** they want reflected in the description. `[04:00]` |
| **Stable-catalog merchants** (the spreadsheet/upload segment) | Rarely change their catalog and treat **a spreadsheet or uploaded file as their source of truth**. **[RULED — R1]** *served, not excluded* — upload is IN v1 (Q1). `[01:34]` `[02:01]` |

## 4. Capabilities & features

### 4.1 Connect external sources to a PDP — **[DECIDED]**
While working a given PDP, the user connects **one or two** authoritative sources for that
product. `[00:00]` `[00:31]` Named source types:
- A **manufacturer's website** (a specific product URL, or a homepage pdpd navigates). `[00:31]`
- A **catalog PDF** — manufacturer-hosted, **self-hosted on the user's own back end**, or
  **uploaded**. `[01:04]`
- A **spreadsheet** (CSV/XLSX). **[RULED — R1]** — added in R1 as a *preferred* structured
  source (Q6 direction).

The user also **tells pdpd which of the connected sources is the manufacturer** (the
authoritative one). `[04:31]`

### 4.2 Source types & the preference order — **[RULED — R1]**
Upload is **in v1** — Ry's rationale is partly product (the large stable-catalog segment he
*"doesn't want to exclude"*, `[02:01]`) and partly practical: *"we'll thank ourselves during
testing when we can provide a static source easily."*
- **Preferred: spreadsheets and URLs** — structured, reliable.
- **Accepted: PDFs** — *"fine, but sometimes inaccurate for highly complex catalogs."*
- **pdpd judges source usability** rather than struggling with a bad source — a source that
  can't be parsed reliably is rejected up front, not fought (see [§7](#7-ai-behavior--guardrails)).
- The already-allowed **self-hosted PDF URL** `[01:04]` and a plain **upload** converge on the
  same ingest layer; upload is simply another source type feeding it.
- Ingest reliability, tooling, and the legal posture are detailed in the
  [Q6 research doc](../../research/external-source-ingestion-feasibility-and-legality.md) (see
  also [§6](#6-data-platforms--integrations)).

### 4.3 Connect a field to an external source — **[SCOPED — R1]**
Once sources are connected, **pdpd's AI asks what data from those sources the user wants related
to the PDP.** `[02:01]` `[02:34]` R1 turned this into a first-class **field-to-source binding**
capability. Suggested relationships `[02:34]` `[03:01]`:
- **Part number / MPN**
- **Inclusions / exclusions and fit** — *"this fits / this doesn't fit"*, common in technical
  e-commerce.
- **Metadata present in the source but missing from the PDP** — specifications, dimensions, and
  data that *"would be contained in bullets or a table."*

R1 direction (Q3):
- **Read any field the store's API exposes** — the best stores keep comparison-gold data in
  **metafields and tags**: MPN, fitment, compatible devices, required components, size/color
  options, add-ons. pdpd should be able to read all of it.
- **Auto-populate detected standard fields** (description, tags, …) as much as possible.
- **Metafields — [REFINED — 2026-07-15]: by default pdpd reads *no* metafields; the user
  designates the relevant ones.** R1 recorded *"auto-populate is the default"*; Ry's R7 answer
  sharpens (and largely reverses) that: **"only read metafields the user has provided as crucial to
  description, SEO description, or media. By default we read no metafields."** So the mechanism is:
  pdpd may **auto-*discover*** the store's metafields to *offer* them in the field-mapping picker
  (Shopify `Product.metafields` + `metafieldDefinitions`; Woo `meta_data`; BigCommerce custom fields
  + readable metafields), **but it reads and uses only the metafields the user explicitly maps as
  relevant — default none.** This is the same **no-defaults, explicit-mapping** principle Ry ruled
  for write targets in the core product ([Q15, R7](01-vision-and-core-concept.md#46-publishing--the-hard-constraints)):
  discovery powers the picker; the *user's* selection is what pdpd acts on. The
  [Q3 research doc](../../research/external-source-group-rules-and-field-access.md#2-the-crux--auto-populate-detected-metafields-vs-manual-namespacekey)
  carries the per-platform enumeration detail; the WooCommerce protected-meta and BigCommerce
  cross-app gaps matter only for metafields the user *does* designate.
- Design intent holds that the user **adds one or two fields at a time**, not a wholesale
  re-import — Ry's own framing (*"one or two fields at a time"*). **[DECIDED]** `[03:30]`
- Metafield **write-targets** stay consistent with the core product's field-scoped publishing —
  pdpd writes only to fields the user points at, never a whole page
  ([§4.6 there](01-vision-and-core-concept.md#46-publishing--the-hard-constraints)).

### 4.4 Live "flesh out from the manufacturer" prompt — **[DECIDED]**
With sources mapped, the user can prompt in plain language — *"flesh out my description with all
of the manufacturer's details"* — and pdpd pulls from the designated manufacturer source. This
is the **live, real-time** function of the feature. `[04:31]`

### 4.5 Scheduled source watch — the "really tasty" half — **[DECIDED]** / cadence **[RULED — R1]**
The user can turn a source link into a **scheduled update.** `[04:31]` `[05:04]`

**Cadence — three presets, no free-form (Q4):**
| Preset | Placement controls |
|---|---|
| **Monthly** | choose **day of month** |
| **Every 3 months** | choose the **month-set** (anchor/phase) **and** day of month |
| **Every 6 months** | choose the **month-set** **and** day of month |

Plus **two manual triggers**, independent of any schedule:
- **"Look for changes now"** — on a single PDP.
- **Bulk "look for changes now"** — across a group (overlaps mechanically with the group rule,
  [§4.7](#47-apply-a-source-to-a-group--the-dynamic-rule)).

**On a detected change:** the agent **creates a draft** of the updated page and **notifies the
account** — it **never auto-publishes.** `[05:36]` `[06:00]` The human **reviews and approves the
diff**, then **publishes — singly, or in bulk after bulk-approving.** `[06:00]` This reuses the
core product's draft/approve/version machinery
([§4.7](01-vision-and-core-concept.md#47-version-control),
[§4.10](01-vision-and-core-concept.md#410-bulk-actions--gated-on-published-evidence) there).

**Notifications (Q5). [RULED — R1]** **in-app always; email optional** via a user setting
(store-email auth already exists in summary 01), and **one digest per watch-run**, grouped by
source/run — **never one notification per page** — matching the burst story at `[06:31]`. The
digest is the notification; it opens the per-page review/approve list (single or bulk-approve).

### 4.6 Part-number supersession — the flagship mechanic — **[DECIDED]**
The most relatable use case, and the one Ry specced concretely: `[06:31]` `[07:00]`
- A manufacturer **supersedes/updates dozens of part numbers in a single quarter**; the
  scheduled watch detects them, so **many pages surface at once.** `[06:00]` `[06:31]`
- The merchant sees **two notifications** — one from the manufacturer that things changed, then
  one **from pdpd** that the changes are *"detected and ready to push."* `[06:31]`
- **Usually only the part number changes; everything else stays.** `[06:31]` pdpd's edit is
  therefore surgical: **add a *"previous part numbers"* line in the description body listing the
  old number, and replace the part number wherever it appears with the newly detected one.**
  `[06:31]` `[07:00]`
- This is **add-not-destroy** by construction — it preserves the old value rather than erasing
  it, consistent with the core product's media/content-preservation stance
  ([§4.4a there](01-vision-and-core-concept.md#44a-media-safety--the-fourth-hard-constraint)).

### 4.7 Apply a source to a group — the dynamic rule — **[SCOPED — R1]**
After linking a source to **one** PDP, the user can **apply it across a whole group it belongs
to.** Worked example: sell Yamaha, link one PDP to `Yamaha.com`, then *"I now want the part
number on all Yamaha traced."* `[08:01]` `[08:30]`

R1 direction (Q3):
- **It's a dynamic RULE, not a one-time stamp** — new products matching the selector
  **auto-inherit** the source link going forward.
- **Selectors:** by **brand**, by **URL contents**, or by **title contents.** `[08:30]`
- **Judge-gated relevance:** a judge confirms the source actually applies to each page `[09:00]`,
  **heuristics-first** — *"mostly looking for 'brand' or a 'model'"* passes the test well enough,
  minimizing NL/LLM calls. Mirrors summary 01's heuristics-first judge.
- **Gated on published evidence:** bulk source-linking must pass the core product's
  published-evidence gate ([§4.10 there](01-vision-and-core-concept.md#410-bulk-actions--gated-on-published-evidence))
  before it fans out.
- **Judge behavior at group scale — [RULED — R1, ratified].** A **heuristics-first cascade**
  (normalized identifier/brand match resolves the majority for free; NL only for the ambiguous
  middle) with a **verdict cache** keyed on content hashes so re-evaluation never re-judges
  unchanged pairs. Ratified in the settling pass; the mechanism gets pinned in the Q3 ADR.
- Rule storage, per-platform field/metafield access, and the heuristics gate are detailed in the
  [Q3 research doc](../../research/external-source-group-rules-and-field-access.md).

## 5. User flows

**Flow A — connect & flesh out (live).**
1. User is working a PDP. → 2. Connects one or two sources (manufacturer site, spreadsheet, or
catalog PDF). `[00:31]` `[01:04]` → 3. Tells pdpd which source is the manufacturer. `[04:31]`
→ 4. pdpd's AI asks which fields to bind (part number, fit, missing spec/dimension metadata;
including store metafields/tags). `[02:34]` `[03:01]` → 5. User prompts *"flesh out my
description with the manufacturer's details."* → 6. pdpd drafts; user reviews/publishes through
the normal loop. `[04:31]`

**Flow B — schedule a watch (supersession).**
1. From a linked source, user picks a preset (monthly / every-3-mo / every-6-mo, with day and
month-set). `[05:04]` → 2. Agent runs on schedule (or user clicks "look for changes now").
`[05:36]` → 3. On a detected change, pdpd **drafts** the update and **notifies** the account
(in-app; email if enabled). `[05:36]` `[06:00]` → 4. If a supersession, pdpd adds a *"previous
part numbers"* line and swaps the number. `[06:31]` → 5. User approves the diff and publishes —
one page, or **bulk-approve** across the batch the manufacturer changed. `[06:00]`

**Flow C — new-store brand rollout (the group rule).**
1. Store adds a brand's site (or spreadsheet) as a source on one PDP and binds the fields.
`[07:30]` → 2. **Applies the source as a rule to the rest of the brand's listings** (by brand /
URL / title), judge-verified, gated on published evidence. `[08:01]` `[08:30]` `[09:00]` → 3.
The rule keeps catching **future** matching products automatically. **[RULED — R1: dynamic
rule]** *(judge-at-scale mechanism → Q3 research doc.)*

## 6. Data, platforms & integrations

- **Inbound sources:** manufacturer websites (read/navigated), **spreadsheets (CSV/XLSX,
  preferred)**, and **catalog PDFs** (manufacturer-, self-hosted, or uploaded). `[00:31]`
  `[01:04]` **[RULED — R1]** upload/spreadsheet in.
- **Web input — [REFINED — 2026-07-15]: exact product URL only; pdpd does not crawl.** R1 kept two
  web-input shapes (exact URL → direct fetch; homepage → sitemap/search discovery, *"technically a
  crawl"*). Ry's R7 answer collapses it: **"we're not going to crawl."** So the only web input pdpd
  reads is a **single, user-attested exact product URL, fetched directly** — no sitemap parse, no
  search-within-domain, no discovery of any kind. **A homepage or broad input is not ingested;** pdpd
  asks the user for the exact product URL, or for a **spreadsheet/PDF upload** instead. This removes
  the entire robots/discovery question below and simplifies the legal posture to "fetch the one page
  the merchant named."
- **Ingestion tooling — buy, don't build (Q6).** *"We are not building a PDF-reading agent."*
  Use open-source / low-cost integrations for PDF and spreadsheet reading; the higher
  subscription tier absorbs the cost. The
  [Q6 research doc](../../research/external-source-ingestion-feasibility-and-legality.md)
  recommends a tiered, judge-gated stack (pdfplumber/PyMuPDF → Docling → Mistral OCR).
- **Legal posture (Q6):**
  - **Only user-provided sources** are read; **Terms language requires the user to attest** they
    may legally source that site/material.
  - **Always self-rate-limit.**
  - **No crawling — [REFINED — 2026-07-15].** R1 read *"crawl close to the legal line but stay
    legal."* Ry's R7 answer removes crawling entirely: pdpd does a **direct fetch of a single
    user-provided, user-attested URL and nothing more.** There is no discovery to govern, so the
    robots/rate-limit-for-crawling question is moot; pdpd still **self-rate-limits** the one fetch as
    courtesy. The **mandatory verified-store sign-in** (summary 01 R2) still frames pdpd's access as
    a legitimate merchant reading supplier data.
  - **On a block, tell the user plainly it's the target site's security** and link **legal
    workaround** help-docs only: *(a) become an authorized dealer for proprietary catalogs;
    (b) export/print restricted pages or catalog URLs to spreadsheet/PDF and upload.*
  - **Source blocklist:** **social media, search engines, Amazon and other marketplaces** are
    never accepted as sources.
- **Field access (Q3):** pdpd **can** read any field the store API exposes — standard fields,
  **tags**, and **metafields** — across Shopify / WooCommerce / BigCommerce, but **[REFINED —
  2026-07-15]** it **reads no metafields by default;** the user **designates** which metafields are
  relevant (auto-discovery only *offers* them in the mapping picker). Answered per-platform in the
  [Q3 research doc](../../research/external-source-group-rules-and-field-access.md).
- **Write target:** the PDP **description body** and **user-pointed metafields**, through the
  same field-scoped publishing the core product already constrains
  ([§4.6 there](01-vision-and-core-concept.md#46-publishing--the-hard-constraints)). `[06:31]`
  `[07:00]`
- **Notifications:** account-level, **in-app always + optional email** (Q5). `[05:36]` `[06:31]`

## 7. AI behavior & guardrails

- **The agent proposes; the human disposes.** A scheduled detection **never auto-publishes** —
  it **drafts and notifies**, and a human approves the diff before anything goes live. **[DECIDED]**
  `[06:00]`
- **Supersession edits are minimal and preservative** — add the old number under *"previous part
  numbers,"* swap the new one in place; *"everything else is staying the same."* **[DECIDED]**
  `[06:31]`
- **The relevance judge FLAGS uncertainty — it never silently skips (Q7). [RULED — R1]** A
  **three-way outcome**: *confidently-linked* / *confidently-excluded* / **needs-review
  (flagged)**. The uncertain pages collect in a review queue the user clears; a bulk run
  completes rather than stalling. Same pattern for scheduled-watch proposals the judge is unsure
  about.
- **Heuristics-first, NL-sparing (Q3). [RULED — R1]** Relevance is decided with cheap
  deterministic checks (brand / model / MPN match) before spending any NL/LLM call.
- **Source-usability judgment (Q6). [RULED — R1]** pdpd assesses whether a source (esp. a
  complex PDF) is parseable enough to trust, and **rejects an unusable source up front** instead
  of producing bad data.

## 8. Design & UX cues

- **Two-notification story** the user should recognize: manufacturer says "we changed things,"
  then pdpd says "detected and ready to push." The UI should make pdpd's notification legible
  against the manufacturer's. `[06:31]`
- **Bulk-approve surface** for a quarter's worth of supersessions arriving together — a batch a
  human can clear efficiently, not dozens of one-off diffs; fed by a **digest per watch-run**.
  `[06:00]` `[06:31]`
- **"One or two fields at a time"** framing implies a **light, additive field-binding UI**, not
  a full field-mapping importer. `[03:30]`
- **Source-type guidance in the UI** — nudge toward spreadsheets/URLs, warn that complex PDFs may
  be imperfect. **[RULED — R1]**
- **A "needs-review" bucket** distinct from confidently-linked/excluded, for the judge's flagged
  pages. **[RULED — R1]**

## 9. Scale & non-functional constraints

- **Bursty detection volume:** a single manufacturer can change **dozens of part numbers in one
  quarter**, so a scheduled run can surface many drafts at once — the review/approve path must
  absorb a burst (digest + bulk-approve). `[06:00]` `[06:31]`
- **Source count per PDP:** **one or two** sources (not open-ended). `[00:31]`
- **Cadence:** fixed presets (monthly / 3-mo / 6-mo) bound agent load; no free-form scheduler.
  **[RULED — R1]** `[05:04]`
- **Rate-limited ingestion** at catalog scale; a group rule may span thousands of products.
  **[RULED — R1]**

## 10. Business model

- **Paid-only feature.** *"This is for paid subscriptions only."* **[DECIDED]** `[00:00]`
- **Priced as a subscription add-on, not usage-based.** Ry explicitly rejects per-use: it's
  *"hard to defend"* and *"messy bookkeeping,"* and the user **already pays per post** when they
  publish a detected change. **[DECIDED]** `[09:00]` `[09:33]` `[10:01]`
- **Price: $10 per *store* per month. [RULED — R1]** The transcript says *"$10 per seat"*
  `[10:30]`, but Ry ruled that a **slip** — the add-on follows the core **per-store** convention
  ([§10.3 in 01](01-vision-and-core-concept.md#103-paid--three-tiers-month-to-month)), so it is
  **flat $10/store/mo**, not multiplied by seats.
- **Included (bundled) in tier 3. [RULED — R1]** *"which justifies that higher price for tier 3
  even more."* `[10:30]` With per-store flat pricing, the old "per-seat is undefined at unlimited
  T3 seats" rationale is **moot** — T3 bundling stands purely as a value-add.
- **Detection is *included in the add-on subscription*, not "free." [RULED — R1]** Scheduled
  watches and "look for changes now" are **not metered per-check** — they are a capability the
  add-on pays for. Ry's reframe: *"detection is included in the upgraded subscription — it's not
  free."* `[09:00]` `[10:01]`
- **Publishing meters normally. [RULED — R1]** An approved supersession publish is **one normal
  metered PDP publish** (summary 01 §10.4); a bulk run of 30 supersessions = **30 metered
  publishes**, one per page. **Invariant:** detection is subscription-included, publishing is
  metered — the two never stack on the same event.

## 11. Competitive positioning

- Ry positions this against the **status-quo alternatives for populating/maintaining catalog
  data**: **flat-file systems** and **"Gen AI one by one."** `[07:30]` The differentiator is a
  **connected, judge-verified, scheduled** relationship to the manufacturer's own source of
  truth rather than a one-shot generate or a manual import.
- No named competitor products in this transcript.

## 12. Scope calls

| In v1 (this feature) | Deliberately out | Later / maybe |
|---|---|---|
| Connect 1–2 sources to a PDP: mfr URL, **spreadsheet (preferred)**, PDF `[00:31]` `[01:04]` | **Free-form cadence scheduler** — presets only `[05:04]` | — |
| **Upload/spreadsheet as a source [RULED — R1]** `[01:34]` | Charging per agent-check `[09:00]` | |
| Field-to-source binding incl. metafields/tags (auto-populate) `[02:34]` `[03:01]` | Usage-based pricing for the feature `[10:01]` | |
| Live "flesh out from manufacturer" prompt `[04:31]` | **Sources: social / search / marketplaces** `[Q6]` | |
| Scheduled watch → draft + **digest** notify → human approve `[05:04]` `[06:00]` | | |
| Part-number supersession mechanic `[06:31]` `[07:00]` | | |
| Group rule (dynamic, judge-gated, evidence-gated) `[08:01]` | | |
| In-app notify always, email optional; one digest per run `[05:36]` | | |
| $10/store/mo add-on, free in tier 3 `[10:30]` | | |

## 13. Open questions & contradictions

**Nothing open — this document is settled.** All eight originals were ruled or scoped in Round 1,
and the two residuals were closed in the settling pass. Kept below for traceability.

> **[REFINED — 2026-07-15]** Two settled rulings were *sharpened* by Ry's answers on the
> [Open-Questions Backlog](https://app.notion.com/p/39ec70e5c7b48110a326eb2c5122021c) task (these
> refine, they don't reopen): **(1) metafield reading** — the earlier *"auto-populate is the
> default"* becomes **"by default read *no* metafields; the user designates the relevant ones"**
> (auto-discovery only powers the picker), matching the core product's no-defaults field-mapping
> ([Q15, R7](01-vision-and-core-concept.md#46-publishing--the-hard-constraints)); and **(2) web
> ingestion** — the *"close-to-the-legal-line crawl posture"* becomes **"no crawling at all: direct
> fetch of a single user-attested exact product URL only"** (homepage/broad inputs are not
> discovered; the user gives an exact URL or an upload). Both are reflected in
> [§4.3](#43-connect-a-field-to-an-external-source) and [§6](#6-data-platforms--integrations) above.

*Ruled / resolved:* **Q1** upload-catalog IN (spreadsheets preferred) · **Q2** per-store $10/mo
(not per-seat) · **Q4** three presets + on-demand · **Q5** in-app always, email optional, **one
digest per watch-run** · **Q7** judge flags to a needs-review queue · **Q8** detection
subscription-included, publish meters normally · **Q3 metafield sub-question** auto-populate default
with a narrow manual fallback.

*Scoped + ratified (mechanism pinned in an ADR):* **Q3** dynamic-rule storage, any-API-field
access, and the **heuristics-first judge + verdict cache** at group scale
([Q3 doc](../../research/external-source-group-rules-and-field-access.md)) · **Q6** buy-don't-build
ingest stack, user-provided + attestation, blocklist, rate-limit, and the close-to-the-line crawl
posture ([Q6 doc](../../research/external-source-ingestion-feasibility-and-legality.md)).

*Downstream, not blocking settlement:* the two research docs each graduate into an **ADR**, and the
build-time items they flag (`[§7 of Q3](../../research/external-source-group-rules-and-field-access.md#7-what-must-be-verified-on-the-test-storefronts)`,
Q6 §7) get **verified on the test storefronts** — normal spec/implementation work, tracked there.

## 14. Notable verbatim

> *"But where it gets really tasty is they can make that a scheduled update."* `[04:31]`

> *"Somewhere in the description body, previous part numbers, and list the old part number, and
> then fill the part number wherever it exists with the new one it detects."* `[06:31]` `[07:00]`
> — the whole supersession mechanic in one sentence.

> *"Somehow, which I don't know, and I need Claude's help researching."* `[08:01]` — the group
> rule, handed off explicitly; scoped in R1, detailed in the Q3 research doc.

> *"I don't want them to pay for something they don't use… but per-use, it's hard to defend and
> it's messy bookkeeping."* `[10:01]` — the case against usage-based pricing, in his words.
> R1 reframe: detection is **subscription-included**, not free.

## 15. Parked ideas

- **Outdoors/adventure "tested-product caveats"** `[04:00]` — a distinct use case from part
  numbers (qualitative field notes a manufacturer wants added), and a candidate for its own
  relationship type beyond part-number/fit/spec.
- **Self-hosted catalog PDFs as a source** `[01:04]` — now subsumed by the R1 upload/spreadsheet
  ruling; noted as the on-ramp that made the stable-catalog segment impossible to exclude.
