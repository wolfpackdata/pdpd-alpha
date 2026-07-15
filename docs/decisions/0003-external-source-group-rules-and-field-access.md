# 0003 — External sources: dynamic group rules, user-designated field access, heuristics-first relevance

| | |
|---|---|
| **Status** | **accepted** |
| **Date** | 2026-07-15 |
| **Deciders** | Ry |
| **Source** | [`../research/external-source-group-rules-and-field-access.md`](../research/external-source-group-rules-and-field-access.md) · [summary 02 §4.3 / §4.7 / §6](../pre-planning/summaries/02-external-source-context.md) |

## Context

The external-source-context feature lets a merchant bind a manufacturer source (URL /
spreadsheet / PDF) to a PDP's fields, then **apply that source across a group** of products —
Ry's explicit research ask: *"somehow, which I don't know, and I need Claude's help
researching."* `[08:01]` Three things had to be settled before the feature can be specced across
Shopify, WooCommerce, and BigCommerce:

1. **How the group is defined and re-evaluated** as the catalog grows.
2. **Which store fields pdpd may read** to power field-binding and relevance — and whether it
   auto-reads them or the user designates them.
3. **How relevance is judged at group scale** without a model call on every page.

Platform capability is uneven: only Shopify has a native server-side dynamic-group object (smart
collections); WooCommerce and BigCommerce have no saved dynamic product set. Metafield/custom-field
access differs per platform and has real gaps (WooCommerce `_`-prefixed protected meta; BigCommerce
other-apps' private metafields behind `permission_set`).

## Decision

**1 — The group apply is a platform-neutral dynamic rule that pdpd owns.** pdpd stores the rule
as its own predicate (brand / vendor, tag, title/URL contains, product type, identifier) plus a
per-platform resolver, and **re-evaluates it against each platform's filter API** rather than
leaning on any native grouping. Future matching products auto-inherit the source. This is
necessary because two of the three platforms have no server-side dynamic set.

**2 — pdpd reads only the fields the user designates; by default it reads no metafields.** Ry:
*"only read metafields the user has provided as crucial to description, SEO description, or media.
By default we read no metafields."* pdpd *can* auto-**discover** a store's metafields/custom
fields to **offer** them in a field-mapping picker, but it **reads and uses only what the user
maps** — the same no-defaults, explicit-mapping principle ruled for the core product's write
targets ([ADR-adjacent, Q15/R7](../pre-planning/summaries/01-vision-and-core-concept.md#46-publishing--the-hard-constraints)).
The WooCommerce protected-meta and BigCommerce cross-app gaps therefore only matter for a field
the user actually designated, with a narrow manual/whitelist fallback for those cases.

**3 — Relevance is a heuristics-first cascade with a cached verdict.** Stage 0: normalized
**identifier match** (MPN / UPC / GTIN / SKU) short-circuits to accept. Stage 1: cheap lexical
overlap (high-specificity model tokens, brand + model, attribute/fitment intersection). Stage 2:
a model call **only** for the ambiguous middle, fed the already-computed features — and when the
judge is uncertain it **flags to a needs-review queue** rather than silently skipping
([Q7](../pre-planning/summaries/02-external-source-context.md#7-ai-behavior--guardrails)). The
verdict is **cached** on `(source content_hash, product content_hash)` so a growing catalog never
re-judges unchanged pairs. This mirrors the core product's heuristics-first preservation judge.

## Alternatives considered

| Option | Why not |
|---|---|
| Lean on each platform's native grouping (e.g. Shopify smart collections) | Only Shopify has server-side dynamic membership; WooCommerce and BigCommerce don't. A cross-platform feature can't be built on a capability two of three platforms lack. |
| Auto-read all discoverable metafields into the comparison | Reversed by Ry: default is **no** metafields. Reading everything is noisy, risks pulling irrelevant/other-apps' data, and contradicts the explicit-mapping principle. Discovery populates the picker; the user selects. |
| Model-call relevance judge on every candidate page | Unaffordable at catalog scale and unnecessary — an identifier or brand+model match resolves the overwhelming majority for free. The model is the exception, not the rule. |

## Consequences

**What this buys us.** One rule model that works identically across all three platforms; a
field-access policy that is safe-by-default and consistent with the core product; and a relevance
judge whose cost stays near zero as the catalog grows.

**What it costs us.** pdpd owns rule storage and re-evaluation (including keeping membership fresh
via webhooks) rather than delegating to the platform. The manual fallback for protected/cross-app
metafields is extra UI for the narrow cases.

**What it makes harder to change later.** The platform-neutral predicate + resolver shape and the
verdict-cache key are the seams; if a future platform needs a fundamentally different membership
model, or if "no metafields by default" turns out to frustrate real merchants, those are the
things to reopen. The no-defaults reading policy is deliberately conservative and easy to loosen,
hard to tighten after the fact.

## Revisit when

Store-storefront verification (below) contradicts a capability assumption, or a fourth platform
is added whose grouping/field model doesn't fit the predicate+resolver shape. **Build-time
verification still required** (from the research doc §7): Shopify metafield read scopes on the
pinned API version; the WooCommerce protected-meta path for a user-designated field; BigCommerce
custom-field vs metafield visibility; dynamic re-query fidelity including newly-added products;
and webhook coverage sufficient to keep the rule cache fresh.
