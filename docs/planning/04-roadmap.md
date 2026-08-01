# Roadmap

> **Status:** **written** — v1.0.0 planning batch, 2026-07-16. Milestone cut lines are
> Claude-proposed under the delegations and marked as such; sequence rationale traces to the
> summaries.
> **Built from:** the settled pre-planning-summary-docs
> ([01](../pre-planning/summaries/01-vision-and-core-concept.md) ·
> [03](../pre-planning/summaries/03-mobile-build-1-scope.md) ·
> [05](../pre-planning/summaries/05-design-direction-rulings.md) ·
> [06](../pre-planning/summaries/06-build1-gating-rulings.md)) and ADRs
> [0001](../decisions/0001-v1-platform-support.md), [0002](../decisions/0002-version-control-storage.md),
> [0005](../decisions/0005-mobile-support.md), [0007](../decisions/0007-v1-platform-staging.md).

## Purpose

Sequence, not dates — what gets built before what, and why that order de-risks the product
fastest. The governing principle comes from summary 01 §4.13: **the single-page loop is the
spine, and the publish-safety machinery is what makes the spine load-bearing.** Bulk,
metrics, and the add-on all consume artifacts only the spine produces.

## 1. v1.0.0 milestones, in order

**Ruled 2026-07-17** (Ry confirmed the packaging, Pre-Development Questions A3; the dependency order was already ruled).

> ⚠️ **Amended 2026-07-31 — the direction changed *after* this plan was executed.** The
> milestones below are the record of what was built and are left as they were. Two rulings now
> cut across them, and the work they imply is **follow-on work against the shipped code**, not a
> re-plan:
> - **[ADR 0013](../decisions/0013-paid-first-and-write-at-install.md) — paid tier proven first,
>   write granted at install.** Touches **M1** (Shopify connect: read *and* `write_products` in
>   one install grant) and **M7** (no second write authorization on Shopify; the free→paid ladder
>   still ships, but free's read-only guarantee there is now **pdpd's entitlement check**, which
>   must refuse a publish the stored token would allow — a test M7 and **M11**'s acceptance loop
>   both owe).
> - **[ADR 0012](../decisions/0012-shopify-native-billing.md) — Shopify's native Billing API.**
>   Touches **M6** (credit purchase is Stripe *or* Shopify Billing, with the
>   `pdpd_cap <= shopify_capped_amount` invariant) and **M7** (subscription lifecycle on two
>   rails). Not required for v1.0.0's developer-approval ship; **required before App Store
>   submission**.

| # | Milestone | Contents | The riskiest assumption it tests |
|---|---|---|---|
| **M0** | **Foundations** | The data-directory seam + test instance ([spec 07](../spec/07-test-instance.md)); Postgres schema with the four fixed version-store properties (ADR 0002); stack scaffold on Azure ([ADR 0009](../decisions/0009-v1-application-stack.md)); auth (email+password / Google OAuth); store-scoped seat model. | That the seams (data dir, append-only versions, store tenancy) are right — everything after is expensive to re-cut. |
| **M1** | **Connect & ingest — Shopify** | OAuth with store-email verification; read scopes; catalog read + identifier store; CSS read with upload fallback; catalog-dimensions agent; onboarding wizard with connection proof; field mapping (incl. Title). | That an authenticated connection reliably yields catalog + CSS + identifiers — the front door works. |
| **M2** | **The core loop** | Omnibox; sandbox editor; NL editing producing the WIP PDP in the site's CSS; carousel/side-by-side preview; draft PDPs; asset upload/placement; context memory (both layers). | The product thesis: NL editing renders faithfully in the merchant's own CSS and feels *not complicated*. |
| **M3** | **Judge & publish** | Preservation judge tiers 1–2 (fence-and-mask, manifest checks); containment primitive; page-builder refusal; field-scoped publish with pre/post read + diff; free clipboard path with user-triggered verification. | The whole safety claim: publishes that provably drop nothing, at ~zero token cost per page. |
| **M4** | **Version control & revert** | Append-only version store in anger; Version Manager; revert (re-push, no credits, media stays); baseline capture at first edit. | That GitHub-like semantics on Postgres serve real product queries (what was live when, what changed in a run). |
| **M5** | **Metrics & ROI** | Platform-report ingestion; tracked-SKU population (R8); trailing windows + Δ% vs. baseline; the ruled metrics-tracker table; admin visibility split. | That platform reports can be mirrored exactly, and the baseline story holds on free (verified publishes only). |
| **M6** | **Bulk** | Evidence gate; buckets from natural breaks (user orders them); staged rollout; flag-and-skip bucket; confidence sample; saved bulk actions; the meter; spend caps + breach forecast + three doors; credit purchase (Stripe). | The scale economics: judge escalation stays under the ceiling, a run is resumable, and the cap forecast makes spend legible. |
| **M7** | **Tiers & money** | Free/paid boundary end to end; second write authorization; trial ladder; downgrade; rebates + never-expiring credits; anti-abuse guardrails (Ry-editable); usage dashboard. | That the free→trial→paid ladder works mechanically before anyone walks up it. |
| **M8** | **External sources (add-on)** | Source connect (URL/spreadsheet/PDF); usability judge; field-to-source binding; live flesh-out; scheduled watch + digest; supersession mechanic; group rules (ADR 0003); ingest stack (ADR 0004). | The annuity: recurring detection work merchants keep paying for (the Q47 retention answer). |
| **M9** | **BigCommerce adapter** | Second adapter through the same interface; connection-proof fallback (F2); adapter conformance suite green. | ADR 0001's binding claim: a platform really is a plugin — measured by how little of M1–M8 changes. |
| **M10** | **Mobile view** | PWA-lite route; returning login; reporting viewer; admin team settings; PDP file-browser; jobs + activity log; revert (single + batch). | That read-only APIs + one write (revert) cover the on-the-road jobs without a weak editor. |
| **M11** | **Hardening & done** | NFR measurement against the §5 targets in [planning 01](01-product-requirements.md); ROI-calculator page (D5c); Shopify developer approval; the acceptance loop (A5) run end to end on both paths. | That "done" is demonstrated, not claimed. |

Dependency notes: M3 cannot precede M2 (the judge needs something to judge); M4 must precede
M5 (baselines hang on versions); M6 consumes all of M1–M5 (bulk is a loop around the spine);
M9 is deliberately *after* the product is whole, so the adapter interface is proven against a
finished consumer; M10 is late because every mobile surface is a viewer over data earlier
milestones create. The mobile-width **preview** in the desktop editor ships with M2 — it is
part of the editor, not of M10.

## 2. What each stage deliberately does not build

- **M0–M5 build no million-SKU machinery.** Scale is a requirement on the design, not a
  deliverable — the seams must exist, nothing may be O(catalog) in a way that only surfaces
  at a million (summary 01 §9, R4). The first bulk runs are hundreds, not millions.
- **M1 builds one adapter.** Proving the interface with two platforms happens at M9, when
  there is a whole product to conform to.
- **No listing work** beyond developer approval — the App Store listing is post-build-1
  (summary 06 D5a).

## 3. Parked until after v1.0.0 — with pull-forward triggers

The full deferral table lives in [`02-scope-and-non-goals.md`](02-scope-and-non-goals.md) §3.
The roadmap-relevant ones:

| Parked | Priority | Trigger |
|---|---|---|
| **WooCommerce adapter** | First post-v1.0.0 item | Shopify + BigCommerce testing done (ADR 0007) |
| **Light theme** | High — "a priority" | A later build; tokens derived now in design 03 (summary 05 §8) |
| **Tablet support** | Normal | Future release; phone view proven first (ADR 0005) |
| **Automated mobile visual QA** | Normal | Rendering economics change, or real regressions demand it (summary 03 §6) |
| **Full PWA (offline/push)** | Normal | Jobs/activity monitoring grows push demand (ADR 0005) |
| **A/B testing** | Low — "v2, and only maybe" | Merchant demand; v1.0.0 forecloses nothing (summary 05 §10) |
| **Account-wide context** | Low | Store-level context proves itself in v1.0.0 testing (summary 04 §6) |

## Open questions

- [x] ~~Ratify the M-boundaries~~ — **confirmed by Ry 2026-07-17.** (they are packaging, not policy — the dependency order is the
  ruled part).
