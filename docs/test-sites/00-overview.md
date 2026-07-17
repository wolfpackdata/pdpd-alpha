# Test sites — overview

| | |
|---|---|
| **Status** | **draft** — first pass from Ry's notes, not yet settled |
| **Date** | 2026-07-13 |
| **Source** | Ry's notes, 2026-07-13 (not a Loom transcript) |
| **Role** | **Source of truth** for the three test storefronts. The per-site build plans cite this document and stay aligned with it. |

## Why we run our own storefronts

pdpd v1 supports **Shopify, WooCommerce, and BigCommerce**
([ADR 0001](../decisions/0001-v1-platform-support.md)). Building and testing the platform
adapters, the ingestion pipeline, the write-back path, and the A/B measurement loop all require
**real stores on all three platforms** — with real catalogs, real themes, real traffic, and real
consequences for getting a write wrong.

The obvious way to get those is to ask a client for access to theirs. **We are deliberately not
doing that.** Instead Ry launches **three of his own e-commerce sites, one per platform**:

- **No client risk.** An early-stage tool writing to a catalog will break things. It should break
  *our* things.
- **No permission bottleneck.** No waiting on a client's approval to reindex a catalog, rewrite
  200 PDPs, or run a two-week A/B test.
- **Full-depth access.** Admin, API credentials, theme code, analytics, and the merchant's own
  point of view — the whole surface pdpd has to work against, without redaction.
- **Features on demand.** When pdpd needs a case it can't yet handle (a 5,000-SKU catalog, a
  product with 40 variants, a broken schema.org block), we **build that case into a test site on
  purpose** and then test against it. The sites are a fixture we control, and they grow with the
  product.
- **They are also the demo.** Screenshots, the launch site, and the sales narrative come out of
  stores that genuinely run on pdpd.

## The three sites

| Platform | Site name | URL | Business |
|---|---|---|---|
| **Shopify** | PackBowl | [packbowl.food](https://packbowl.food) | _(TBD — see open questions)_ |
| **BigCommerce** | Wolfpack AI Coaching | [www.wolfstrategyllc.com/aicoaching/](https://www.wolfstrategyllc.com/aicoaching/) — _**moving to a subdomain** (accepted by Ry 2026-07-15); see [recommendations](#recommendations--proposed-not-accepted)_ | AI coaching, sold under Wolf Strategy LLC |
| **WooCommerce** | Music Life Store | [www.ryanmusiclife.com/store/](https://www.ryanmusiclife.com/store/) | _(TBD — see open questions)_ |

All three are intended to be **real, live, transacting storefronts** — actual businesses taking
actual orders, not throwaway sandboxes. That is what makes them valuable as fixtures, and it is
also what makes the rules of engagement below binding rather than advisory.

Each site is the **only** store on its platform for our purposes: one platform, one site, no
ambiguity about which store an adapter bug reproduces on.

## What each site exists to exercise

> **Assumption.** The coverage below is inferred from the site names and platform fit — it is
> *not* yet settled with Ry. Treat every row as a proposal until the per-site build plans
> confirm it.

| | PackBowl (Shopify) | Wolfpack AI Coaching (BigCommerce) | Music Life Store (WooCommerce) |
|---|---|---|---|
| **Catalog shape** | Physical goods, variant-heavy (size / flavor / pack), SKU count grows on demand | Services and digital offerings — packages and tiers rather than shipped goods | Merch plus digital downloads — mixed fulfillment in one catalog |
| **Hosting model** | Own apex domain, standard Shopify storefront | **Subpath of an existing site** — the hard case (see open questions) | **Subdirectory of a WordPress site** — the self-hosted, plugin-stack case |
| **pdpd surfaces it stresses** | High-volume catalog ops, bulk PDP generation, variant-aware copy, rich media, product structured data | The B2B/mid-market ICP the ADR names for BigCommerce; PDPs for non-shippable products, where "product description" is a sales page | WordPress theme + SEO plugin variance, self-hosted unpredictability, the messiest write-back path |
| **Why it earns its place** | The default merchant profile — the case pdpd must be excellent at | Proves pdpd works where a "PDP" isn't a physical product page | Proves pdpd survives the platform we can't control |

Taken together they should cover the three catalog realities pdpd claims to handle: **variant-heavy
physical**, **service/digital**, and **mixed**. Where a needed test case doesn't exist in any of
them, the answer is to **build it into the right site**, not to fake it in a fixture file.

## Recommendations — proposed, not accepted

> **Status: proposed (Claude, 2026-07-13).** Raised while checking the reasoning behind putting
> Wolfpack AI Coaching on BigCommerce. **Update 2026-07-15: Recommendation 1 (subdomain) is
> ACCEPTED by Ry** — it still deserves an [ADR](../decisions/). Recommendation 2 (deepen the
> catalog) remains a proposal.

**On why AI Coaching sits on BigCommerce at all.** The original rationale was "BigCommerce excels
at B2B, and AI enablement sells to businesses." That rationale **does not hold**, for two reasons:
BigCommerce's celebrated B2B feature set is **B2B Edition, which is Enterprise-plan only**
(~$1,500/mo base, custom-quoted — Shopify's equivalent, Plus B2B, is ~$2,300/mo); and those
features model **wholesale procurement** — reordering physical SKUs on net terms against a
negotiated price list, with an approval chain — not a consultative, high-ticket service sale.
"B2B" in vendor language means wholesale, not "my customers are businesses."

The assignment still stands, on a **different** rationale: [ADR 0001](../decisions/0001-v1-platform-support.md)
commits pdpd to a BigCommerce adapter, so *one* of the three businesses has to be the BigCommerce
store regardless — and AI Coaching is the only one of the three that would ever exercise anything
BigCommerce-specific (customer groups and price lists, which *are* on standard plans, for tiered or
negotiated pricing). The other two are pure DTC and would use nothing BigCommerce has that the
other platforms don't.

### 1. Serve the BigCommerce site from a **subdomain**, not a subpath

Move Wolfpack AI Coaching from `wolfstrategyllc.com/aicoaching/` to something like
**`aicoaching.wolfstrategyllc.com`**.

A BigCommerce storefront at a **subpath of an existing site is not a normal BigCommerce build** —
BigCommerce serves from its own domain, so a subpath means a headless build or a reverse proxy,
and both materially change how pdpd reads and writes those PDPs. A **subdomain** BigCommerce points
at natively with a CNAME. Same brand adjacency, none of the architecture.

This is the largest technical risk in the current test-site plan and it costs nothing to eliminate.
It is the answer to the open question below — if Ry accepts it, that question closes.

### 2. Build the BigCommerce catalog **deep on purpose**

Whichever business sits on BigCommerce becomes the **only fixture that adapter is ever developed
against** — and a coaching store is the thinnest catalog and lowest-traffic site of the three.
A handful of packages, high ticket, few conversions. Left as-is, the BigCommerce adapter gets
validated against a store that cannot exercise **bulk PDP generation, variant-aware copy,
catalog-scale ingestion, or A/B measurement** (a dozen high-ticket conversions will never reach
statistical significance). The least-familiar adapter would get the weakest fixture — backwards.

The fix is the "features on demand" principle above, applied deliberately: **productize the
offering into a real catalog** — packages × tiers × industry verticals × seat counts × delivery
formats (workshop, async, retainer) × digital assets (prompt libraries, templates, courses). That
is a few hundred SKUs with genuine variant structure, and it is better business anyway.

## Rules of engagement — these are live businesses

Because all three take real orders, pdpd's testing against them is **constrained**, and those
constraints are themselves a useful forcing function: **a tool safe enough to run against our own
revenue is a tool safe enough to sell.** If a rail below is annoying to work within, that is
usually a missing pdpd feature, not a reason to relax the rail.

- **No destructive write goes out unreviewed.** Bulk write-back to a live catalog is gated on a
  human look at the diff. pdpd needs this capability anyway — dogfooding it here is the point.
- **Backup before the write, always.** A restorable snapshot of the affected PDPs must exist
  before a bulk operation. Same requirement pdpd will make of its customers.
- **Version control is not optional.** Every pdpd-authored change to a live PDP is recorded and
  revertible. These sites are where that claim gets proven.
- **Experiments must not cost real money.** A/B tests and PDP rewrites on a transacting store can
  suppress real conversions. Blast radius gets bounded — a slice of the catalog, not all of it.
- **Never test raw destructive paths in production.** Anything that could delete, unpublish, or
  corrupt a catalog gets exercised against a **platform-provided dev/sandbox store** (Shopify
  development store, BigCommerce sandbox, a local/staging WordPress) *before* it ever points at
  one of these three. The three live sites are the **integration** target, not the crash-test
  target.
- **Real customer data stays out of pdpd's logs and prompts.** Orders and customers are not
  pdpd's business — it works on product content. Ingestion touches the catalog, not the buyers.

## Not to be confused with the "test instance"

Two different things share the word *test*, and conflating them will cause a bad day:

| | What it is |
|---|---|
| **Test sites** (this document) | Three **external e-commerce stores** pdpd connects to. They are the *subject* of testing. |
| [**Test instance**](../spec/07-test-instance.md) | A **factory-fresh copy of pdpd itself**, running beside Ry's production pdpd with its own data directory and port. It is the *tool* doing the testing. |

The safe combination for anything risky is **the test instance of pdpd, pointed at a
platform sandbox store** — not the production instance pointed at a live site.

## Where this connects to the rest of the docs

| Document | Relationship |
|---|---|
| [`decisions/0001-v1-platform-support.md`](../decisions/0001-v1-platform-support.md) | Decides the three platforms. This document is the practical consequence: one test store per platform chosen. |
| [`spec/04-platform-adapters.md`](../spec/04-platform-adapters.md) | Each site is the reference store its adapter is developed and verified against. |
| [`spec/09-testing-strategy.md`](../spec/09-testing-strategy.md) | Should name these sites as the live integration targets and define what may *never* run against them. |
| [`spec/07-test-instance.md`](../spec/07-test-instance.md) | The isolated pdpd profile — the safe thing to point at a store. See above. |
| `01–03` in this folder | The comprehensive per-site build plans. Not yet written; they cite this document. |

## Open questions

> **✅ Resolved by Ry, 2026-07-15** (on the [Open-Questions Backlog](https://app.notion.com/p/39ec70e5c7b48110a326eb2c5122021c)
> Notion task). Ry's ruling: these are **already answered or not relevant to the pdpd build** —
> they are operational details of running his three businesses, not decisions the adapters/spec
> depend on. Recorded here so the repo matches; if any needs a written answer, it will be captured
> in the relevant per-site build plan.

- [x] **How does BigCommerce serve `wolfstrategyllc.com/aicoaching/`?** — **Resolved:** adopt the
      proposed **move to a subdomain** (see
      [Recommendation 1](#1-serve-the-bigcommerce-site-from-a-subdomain-not-a-subpath)), which
      eliminates the headless/reverse-proxy risk before the BigCommerce adapter is designed. The
      only test-storefront item that was a genuine *build* decision — and it's now made.
- [x] **What does PackBowl actually sell?** — Operational; not build-relevant. Settled by Ry
      outside the repo; the per-site build plan (`01-packbowl.md`) will state the catalog.
- [x] **What does Music Life Store actually sell?** — Operational; not build-relevant. Same:
      captured in `03-music-life-store.md` when written.
- [x] **`ryanmusiclife.com/store/` serving** (WordPress subdirectory vs. WooCommerce shop-page
      path) — Operational; the WooCommerce adapter reads via the REST API regardless of the URL
      shape. Not a blocker.
- [x] **Build order and timeline.** — Not relevant to the build itself (Shopify remains the
      natural first adapter); sequencing is Ry's operational call.
- [x] **Sandbox counterparts.** — Operational provisioning, not a spec decision; the rules of
      engagement already require a platform sandbox before any destructive path.
- [x] **Who operates the stores?** — Operational; outside pdpd's scope (pdpd works on product
      content, not orders/support/fulfillment).
- [x] **Does the client-facing pdpd product ever see these?** — Deferred as a go-to-market/demo
      decision, not a build one.
