# Product Requirements

> **Status:** **written** — v1.0.0 planning batch, 2026-07-16. Assumptions are marked inline.
> **Built from:** the settled pre-planning-summary-docs
> ([01](../pre-planning/summaries/01-vision-and-core-concept.md) ·
> [02](../pre-planning/summaries/02-external-source-context.md) ·
> [03](../pre-planning/summaries/03-mobile-build-1-scope.md) ·
> [04](../pre-planning/summaries/04-store-context-memory.md) ·
> [05](../pre-planning/summaries/05-design-direction-rulings.md) ·
> [06](../pre-planning/summaries/06-build1-gating-rulings.md)) and ADRs
> [0001](../decisions/0001-v1-platform-support.md)–[0005](../decisions/0005-mobile-support.md).

## Purpose

The canonical answer to *what pdpd is and what it must do* — the document every other planning
artifact defers to. Requirements only; the *how* is the [spec](../spec/)'s job.

**Release naming:** "build 1" and **v1.0.0** name the same release; documents use v1.0.0
(summary 06 A2). Terminology used throughout the doc set: the in-progress edited version is the
**WIP PDP**; a saved unpublished version is a **draft PDP**; a saved bulk setup is a
**saved bulk action** (summaries 05 §1, 06 E4).

## 1. Problem statement

Three problems, in the order they compound (summary 01 §2):

1. **The pain: manual, repetitive PDP editing.** Front-line e-commerce staff edit product
   content by hand, one listing at a time. The tedium crowds out the creative work that moves
   the number. pdpd's thesis: *"eliminate the tedious manual work of making excellent
   descriptions and bring more human creativity to the task."*
2. **The proof problem.** Teams cannot show that a content change earned anything, so PDP work
   goes unfunded and unprioritized. Metrics/ROI against a pre-edit baseline is therefore a
   day-one requirement, not an add-on.
3. **The fear problem.** PDPs carry custom code, app hooks, and advertising integrations;
   breaking them is *"just brutal for the client."* Merchants don't let tools near their product
   pages. Everything below labelled a **hard constraint** exists because of this sentence.

## 2. Target user

The ICP is defined by **tech-stack autonomy, not company size** (summary 01 §3, R4): any
e-commerce team on a bespoke, built-as-needed stack — from a 400-SKU operator to a $4B,
20-store merchant. Out: enterprises with prescribed corporate stacks, and Salesforce-class
suites with heavy AI built in. The qualifying question is *"can this person connect a new tool
to their store without asking a committee?"* Personas and jobs:
[`03-personas-and-jobs.md`](03-personas-and-jobs.md).

## 3. The four hard constraints

These are requirements on **every** capability below. They are not settings, not tiers, and
not negotiable (summary 01 §4.6, §4.4a, R1/R3):

| # | Constraint |
|---|---|
| 1 | **Never create a page on a merchant's site.** Ever. On any platform. |
| 2 | **Write only to designated fields**, explicitly mapped by the user — v1.0.0 writable fields: description, bullets, images (additive), SEO fields, tags. **Never the product title** (a join key — v2 "Title Optimizer" needs its own safety story). No default field is ever assumed. |
| 3 | **Never modify theme or stylesheet assets** — *"just like a front-end employee couldn't."* pdpd requests no theme-write scope on any platform. |
| 4 | **Media is additive only.** pdpd may add media (appended after existing media) and may remove only media it added, on request. The baseline primary image is untouchable and unsortable. |

Supporting invariants: nothing reaches a live store without explicit human approval; a
publish is always preceded and followed by a whole-page read with a diff on file; a published
version can never be deleted from history; removal of anything is always its own act, never a
side effect.

## 4. Functional requirements, by capability

### FR-1 — Connect & ingest (the front door)

- A **verified store connection is mandatory on every tier** — the plagiarism gate. The
  connection must be authenticated by an email associated with the official store account
  (summary 01 §6, R2/R3).
- Two connection levels: **read-only** (free, forever) and **connected write** (paid), where
  write is an explicit authorization scoped to the designated fields only. **On BigCommerce and
  WooCommerce that authorization is a second, separate consent at first publish; on Shopify it
  is granted at install alongside read** ([ADR 0013](../decisions/0013-paid-first-and-write-at-install.md)).
  The *levels* are a product and entitlement distinction on every platform — what varies is only
  when the platform grant is obtained.
- v1.0.0 connects **Shopify and BigCommerce**; WooCommerce is a future build
  (summary 06 A4, [ADR 0007](../decisions/0007-v1-platform-staging.md)). The platform is a
  plugin behind an adapter and a normalized data model
  ([ADR 0001](../decisions/0001-v1-platform-support.md), binding requirement).
- Style ingestion: read theme CSS via the authenticated connection; direct CSS upload is the
  fallback. pdpd must detect multiple CSS templates across a catalog; exactly one CSS is
  loaded per editing session (summary 01 §4.1, R7).
- A **catalog-dimensions agent** enumerates template variants, taxonomy (tags, collections,
  product types, brand/vendor), and proposes bulk-action buckets while learning the store
  (summary 01 §4.2, R7).
- Onboarding is a **blocking wizard** with a connection proof (90-day best seller), preemptive
  "why connect" copy, and Title field mapping (summary 05 §6; degradation on thinner
  reporting per summary 06 F2).

### FR-2 — Single-PDP editing (the core loop)

- The user finds a PDP via the **topbar omnibox**: pasting the public URL is no-click
  straight-to-load; any stored identifier (variant id, parent id, SKU, UPC, title, URL) is
  searchable (summary 05 §5).
- The user describes the outcome in natural language; pdpd produces the **WIP PDP**, rendered
  in the site's own CSS, in a sandbox that never touches the live store.
- Iterating **overwrites** the WIP PDP with an easy undo; keeping a direction is an explicit
  **save as draft PDP** (up to 10; saved drafts live 30 days, abandoned options 3 days —
  summary 01 §4.3, R7).
- Before/after defaults to a **carousel** (WIP PDP ↔ live published PDP), with fixed-aspect
  side-by-side and linked scrolling as the option; the preview is **exactly-as-live**, never
  annotated; text diffs appear on request in the conversation pane (summary 05 §2–3).
- Asset upload prompts for placement; no video files (YouTube links accepted and encouraged);
  a store-specific Published Assets Library holds pdpd-published media only (summary 01 §4.4).

### FR-3 — Preservation judge (pre-publish integrity)

- Runs on **every publish, every tier** — as a warning on free, a gate on paid.
- It is an **escalation ladder, not an agent**: tier 1 is deterministic (counts, presence,
  ratios, structural checks on text, hyperlinks, and media links), runs on 100% of pages at
  ~zero token cost, and can fail a page outright; a model call happens only when tier 1 cannot
  classify something (summary 01 §4.5, R4/R7).
- The judge's remit is **preservation** (is anything that mattered gone?), never quality.
  No rendered/pixel comparison; no canary page — the never-create-a-page constraint holds
  absolutely.
- Technique and per-platform hazard checklist:
  [`research/preservation-judge-technique.md`](../research/preservation-judge-technique.md),
  [`research/pdp-preservation-risk-by-platform.md`](../research/pdp-preservation-risk-by-platform.md);
  architecture in [`spec/05`](../spec/05-ai-agent-and-guardrails.md).

### FR-4 — Publishing

- **Paid:** read the whole live page → push only the mapped fields → read back → diff → file
  the paper trail.
- **Free:** copy-to-clipboard in the format the connected platform's editor accepts, one page
  at a time (no CSV, no export, no bulk hand-off of any kind). Verification is
  **user-triggered**: "I pasted and launched, now check" runs the containment check, which is
  the only way a free version reaches history and metrics (summary 01 §4.6, R2/R7).
- **The containment primitive** — "does the field's content appear on the rendered page?" —
  is built once and does three jobs: page-builder detection, free-tier paste verification,
  silent-publish-failure detection (summary 01 R5).
- **Page-builder-rendered descriptions are refused, not warned about**; those stores are
  routed to the free clipboard path. Headless storefronts fail as *"we can't verify this
  page"* — a different refusal with different wording.

### FR-5 — Version control

- GitHub-like semantics (history, diff, revert, tag) on Postgres — not a repo per store
  ([ADR 0002](../decisions/0002-version-control-storage.md)). Append-only, content-addressed,
  temporal validity, `bulk_run_id` grouping, store-tenant boundary.
- Kept: the pristine original (forever) and every published version (permanent). Draft PDPs
  are deletable; NL iterations are discarded.
- **Revert re-pushes a stored version, costs no credits, and never strips media pdpd added.**
  A bulk run is revertable in full.
- The desktop surface is the **Version Manager** (summary 05 §4): pdpd-changed products only,
  always-a-dropdown of versions including the baseline, Preview/Revert with confirmation and
  invisible safety judges, 3-dot → metrics / edit-this-draft.

### FR-6 — Bulk actions

- Gated on **published evidence**: one representative PDP taken through the loop to the live
  site, verified by hand, supplied and approved before any fan-out (summary 01 §4.10).
- **pdpd defines the buckets** from the catalog's natural breaks (tags, collections, URL
  structure, product type/vendor, template); the user only orders them. Staged rollout runs
  bucket by bucket; the user can stop between tranches.
- Pre-flight every target; flag-and-skip anything wildly divergent into a review bucket;
  CSS-consistency mismatches are bucketed, not forced.
- End-of-run **confidence sample**: ~25 pages (never past ~50), stratified — never random,
  never growing with the batch.
- **Saved bulk actions**: the setup auto-saves as it is built; the user can save it as a named
  saved bulk action (exemplar reference, target set, selection rule, timestamps, cost
  estimate); the rule re-resolves at run time.
- **Spend forecast before the run**: a cap breach is predicted, never hit — pre-buy credits /
  run partially / save the bulk action and go get approval (summary 01 §10.7).

### FR-7 — Metrics & ROI

- Per published SKU: platform-sourced revenue, units, traffic (+ conversion and top-5 KPIs on
  paid), trailing 30/90/365, **% change vs. the pre-edit baseline**. Baselines start
  collecting at first edit, every tier. pdpd is never the system of record — it reads the
  platform's own reports (summary 01 §4.11).
- Tracked-SKU population (summary 01 R8): free = ≥1 sale trailing 30 days; paid = ≥1 sale
  trailing 2 years; **every SKU published through pdpd is always tracked**, on every tier.
- Metrics/ROI is an admin surface by default; an admin can enable it per user.
- The build-1 metrics tracker surface is ruled: a sortable, filterable table with windowed Δ%
  ([design references, sketches](../design/references/sketches/README.md)).

### FR-8 — SEO generation

After the user settles a WIP PDP, pdpd offers SEO content, pushed to its own explicitly
mapped field — same field-scoped safety as everything else (summary 01 §4.12).

### FR-9 — External source context (paid add-on)

Summary 02, end to end: connect 1–2 authoritative sources per PDP (exact product URL,
spreadsheet preferred, PDF judged); field-to-source binding with no metafields read by
default; live "flesh out from the manufacturer" prompting; **scheduled source watch** (three
presets + on-demand) that drafts and notifies but never auto-publishes; part-number
supersession preserving the old number; dynamic group rules, heuristics-first and judge-gated
([ADR 0003](../decisions/0003-external-source-group-rules-and-field-access.md)); ingestion is
buy-not-build, single attested URL, no crawling
([ADR 0004](../decisions/0004-external-source-ingestion-and-legal-posture.md)).
$10/store/mo, bundled into tier 3. Detection is subscription-included; publishes meter
normally.

### FR-10 — Store-specific context memory

Two layers (summary 04): admin store-level context (admin settings, injected into every AI
surface) and store-user-level context (per user + store, chat/editing sessions only), each a
single free-text field capped at **2,000 characters**; admin wins on conflict; pdpd reminds
the user when a non-blank store-user-level context exists. No account-wide context in v1.0.0.

### FR-11 — The mobile surface

A dedicated, installable **PWA-lite web view** ([ADR 0005](../decisions/0005-mobile-support.md),
summary 03): returning login only; catalog reporting viewer over the tier's tracked-SKU
population; admin-only team-settings edit; file-browser PDP viewer (live → new tab, past
versions in-app, view-only); background jobs + activity log; and **revert** (one PDP or an
entire batch run) — the only mobile write. No NL prompt, no batch creation, no desktop UI on
a phone, no tablet support. Inside the desktop editor, a mobile-width PDP preview is the
mobile-layout QA (human judgment; no automated visual check).

### FR-12 — Account, tiers & money plumbing

- **Users and seats belong to each store**; the account level exists only for switching
  between stores without logging out. Stores under one account can sit on different tiers
  (summary 06 B1).
- pdpd login: email+password or Google OAuth; the store connection keeps its own store-email
  authentication — two different identities (summary 06 B2).
- Billing runs on **the rail the merchant arrived through**: **Stripe** for direct signups,
  **Shopify's native Billing API** for Shopify-sourced merchants
  ([ADR 0012](../decisions/0012-shopify-native-billing.md), superseding summary 06 B3's single
  rail). Same tiers, same meter, same rebate ladder on both — the rail is plumbing, not a
  pricing distinction. A Shopify-sourced merchant is **never** sent to an external checkout.
  Tier structure and meter per [`05-pricing-and-packaging.md`](05-pricing-and-packaging.md).
- Free tier: 5 seats, 1 store, truly unlimited edits, clipboard hand-off, judge, verified
  version history, partial metrics. One 30-day tier-3 trial per account, never re-offered,
  no card to start; card required at first bulk run. Downgrade keeps everything.
  **Deferred as a v1.0.0 target** ([ADR 0013](../decisions/0013-paid-first-and-write-at-install.md)):
  the terms stand, but pdpd builds the paid product first, and on Shopify a read-only
  connection is not currently possible because the install grants write.
- Spend controls: user-set daily/monthly caps with tier defaults, always-visible spend, a
  Usage section in settings, and the pre-run breach forecast.
- **Anti-abuse guardrails on free and all paid plans** — bot-signup detection, concurrency
  limits, extreme fair-use throttles — sized so no honest human hits them, editable by Ry in
  a config file or admin interface (summary 06 E2).

## 5. Non-functional requirements

- **Scale: both targets.** The 100-listing batch and the million-SKU catalog are both design
  targets; scale is a requirement on the v1.0.0 design, not a v1.0.0 deliverable — nothing may
  be O(catalog) in a way that only surfaces at a million (summary 01 §9, R4).
- **Judge efficiency** (delegated numbers — summary 06 D2). **[ASSUMPTION — proposed for
  ratification]:** tier-1 resolves ≥95% of pages in a bulk run without a model call
  (escalation-rate ceiling 5%); average judge cost ≤ $0.0005 per page judged (≤10% of the
  lowest metered price); a fully-refused batch costs a rounding error.
- **Latency** (delegated — summary 06 D3). **[ASSUMPTION]:** first WIP PDP render after an NL
  turn p50 ≤ 15 s, p90 ≤ 40 s; publish round-trip (push + read-back + verify) ≤ 30 s; omnibox
  URL paste-to-loaded-PDP ≤ 5 s on an ingested catalog.
- **Bulk throughput** **[ASSUMPTION]:** sustained ≥ 10,000 PDPs/hour per store where platform
  rate limits allow; a run is resumable and partial-failure-safe at any point.
- **Availability** **[ASSUMPTION]:** 99.5% monthly for the v1.0.0 single-tenant deployment;
  a bulk run in flight survives a worker restart without double-publishing.
- **Cost ceilings:** token use on bulk must be actively optimized (heuristics-first judge,
  fence-and-mask, verdict caches); the user's spend is bounded by their own caps.
- **Metrics fidelity:** numbers must match the platform's own reports.

## 6. Constraints inherited from the platforms

- Shopify: app-rails onboarding; **developer approval is a build-1 requirement** so the app
  works on Ry's test store; App Store listing is post-build-1 (summary 06 D5a). Admin editor
  may mangle content the API round-trips — read-back verification is mandatory.
- BigCommerce: thinner native reporting — the connection proof degrades gracefully (best
  seller by units, or a catalog signal; summary 06 F2).
- WooCommerce (future build): self-hosted variance; the adapter shape is specced in v1.0.0
  ([`spec/04`](../spec/04-platform-adapters.md)) but not shipped.
- All platforms: rate limits budget the bulk fan-out; scopes are least-privilege (write limited
  to the designated surfaces; **never theme-write**). **Read-first staging is per-platform** — a
  second consent on BigCommerce/WooCommerce, one install-time grant on Shopify
  ([ADR 0013](../decisions/0013-paid-first-and-write-at-install.md)).

## 7. Acceptance criteria — what makes v1.0.0 done

Confirmed as proposed (summary 06 A5): **Ry runs the full loop against the test stores, on
free and paid paths both** — connect, single-PDP edit, publish, judge, version history,
metrics baseline, one bulk run with staged rollout, an external-source watch, and a mobile
revert. Platform coverage at ship: Shopify + BigCommerce. Additionally the
[test instance](../spec/07-test-instance.md) must run factory-fresh beside the production
instance, per the application-spec SOP.

> ⚠️ **Affected by [ADR 0013](../decisions/0013-paid-first-and-write-at-install.md) — needs
> Ry's confirmation.** "On free and paid paths both" was ruled when both paths were v1.0.0
> targets. **The paid path is now the gate**, and the free half of this run is only meaningful
> where a read-only connection exists — which on Shopify it currently does not. **Proposed
> reading, pending Ry:** the acceptance run is the **paid** loop on **both platforms**, plus the
> free clipboard path **on BigCommerce only**, with the Shopify free path deferred with the
> tier. The rest of the criteria are unchanged. This is written as a proposal because acceptance
> criteria are Ry's ruling, not Claude's to narrow.

## Open questions

- [ ] The NFR numbers in §5 are Claude-proposed assumptions under the D2/D3 delegations —
  ratify or adjust when the first real measurements exist.
- [ ] **The free-tier shape** ([ADR 0013](../decisions/0013-paid-first-and-write-at-install.md)):
  same app with entitlement-gating, or a second read-only Shopify listing? And does *"the free
  trial version"* mean this forever-free tier, the once-ever 30-day trial, or both? They defer
  differently ([planning 05 §3](05-pricing-and-packaging.md)).
- [ ] **§7's acceptance criteria** above — confirm the proposed reading or restate it.
