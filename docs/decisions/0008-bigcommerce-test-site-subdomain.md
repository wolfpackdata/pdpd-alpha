# 0008 — The BigCommerce test site moves to a subdomain, not a subpath

| | |
|---|---|
| **Status** | **accepted** |
| **Date** | 2026-07-15 (accepted by Ry) · recorded 2026-07-16 |
| **Deciders** | Ry |
| **Source** | [test-sites overview, Recommendation 1](../test-sites/00-overview.md#1-serve-the-bigcommerce-site-from-a-subdomain-not-a-subpath) |

> **Scope note.** Per the A3 ruling (summary 06), the per-site test-site build plans are out
> of the doc-batch scope and test-site material is pre-planning context. This ADR is
> recorded anyway because the decision was made and the
> [test-sites overview](../test-sites/00-overview.md) explicitly said it *"still deserves an
> ADR"* — and because it removes a technical-risk assumption the BigCommerce **adapter**
> design would otherwise have to carry.

## Context

Wolfpack AI Coaching — the storefront Ry operates as the BigCommerce fixture — was addressed
at a **subpath** of an existing site (`wolfstrategyllc.com/aicoaching/`). A BigCommerce
storefront at a subpath is not a normal BigCommerce build: BigCommerce serves storefronts
from their own domain, so a subpath forces either a **headless build** or a **reverse
proxy**, and both materially change how PDPs are served, read, and verified — including the
public-page reads pdpd's containment check depends on. That would have made pdpd's only
BigCommerce fixture an architectural outlier of the exact platform it exists to represent.

## Decision

**Serve the BigCommerce test site from a subdomain** (e.g.
`aicoaching.wolfstrategyllc.com`), which BigCommerce points at natively with a CNAME. Same
brand adjacency, none of the headless/proxy architecture. Accepted by Ry 2026-07-15.

## Alternatives considered

| Option | Why not |
|---|---|
| Keep the subpath via reverse proxy | Adds a proxy layer between pdpd's public-page reads and the storefront — noise injected into exactly the verification path (containment, read-back) that has to be trustworthy. |
| Keep the subpath via a headless build | The most work, and it turns the reference store into a headless storefront — which pdpd v1.0.0 deliberately *refuses to verify* ("we can't verify this page"). The fixture would sit outside its own product's happy path. |
| Move the store to its own apex domain | Works, but costs brand adjacency for no technical gain over a subdomain. |

## Consequences

**What this buys us.** The BigCommerce adapter gets developed against a *representative*
BigCommerce storefront; the largest technical risk in the test-site plan is eliminated
before the adapter is designed; zero build cost.

**What it costs us.** A DNS/URL migration for the live coaching store (redirects, any
existing links) — operational, one-time, outside pdpd's scope.

**What it makes harder to change later.** Nothing. This is a fixture-hosting decision;
the adapter neither knows nor cares which subdomain serves the store.

## Revisit when

The coaching business itself needs a different hosting shape — in which case a *second*,
representative BigCommerce store becomes the adapter fixture rather than bending the adapter
to a non-representative one.
