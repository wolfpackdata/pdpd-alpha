# Applying a source across a group — catalog field access & dynamic rules (Shopify · WooCommerce · BigCommerce)

| | |
|---|---|
| **Question** | [Q3](../pre-planning/summaries/02-external-source-context.md#13-open-questions--contradictions) — Ry's explicit research ask, scoped in R1: *"somehow, which I don't know, and I need Claude's help researching"* `[08:01]`. How a source linked on one PDP fans out across a **dynamic group**, what fields we can read, and how the rule is stored. |
| **Feeds** | Summary 02 [§4.3](../pre-planning/summaries/02-external-source-context.md#43-connect-a-field-to-an-external-source) (connect-field-to-source) and [§4.7](../pre-planning/summaries/02-external-source-context.md#47-apply-a-source-to-a-group--the-dynamic-rule) (the dynamic rule). |
| **Companion** | [`external-source-ingestion-feasibility-and-legality.md`](external-source-ingestion-feasibility-and-legality.md) — *how we read the sources themselves*. This doc is *what the store lets us read and how we group*. |
| **Status** | **Research.** External-API facts, current as of the versions noted; not transcript-derived. Platform-behavior claims flagged **must be verified on the test storefronts** ([§7](#7-what-must-be-verified-on-the-test-storefronts)). Graduated → [ADR 0003](../decisions/0003-external-source-group-rules-and-field-access.md). |
| **Written** | 2026-07-14 |

> R1 rulings this doc builds on: the group apply is a **dynamic rule** (future matching products
> auto-inherit), pdpd reads **any API-visible field including metafields/tags**, and relevance is
> **heuristics-first** (mostly a `brand`/`model` match) to spare NL/LLM calls. Two things stay open
> and this doc answers them: **can we auto-populate all detected metafields, or must the user
> hand-bind `namespace:key`?** ([§2](#2-the-crux--auto-populate-detected-metafields-vs-manual-namespacekey)) and
> **what the relevance judge does at group scale** ([§6](#6-heuristics-first-relevance)).

> **⚠️ [REFINED — Ry, 2026-07-15] Auto-*populate* is not the default; auto-*discover* is.** This doc
> concluded metafield **auto-population** should be the default UX. Ry's ruling sharpens that: **"by
> default we read no metafields; only read metafields the user has provided as crucial to
> description, SEO description, or media."** So the capability findings below stand — pdpd *can*
> enumerate metafields on all three platforms — but the **policy** is now: **discovery only *offers*
> the fields in a mapping picker; pdpd reads and uses only the metafields the user explicitly
> designates. Default: none.** Read every "auto-populate is the default" statement below as
> "**auto-discover** to populate the picker; the user selects." The WooCommerce protected-meta and
> BigCommerce cross-app gaps ([§2](#2-the-crux--auto-populate-detected-metafields-vs-manual-namespacekey),
> [§7](#7-what-must-be-verified-on-the-test-storefronts)) therefore only matter for a metafield the
> user *has* designated. Same no-defaults principle as the core product's field-mapping
> ([Q15/R7](../pre-planning/summaries/01-vision-and-core-concept.md#46-publishing--the-hard-constraints)).

---

## The summary, before the detail

Three findings decide the design:

1. **We can auto-detect metafields on all three platforms for the common case** — so the default UX is *pdpd shows you the fields it found*, not *type your namespace:key*. Only two narrow gaps force a manual escape hatch: **WooCommerce protected (`_`-prefixed) meta** and **BigCommerce other-apps' private metafields**. ([§2](#2-the-crux--auto-populate-detected-metafields-vs-manual-namespacekey))

2. **Only Shopify has a native server-side "dynamic group" object** (smart/automated collections). WooCommerce and BigCommerce have no saved dynamic product set — you filter by query and re-run it. So for a **cross-platform** feature, pdpd must **own the rule** itself and re-evaluate against each platform's filter API, rather than lean on any native grouping. ([§4](#4-group-selection--which-mechanisms-are-dynamic), [§5](#5-recommended-rule-storage-model))

3. **The strongest relevance signal is nearly free** — a normalized **identifier match** (MPN / UPC / GTIN / SKU), which all three platforms expose (native on BigCommerce, variant-level on Shopify, mixed on Woo). Identifier + brand checks resolve the overwhelming majority of "does this source belong on this page?" before any model call. ([§6](#6-heuristics-first-relevance))

**Version note.** Shopify is deprecating the REST Admin API — **build on GraphQL**. WooCommerce's
native Brands taxonomy shipped in **WC 9.6 (Dec 2024)**, Store API filtering in **9.8**; older
stores use a brand attribute or plugin. BigCommerce reflects **Catalog v3**. Anything
version-sensitive is flagged inline.

---

## 1. Per-platform comparison

| Capability | **Shopify** | **WooCommerce** | **BigCommerce** |
|---|---|---|---|
| Primary read API | Admin **GraphQL** (REST deprecated) [[Product](https://shopify.dev/docs/api/admin-graphql/latest/objects/Product)] | **WC REST v3** (`/wp-json/wc/v3/`) [[docs](https://woocommerce.github.io/woocommerce-rest-api-docs/)] | **Catalog v3** (`/v3/catalog/products`) [[List Products](https://docs.bigcommerce.com/developer/api-reference/rest/admin/catalog/products/get-products)] |
| Read all native product fields | Yes | Yes | Yes |
| **Enumerate all metafields on ONE product** (no ns/key needed) | **Yes** — `Product.metafields` connection returns all [[Product](https://shopify.dev/docs/api/admin-graphql/latest/objects/Product)] | **Partial** — `meta_data[]` returns all **non-protected** meta; `_`-prefixed hidden [[businessbloomer](https://www.businessbloomer.com/woocommerce-view-product-hidden-custom-fields-protected-meta/)] | **Yes, but scoped** — `GET …/metafields` lists all the app is permitted to see (`permission_set`) [[Metafields](https://docs.bigcommerce.com/developer/api-reference/rest/admin/catalog/products/metafields/get-product-metafields)] |
| **Enumerate store-wide metafield schema** | **Yes** — `metafieldDefinitions(ownerType: PRODUCT)` [[def](https://shopify.dev/docs/api/admin-graphql/latest/queries/metafieldDefinitions)] | No schema API; sample `meta_data` across products | **Custom fields** (fully enumerable) + **metafields** (per-app) [[Hypa](https://www.hypaapps.com/a-guide-to-product-custom-fields-vs-metafields-in-bigcommerce/)] |
| Auto-populate vs manual `ns:key` | **Auto** | **Auto for visible; manual/whitelist for protected** | **Auto for custom fields + own metafields; manual for other apps'** |
| Dynamic group by brand/vendor | `vendor`; smart-collection rule | `product_brand` (9.6+) | `brand_id` (+ native `mpn`/`upc`/`gtin`) |
| Dynamic group by tag | `tags`; smart-collection rule | `product_tag` | — (use categories/custom fields) |
| Dynamic group by collection/category | **Smart (automated) collections** = server-side dynamic rules [[Smart collections](https://help.shopify.com/en/manual/products/collections/smart-collections)] | categories — manual membership | categories — manual membership |
| Dynamic group by title/handle | Smart-collection rule on title (`equals/contains/starts/ends`) | `search=`; no saved rule | `keyword=`; no saved rule |
| **Native server-side dynamic membership** | **Yes** — smart collections (products); segments are customers-only | **No** | **No** |

---

## 2. The crux — auto-populate detected metafields vs. manual `namespace:key`

The decisive UX question, answered definitively per platform.

### Shopify — **Auto-populate. No manual binding needed.**
- **Per product:** `Product.metafields` is a connection returning **every** metafield on the
  product; the `namespace` argument is optional — omit it and all are returned
  [[Product](https://shopify.dev/docs/api/admin-graphql/latest/objects/Product)]. pdpd discovers
  ad-hoc metafields without knowing keys.
- **Store-wide:** `metafieldDefinitions(ownerType: PRODUCT)` enumerates all **defined** product
  metafields with `namespace`/`key`/`name`/`type` [[def](https://shopify.dev/docs/api/admin-graphql/latest/queries/metafieldDefinitions)].
  Caveat: **definitions only** — undefined metafields appear only on the per-product connection,
  so read both.
- **Access caveat:** an app only sees namespaces it's authorized for; `app--*` reserved and other
  apps' private namespaces may be invisible. Metafield access scoping **tightened in recent API
  versions** — pin a version and verify read scopes.

### WooCommerce — **Mostly auto, with a protected-meta gap.**
A product GET returns `meta_data: [{id,key,value}]` for all **non-protected** custom fields
[[REST](https://woocommerce.github.io/woocommerce-rest-api-docs/)]. WordPress hides **protected
meta** (`_`-prefixed) from REST by default. Woo core fields (`_sku`, `_price`, dimensions) are
protected but **surfaced as first-class properties** (`sku`, `price`…), so you still get them. The
gap is **third-party/plugin protected meta** (many ACF fields), invisible unless the store
whitelists the key (`is_protected_meta` filter) or installs a bridge like `wc-api-custom-meta`
[[businessbloomer](https://www.businessbloomer.com/woocommerce-view-product-hidden-custom-fields-protected-meta/),
[rmccue](https://journal.rmccue.io/351/the-complex-state-of-meta-in-the-wordpress-rest-api/)].
→ **pdpd:** auto-populate from `meta_data` + native properties; offer a **manual "add a hidden meta
key"** fallback, and detect the gap (ACF present but sparse `meta_data`) to prompt for it.

### BigCommerce — **Auto, but mind the two systems + per-app scoping.**
- **Custom fields** — admin-managed name/value pairs, fully enumerable via
  `GET …/custom_fields`; where merchant-entered specs usually sit
  [[Hypa](https://www.hypaapps.com/a-guide-to-product-custom-fields-vs-metafields-in-bigcommerce/)].
- **Metafields** — programmatic key/value (≤65,535 chars), enumerable via `GET …/metafields`
  without knowing key/namespace, **but each carries a `permission_set`** — an app sees its own
  `app_only` metafields plus those marked readable, **not** other apps' private ones
  [[Metafields](https://docs.bigcommerce.com/developer/api-reference/rest/admin/catalog/products/metafields/get-product-metafields)].
→ **pdpd:** auto-populate from **custom fields** (the merchant-facing spec home) + readable
metafields; treat other apps' metafields as possibly invisible.

**Bottom line:** ship **auto-populate as the default** on all three; keep a rarely-needed manual
`ns:key` / hidden-key escape hatch for Woo protected meta and BigCommerce cross-app metafields.

---

## 3. Where the comparison-gold data lives (MPN, fitment, compatibility, variants, add-ons)

| Gold field | **Shopify** | **WooCommerce** | **BigCommerce** |
|---|---|---|---|
| MPN / part number | Metafield (no native MPN); sometimes variant `sku` | `meta_data` (`_mpn`, feed plugins) or attribute | **Native `mpn`** [[Identifiers](https://support.bigcommerce.com/s/article/Product-Identifiers)] |
| UPC / GTIN / barcode | Variant **`barcode`** [[Variant](https://shopify.dev/docs/api/admin-graphql/latest/objects/ProductVariant)] | `_global_unique_id` (9.2+) or meta | **Native `upc`, `gtin`** |
| SKU | Variant **`sku`** | Product/variation `sku` | Variant/product **`sku`** |
| Brand / manufacturer | **`vendor`** | **`product_brand`** (9.6+) [[Brands 9.6](https://developer.woocommerce.com/2025/01/17/enabling-brands-update-for-woocommerce-9-6/)] | **`brand_id`** |
| Fitment / compatibility | Metafield (list/JSON) | Global **attributes** (`pa_*`) or meta | **Custom fields** / metafields |
| Required components / add-ons | Metafield or app | Attributes/meta; add-on plugins | Custom fields / product options |
| Size/color options | Variant **`selectedOptions`** | Variation **attributes** | Variant **`option_values`** |

Takeaways: **BigCommerce is friendliest** (MPN/UPC/GTIN/brand are native typed fields).
**Shopify** puts identifiers on the **variant** and manufacturer specifics in **metafields** +
product `vendor`; fitment is almost always a metafield. **WooCommerce** is most heterogeneous —
prefer global (`pa_*`) attributes and the native brand taxonomy over free-form meta.

---

## 4. Group selection — which mechanisms are dynamic

The rule was ruled **dynamic** (future matches auto-join), so what matters is which selectors give
*recomputed* membership vs. a fixed list.

- **Shopify — richest.** **Smart (automated) collections** are the native dynamic-membership
  object: up to 60 conditions, `all`/`any` logic, on `vendor`, `type`, `title`, `tag`, `price`,
  inventory, and (definition permitting) **metafield values**; operators `EQUALS`, `CONTAINS`,
  `STARTS_WITH`, `ENDS_WITH`, `GREATER/LESS_THAN`, readable/writable via GraphQL
  [[Smart collections](https://help.shopify.com/en/manual/products/collections/smart-collections),
  [Conditions](https://help.shopify.com/en/manual/products/collections/smart-collections/conditions),
  [CollectionRuleConditions](https://shopify.dev/docs/api/admin-graphql/latest/objects/CollectionRuleConditions)].
  The `products(query:)` search is also dynamic-by-re-query. **Customer segments are
  customers-only — do not model product rules on them.**
- **WooCommerce — dynamic only via re-query.** No saved server-side dynamic product set;
  membership is a filter query (`brand`, `product_cat`, `tag`, `search`, `pa_*` attributes). Native
  brand filtering needs **WC ≥ 9.6** (Store API ≥ 9.8) [[Store API 9.8](https://developer.woocommerce.com/2025/04/02/store-api-updates-coming-in-woocommerce-9-8/)];
  filtering by *custom* attributes/meta via core REST is limited [[woo #23421](https://github.com/woocommerce/woocommerce/issues/23421)].
- **BigCommerce — dynamic only via re-query.** `GET /v3/catalog/products` filters `brand_id`,
  `categories:in`, `keyword` (name/desc/SKU/brand), native `mpn`/`upc`/`sku`; no saved dynamic
  group [[List Products](https://docs.bigcommerce.com/developer/api-reference/rest/admin/catalog/products/get-products)].

**Net:** pdpd should **not** depend on Shopify smart collections as its store — it must own a
platform-neutral rule and re-evaluate per platform, optionally *projecting* onto a Shopify smart
collection when a merchant wants the group to exist natively too.

---

## 5. Recommended rule-storage model

Model the feature as a **saved predicate + a resolver**, not a materialized member list — the same
internal pattern as smart collections and dynamic segments, kept platform-neutral.

```jsonc
{
  "id": "rule_01H…",
  "store_id": "shop_123",
  "platform": "shopify | woocommerce | bigcommerce",
  "source": {
    "kind": "url | spreadsheet | pdf",
    "ref": "https://…",
    "field_map": [
      { "from": "MPN",     "to": { "type": "metafield", "ns": "mfg", "key": "mpn" } },
      { "from": "Fitment", "to": { "type": "attribute", "name": "pa_fitment" } }
    ]
  },
  "predicate": {                        // normalized, platform-agnostic
    "match": "all",                     // all | any
    "conditions": [ { "field": "vendor", "op": "equals", "value": "Yamaha" } ]
  },
  "eval": { "strategy": "on_read + scheduled + webhook", "last_evaluated_at": "…", "cursor": null },
  "exceptions": { "excluded_product_ids": [], "pinned_included_ids": [] },
  "status": "active | paused"
}
```

Principles:
1. **Store the predicate, not the members.** Membership is a query result, recomputed — new
   "Yamaha" products auto-join, exactly the ruled dynamic behavior.
2. **Normalize conditions to a small grammar** (`field, op, value` + `all/any`) and **compile per
   platform** (Shopify `products(query:)`/`CollectionRule`; Woo REST params; BigCommerce Catalog
   filters). Keep a **capability matrix** so the UI only offers operators a platform enforces
   server-side; anything unsupported (e.g. Woo title `ends_with`) is enforced client-side after a
   coarse fetch.
3. **Re-evaluation = lazy + scheduled + event-driven.** Recompute on read (cached, TTL), on a
   schedule for big catalogs (cursor/incremental), and on `product/create|update` webhooks
   (Shopify + BigCommerce emit them; Woo via webhooks/Action Scheduler). Bounds cost toward the
   repo's "millions of PDPs" target.
4. **Materialize only a cache + explicit exceptions** (`excluded`/`pinned` ids) so a human can
   hand-correct without breaking the predicate.
5. **Idempotent application + provenance:** each apply writes a **binding record** (rule_id,
   product_id, source_ref, applied_field_map, content_hash, applied_at). Re-runs diff against it —
   no thrash, clean un-apply when a product leaves the group, and a "why is this source on this
   page" answer.
6. **Optional Shopify projection:** offer to mirror the predicate into a native smart collection
   (one-directional projection of the pdpd-owned rule); never depend on it.

---

## 6. Heuristics-first relevance

Before any NL/LLM call on "does this source belong on this PDP?", run a cheap deterministic
cascade. This is the **heuristics-first** ruling, and it answers the open **judge-at-scale**
question (Q3.4): at catalog scale an LLM call per (source × page) is cost-prohibitive; deterministic
checks on native identifier fields resolve the majority, and the residue is cached.

- **Stage 0 — structural gate (free, exact):**
  - **Brand/vendor match** — source brand vs `vendor` (Shopify) / `product_brand` (Woo 9.6+) /
    `brand_id`→name (BigCommerce), normalized, with a small alias table ("Yamaha Motor" ≈
    "Yamaha"). A hard brand mismatch is a strong **reject** signal.
  - **Identifier match — the strongest signal.** Normalized exact-compare **MPN / UPC / GTIN /
    SKU** (strip separators/leading zeros, casefold). A hit is near-certain relevance and can
    **short-circuit to accept.**
- **Stage 1 — lexical overlap (cheap):** shared high-specificity **model tokens** (regex for
  `YZ450F`-style), IDF-weighted so generic words don't trigger; title/spec Jaccard; direct
  **attribute/fitment set intersection** where both sides are structured.
- **Stage 2 — decision policy:** `accept` on identifier hit, or brand+model+overlap≥threshold;
  `reject` on brand mismatch + no identifier + low overlap; **escalate to the judge (needs-review
  per [Q7](../pre-planning/summaries/02-external-source-context.md#7-ai-behavior--guardrails))**
  only for the ambiguous middle, feeding it the already-computed features so even that call is
  cheap.
- **Cache the verdict** keyed on `(source content_hash, product content_hash)` so re-evaluation as
  the catalog grows never re-judges unchanged pairs.

This is consistent with summary 01's heuristics-first judge and with the Q7 ruling that uncertainty
**flags** rather than silently skips.

---

## 7. What must be verified on the test storefronts

Empirical, not assumed — verify on the three test sites before the spec locks:

1. **Shopify metafield read scopes** — which merchant-owned vs app-reserved namespaces are
   actually readable with `read_products` on the pinned API version; confirm undefined metafields
   show on the per-product connection.
2. **WooCommerce protected-meta gap** — on a store with ACF/plugin manufacturer data, confirm what
   `meta_data` omits and that the whitelist/bridge fallback recovers it.
3. **BigCommerce metafield visibility** — confirm custom-fields enumeration and that other apps'
   private metafields are invisible (and whether the merchant's own specs live in custom fields vs
   metafields in practice).
4. **Dynamic re-query fidelity** — that a saved predicate compiled per platform returns the same
   membership a merchant would expect, including newly-added products (the dynamic guarantee).
5. **Webhook coverage** — product create/update webhooks fire and are sufficient to keep the rule
   cache fresh without full re-scans.

---

## Sources

- **Shopify:** [Product](https://shopify.dev/docs/api/admin-graphql/latest/objects/Product) · [ProductVariant](https://shopify.dev/docs/api/admin-graphql/latest/objects/ProductVariant) · [metafieldDefinitions](https://shopify.dev/docs/api/admin-graphql/latest/queries/metafieldDefinitions) · [products query](https://shopify.dev/docs/api/admin-graphql/latest/queries/products) · [Smart collections](https://help.shopify.com/en/manual/products/collections/smart-collections) · [Conditions](https://help.shopify.com/en/manual/products/collections/smart-collections/conditions) · [CollectionRuleConditions](https://shopify.dev/docs/api/admin-graphql/latest/objects/CollectionRuleConditions)
- **WooCommerce:** [REST API v3](https://woocommerce.github.io/woocommerce-rest-api-docs/) · [protected meta](https://www.businessbloomer.com/woocommerce-view-product-hidden-custom-fields-protected-meta/) · [state of meta in WP REST](https://journal.rmccue.io/351/the-complex-state-of-meta-in-the-wordpress-rest-api/) · [Brands 9.6](https://developer.woocommerce.com/2025/01/17/enabling-brands-update-for-woocommerce-9-6/) · [Store API 9.8](https://developer.woocommerce.com/2025/04/02/store-api-updates-coming-in-woocommerce-9-8/) · [filter-by-attribute #23421](https://github.com/woocommerce/woocommerce/issues/23421)
- **BigCommerce:** [List Products](https://docs.bigcommerce.com/developer/api-reference/rest/admin/catalog/products/get-products) · [List Product Metafields](https://docs.bigcommerce.com/developer/api-reference/rest/admin/catalog/products/metafields/get-product-metafields) · [Custom fields vs metafields](https://www.hypaapps.com/a-guide-to-product-custom-fields-vs-metafields-in-bigcommerce/) · [Product Identifiers](https://support.bigcommerce.com/s/article/Product-Identifiers)
