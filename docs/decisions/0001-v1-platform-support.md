# 0001 — v1 platform support: Shopify, WooCommerce, BigCommerce; Adobe Commerce deferred

| | |
|---|---|
| **Status** | **accepted** |
| **Date** | 2026-07-11 |
| **Deciders** | Ry |
| **Source** | [`../research/pdp-platform-support-justification.md`](../research/pdp-platform-support-justification.md) |

## Context

pdpd must connect to merchants' stores to ingest catalogs and write changes back. Which
platforms v1 supports decides both the addressable market and a large share of the
engineering budget, because every platform is an integration with its own auth, API, and
distribution rails.

Market share by store count and by GMV tell nearly opposite stories, and both matter: store
count drives self-serve distribution, while GMV concentration signals merchants with budget
and catalog complexity. Adobe Commerce is the sharpest case — a very attractive merchant
profile on paper (huge catalogs, enterprise budgets, ~$155B GMV) attached to a genuinely
unattractive integration and go-to-market reality.

## Decision

**v1 supports Shopify, WooCommerce, and BigCommerce. Adobe Commerce / Magento is deferred.**

- **Shopify** — the largest addressable base (~5M+ active stores), the highest GMV among SaaS
  platforms, a unified and well-documented API, and an app store that provides self-serve
  distribution and billing rails.
- **WooCommerce** — comparable store count (~4.5M), dominant in Europe and cost-sensitive
  markets. With Shopify it covers the majority of identifiable e-commerce stores worldwide.
- **BigCommerce** — small store count (~50K) but the best ICP density of the three: mid-market
  and B2B merchants with large catalogs and real budgets, where continuous PDP monitoring is a
  genuine pain rather than a nice-to-have. Its API is architecturally close to Shopify's, so
  the incremental integration cost on an adapter pattern is low, and its marketplace is far
  less saturated.

## Alternatives considered

| Option | Why not |
|---|---|
| Include Adobe Commerce in v1 | Self-hosted installs with wildly varying versions and customized cores mean high integration variance and support burden. No unified auth/billing rails. Sales run through agencies and procurement — a different go-to-market motion, not merely another connector. Risks consuming a disproportionate share of the roadmap for a single-digit share of the addressable market. |
| Shopify only | Simplest build, but it walks straight into Sidekick's walled garden and abandons the very segment (WooCommerce, headless, mixed stacks) that the competitive research identifies as the unoccupied wedge. |
| Drop BigCommerce, ship Shopify + WooCommerce | Saves little (the adapter is close to Shopify's) and gives up the highest-fit merchant profile and the least saturated distribution channel. |

## Consequences

**What this buys us.** Roughly 10M+ addressable stores across the two largest self-serve
ecosystems, plus a high-value mid-market/B2B niche, without taking on enterprise integration
variance or an enterprise sales motion in v1.

**What it costs us.** No access to the Adobe Commerce GMV pool in v1, and no story for the
enterprise brands that live there.

**What it makes harder to change later.** Nothing — *provided* the architectural requirement
below is honored. That condition is the whole reason this decision is safe.

## Architectural requirement (binding)

The data model **must treat the platform as a plugin from day one**:

- A **normalized product/PDP schema**, independent of any single platform's object model.
- **Per-platform adapters** handling auth, ingestion, and write-back.

This is what keeps this decision — and any future platform question (Wix, Squarespace,
Salesforce Commerce Cloud) — cheap to reverse. Specified in
[`../spec/04-platform-adapters.md`](../spec/04-platform-adapters.md) and
[`../spec/03-data-model.md`](../spec/03-data-model.md).

## Revisit when

A **paying enterprise customer** (e.g. a $50M+ GMV Adobe Commerce brand) asks for it. Build it
then as a **paid enterprise integration**, not a marketplace app.
