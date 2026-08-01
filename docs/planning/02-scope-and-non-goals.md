# Scope & Non-Goals

> **Status:** **written** — v1.0.0 planning batch, 2026-07-16. Assumptions are marked inline.
> **Built from:** the settled pre-planning-summary-docs
> ([01](../pre-planning/summaries/01-vision-and-core-concept.md) ·
> [02](../pre-planning/summaries/02-external-source-context.md) ·
> [03](../pre-planning/summaries/03-mobile-build-1-scope.md) ·
> [04](../pre-planning/summaries/04-store-context-memory.md) ·
> [05](../pre-planning/summaries/05-design-direction-rulings.md) ·
> [06](../pre-planning/summaries/06-build1-gating-rulings.md)) and ADRs
> [0001](../decisions/0001-v1-platform-support.md)–[0007](../decisions/0007-v1-platform-staging.md).

## Purpose

The fence around v1.0.0. A feature is in scope, deliberately out, or deferred — each with a
stated reason. Non-goals are as load-bearing as goals.

## 1. In scope for v1.0.0

The full requirement statements live in
[`01-product-requirements.md`](01-product-requirements.md); this is the fence-post list:

- **Platforms:** Shopify + BigCommerce adapters (WooCommerce deferred — see §3), behind the
  plugin architecture ADR 0001 makes binding.
- **The core loop:** single-PDP NL editing in a sandbox, WIP PDP, draft PDPs (≤10), carousel
  before/after in the site's own CSS, asset upload/placement (additive only, YouTube links
  yes, video files no).
- **Safety:** the four hard constraints; the preservation judge on every tier (deterministic
  tier 1, escalation ladder); the containment primitive; page-builder refusal; explicit
  field mapping with no defaults.
- **Publishing:** field-scoped paid publish with pre/post read + diff + paper trail; the
  free clipboard path with user-triggered verification.
- **Version control:** Postgres-backed GitHub-like semantics (ADR 0002), the Version
  Manager, full-run revert at no credit cost.
- **Bulk:** evidence gate, pdpd-defined buckets ordered by the user, staged rollout on
  natural breaks, flag-and-skip review bucket, ~25-page stratified confidence sample,
  auto-saved + named **saved bulk actions**, cap-breach forecast with the three doors.
- **Metrics & ROI:** platform-sourced KPIs, trailing windows, pre-edit baselines from first
  edit, tracked-SKU population per R8, admin-by-default visibility, the ruled metrics-tracker
  table.
- **SEO field generation.**
- **External source context** (paid add-on): connect/bind/flesh-out, scheduled watch with
  digest notifications, supersession mechanic, dynamic group rules (ADRs 0003/0004).
- **Store context memory:** two layers, 2,000-char caps, admin-wins, non-blank reminder.
- **Mobile:** the viewer-and-revert PWA-lite (ADR 0005) and the desktop editor's
  mobile-width preview.
- **Business plumbing:** free tier + three paid tiers (structure ruled, numbers placeholder),
  the once-only trial, downgrade-keeps-everything, credits that never expire, spend caps and
  usage visibility, **billing per rail** — Stripe for direct signups, Shopify's native Billing
  API for Shopify-sourced merchants ([ADR 0012](../decisions/0012-shopify-native-billing.md)) —
  store-scoped seats, email+password / Google OAuth login, anti-abuse guardrails on all plans
  (Ry-editable).
  > **Amended 2026-07-31.** **The paid tier is built and exercised first**
  > ([ADR 0013](../decisions/0013-paid-first-and-write-at-install.md)) — a build order, so every
  > feature is testable end to end. **The free tier stays in scope, undiminished**; on Shopify
  > its read-only guarantee is enforced by pdpd's entitlement check rather than by a withheld
  > scope. **Shopify's billing rail is in scope but not necessarily in v1.0.0:** the rail is
  > mandatory for a *listed* app, and v1.0.0 ships on developer approval with no listing —
  > **submission is the deadline, not v1.0.0**.
- **GTM deliverable:** the ROI-calculator page (summary 06 D5c).
- **The isolated-profile test instance** ([`spec/07`](../spec/07-test-instance.md)) — an
  architectural requirement, not a feature.

## 2. Deliberately out — permanent non-goals

Each of these is a statement of what pdpd *is not*, with the reason on the record:

| Non-goal | Why |
|---|---|
| **Creating any page on a merchant's site** | Hard constraint #1 — loose pages hurt SEO and ad integrations; page creation stays with the merchant. No canary pages either. |
| **Writing outside the designated, user-mapped fields** | Hard constraint #2. Includes: price, SKU, inventory, variants. |
| **Modifying theme or CSS assets** | Hard constraint #3 — *"just like a front-end employee couldn't."* |
| **Removing/replacing media pdpd didn't add; touching the primary image** | Hard constraint #4 — the worst a bad run can do to media is add something deletable. |
| **Deleting a published version from history** | The paper trail is the product's evidence; a user who could delete it could delete what pdpd did to their store. |
| **Anonymous / no-store-connection mode** | The plagiarism gate — a verified store connection is mandatory on every tier. |
| **Bulk hand-off in free, in any form** | No CSV, no export — bulk-at-scale is the paid line whether pdpd pushes or the user does. |
| **Being the system of record for revenue data** | pdpd reads the platform's reports; the numbers must match what the merchant already sees. |
| **Publishing to page-builder-rendered descriptions** | A publish that reports success and changes nothing is the one unsurvivable failure. Those stores get the free clipboard path. |
| **GMV-based or per-conversation pricing; hidden AI-cost pass-through** | Failed or resented in market ([research §10](../research/pdp-nl-editor-competitive-research.md)). |
| **The enterprise/locked-stack segment (SSO, SOC 2, procurement paperwork)** | Out of the ICP by definition — they cannot say yes. A deliberate revenue choice. |
| **An LLM as the publish gate** | The publish veto is deterministic, forever ([judge research](../research/preservation-judge-technique.md)). |
| **Crawling; ingesting non-user-provided sources** | ADR 0004 — single attested URL, no discovery, source blocklist. |
| **A marketing site (build 1)** | Ruled out; the ROI-calculator page is the GTM asset (summary 06 D5c). |
| **Per-site test-site build plans** | Out of doc scope — test-site references in the repo are pre-planning context only (summary 06 A3). |

## 3. Deferred — with the trigger that pulls each forward

| Deferred item | Target | Pull-forward trigger |
|---|---|---|
| **WooCommerce adapter** | Next build after v1.0.0 | Shopify + BigCommerce testing done (summary 06 A4, ADR 0007). The adapter interface ships in v1.0.0; only the implementation waits. |
| **A/B testing (all of it — engine, marking, hand-off)** | v2, **and only maybe** (summary 05 §10) | Merchant demand after v1.0.0; version model already keeps every published version addressable, immutable, dated, so nothing is foreclosed. |
| **Light theme** (navies + coral on white) | Later build, **a priority** | Token derivation happens now in [`design/03`](../design/03-design-system.md); shipping waits for a later build (summary 05 §8). |
| **Tablet support** | Future release | Explicitly unsupported in v1.0.0, not half-supported (ADR 0005). Revisit when the phone view is proven. |
| **Full PWA (offline, push)** | Later release | Push pairs with job monitoring; pull forward if jobs/activity demand grows (ADR 0005). |
| **Account-wide AI context** | v2 candidate | v1.0.0 testing shows the store-level context memory earns it (summary 04 §6). |
| **Title Optimizer** | v2 | Needs its own safety story: what points at this title, what breaks if it changes (summary 01 R4). |
| **User-definable bulk buckets** | v2 | Needs answers for overlap, coverage, and empty sets (summary 01 R6). |
| **Adobe Commerce / Magento, custom sites** | Enterprise integration, later | A paying $50M+ GMV brand asks (ADR 0001). |
| **Public integrator API** | Post-v1.0.0 | v1.0.0's API is the internal frontend↔backend contract only (summary 06 E1). |
| **Multi-tenant SaaS deployment** | Post-v1.0.0 | v1.0.0 may be single-tenant (summary 06 C1); revisit with real customer count. |
| **Shopify App Store listing** | Post-build-1 | Ships when needed, provided the app works for the test store on developer approval alone (summary 06 D5a). |
| **Optional Git mirror of version history** | Later, optional feature | Customer demand (ADR 0002 — never the foundation). |
| **Catalog-wide reporting / data-science layer, top-10 lists** | v2 | Needs a year of data to say anything true (summary 01 §4.13). |
| **Marketplace connectors (Amazon/Walmart/eBay)** | Future, maybe | Red ocean; no CSS surface. Treat as a future connector only ([research §13](../research/pdp-nl-editor-competitive-research.md)). |
| **Exact paid KPI list** | Post-build-1 | *"I won't know until I experiment"* — shape fixed, list open (summary 01 R2). |
| **Preview / test-store publishing target** | v1.0.0 only if cheap | Still `[EXPLORING]`; nothing depends on it (summary 01 §4.9). |
| **Per-platform billing-rail workarounds** | ~~As needed~~ — **Shopify's is now designed for, not deferred** | Summary 06 B3 assumed rails could be handled reactively. Shopify's rule bit: a *listed* app must bill through Shopify's Billing API, and it reaches the meter and the spend cap, not just the checkout ([ADR 0012](../decisions/0012-shopify-native-billing.md)). Other platforms keep the reactive posture. |

## 4. Mobile hard restrictions (v1.0.0)

Restated as scope because they are fence-posts, not omissions (summary 03 §4, ADR 0005): no
onboarding or first login on a phone; no NL prompt anywhere in the phone app; no creating
batch runs; nothing publishes from a phone except revert (so no review/approve queue on
mobile); no desktop UI on a phone; **no tablet support at all**.

## Open questions

- [ ] _(none — every fence-post above traces to a ruling)_
