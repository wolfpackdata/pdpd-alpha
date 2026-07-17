# 0007 — v1.0.0 ships Shopify + BigCommerce; WooCommerce lands in a later build

| | |
|---|---|
| **Status** | **accepted** — amends the *shipping order* under [0001](0001-v1-platform-support.md); 0001 itself stands |
| **Date** | 2026-07-16 |
| **Deciders** | Ry |
| **Source** | [summary 06, A4](../pre-planning/summaries/06-build1-gating-rulings.md) |

## Context

[ADR 0001](0001-v1-platform-support.md) decided pdpd's v1 platform *support set*: Shopify,
WooCommerce, and BigCommerce, with Adobe Commerce deferred — and made the plugin
architecture (normalized schema + per-platform adapters) a binding requirement precisely so
that platform questions stay cheap.

What 0001 did not decide is the *shipping order* within that set. Three adapters is three
integrations to build, verify against a live store, and support simultaneously — and the
release gate (summary 06 A5) is Ry running the full loop against real test stores. Testing
three platforms' full loops at once dilutes the attention each gets at exactly the moment
the write-back safety story is being proven.

## Decision

**v1.0.0 ships with the Shopify and BigCommerce adapters. WooCommerce is added in a future
build, after testing with Shopify and BigCommerce is done.** Ry: *"build1/v1.0.0 ships with
Shopify and BigCommerce. Woo will be added on a future build after testing with Shopify &
BigCommerce is done."*

This re-stages shipping only. In the product sense, WooCommerce remains a v1-supported
platform per 0001: the adapter **interface** ships in v1.0.0 (it is what the two live
adapters implement), the normalized data model carries nothing Shopify- or
BigCommerce-specific, and the WooCommerce adapter's shape is specced now in
[`spec/04-platform-adapters.md`](../spec/04-platform-adapters.md) — only its implementation
waits.

## Alternatives considered

| Option | Why not |
|---|---|
| Ship all three in v1.0.0 (0001's implicit reading) | Triples the live-store verification surface during the release where the safety claims are first proven; WooCommerce is also the highest-variance adapter (self-hosted, plugin stacks), i.e. the worst one to debug concurrently with two others. |
| Shopify only, add BigCommerce later too | BigCommerce is architecturally close to Shopify (0001), so it is the cheapest second adapter — and shipping two platforms is what actually proves the adapter interface. One platform proves nothing about the plugin claim. |
| WooCommerce second, BigCommerce third | Inverts the cost order: Woo's self-hosted variance makes it the most expensive verification target, and BigCommerce's ICP density (0001) makes it the more valuable early market. |

## Consequences

**What this buys us.** A v1.0.0 test-and-verify surface of two API-similar platforms; the
adapter interface still gets proven by a second implementation; WooCommerce merchants are
deferred, not redesigned for.

**What it costs us.** The WooCommerce slice of the addressable market (large — ~4.5M stores
per 0001) waits a build, and the messiest write-back path gets its lessons later rather than
earlier.

**What it makes harder to change later.** Nothing structural — this is the adapter pattern
doing its job. The one discipline to hold: nothing in v1.0.0 may quietly assume
two-platforms-forever (enum exhaustiveness, UI copy, onboarding branching).

## Revisit when

Shopify + BigCommerce testing completes (the stated trigger — the WooCommerce build then
starts); or WooCommerce-specific demand grows loud enough to justify pulling it forward
before that testing is done.
