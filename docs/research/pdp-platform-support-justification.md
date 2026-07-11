# PDP App — v1 Platform Support Justification

**Document purpose:** Justify the decision to support Shopify, WooCommerce, and BigCommerce in v1, and to defer Magento/Adobe Commerce.
**Date:** July 2026
**Status:** Decision — Shopify + WooCommerce + BigCommerce in v1; Magento deferred.

---

## 1. Market Landscape (as of mid-2026)

Market share by *store count* and by *GMV* tell nearly opposite stories. Both matter: store count drives self-serve distribution; GMV concentration signals merchants with budget and catalog complexity.

| Platform | Share of stores | Annual GMV (approx) | Active stores (approx) |
|---|---|---|---|
| Shopify | ~26% | ~$300–378B | 4.8–5.6M |
| WooCommerce | ~20–33%* | ~$30–35B | 4.4–4.5M |
| Adobe Commerce / Magento | ~1–3% | ~$155B+ (est.) | ~113K |
| BigCommerce | <1% | ~$25–30B | ~50K (est.) |
| Wix Stores | ~11% | Small (micro-merchants) | ~1M+ |
| Salesforce Commerce Cloud | <0.1% | Very high per store | ~5.5K |
| Custom/proprietary | Small by count | Largest GMV pool (top US retailers) | N/A |

\* WooCommerce range varies by measurement methodology (BuiltWith vs. StoreLeads vs. W3Techs).

**Key data points:**
- Shopify: $378.4B GMV in 2025; >14% of US ecommerce by GMV; 5.6M+ active stores as of 2026. Sources: Shopify SEC filings (FY2025 10-K, Q1 2026 10-Q) via industry analysis.
- WooCommerce: est. $30–35B annual GMV; average pulled down by large volume of small/part-time stores.
- Magento/Adobe Commerce: est. $155B+ annual GMV, concentrated in large enterprise implementations; ~113K stores but ~9% of the top 1M sites by traffic.
- BigCommerce: ~$25–30B GMV (2024); mid-market/enterprise skew drives high GMV per store despite small store count.
- Custom/proprietary: nearly half of the largest US ecommerce sites run custom platforms (Amazon, Walmart, Apple, Costco, etc.) — the largest GMV pool, but not an addressable integration target for a PDP tool.

---

## 2. v1 Platform Decisions

### Shopify — Core platform (v1)
- Largest addressable base: ~5M+ active stores, dominant in North America.
- Highest GMV among SaaS platforms; strong presence among high-traffic merchants (~29% of top 1M sites).
- Unified, well-documented API; app store provides self-serve distribution and billing rails.

### WooCommerce — Core platform (v1)
- Comparable store count to Shopify (~4.5M); dominant in Europe and cost-sensitive markets.
- Together with Shopify, covers the majority of identifiable ecommerce stores globally (~10M stores combined).
- Open-source/WordPress ecosystem; plugin distribution model complements Shopify app store channel.

### BigCommerce — Included in v1
- Small store count (~50K) but **strong ICP fit**: mid-market and B2B merchants with large catalogs, real marketing budgets, and enough SKUs that continuous PDP monitoring is a genuine pain point rather than a nice-to-have.
- Clean, modern REST/GraphQL API — architecturally similar to Shopify, so incremental integration cost is low when built on a platform-adapter pattern.
- App marketplace is far less saturated than Shopify's → easier distribution and visibility.
- Higher GMV per store than WooCommerce despite ~1% of its store count.

### Magento / Adobe Commerce — Deferred (not in v1)
Attractive merchant profile on paper (huge catalogs, enterprise budgets, ~$155B GMV), but integration and go-to-market realities argue for deferral:
- Self-hosted installs with widely varying versions and customized cores → high integration variance and support burden.
- No unified auth/billing rails equivalent to the Shopify/BigCommerce app store model.
- Sales cycles run through agencies and procurement, not self-serve installs — a different go-to-market motion, not just another connector.
- Risk: could quietly consume a disproportionate share of the roadmap for a single-digit percentage of the addressable market.

**Trigger to revisit:** a paying enterprise customer (e.g., $50M+ GMV Adobe Commerce brand) requests it. Build as a paid enterprise integration at that point, not a marketplace app.

---

## 3. Architectural Requirement

Regardless of platform mix, the data model must treat the platform as a plugin from day one:
- **Normalized product/PDP schema** independent of any single platform's object model.
- **Per-platform adapters** handling auth, ingestion, and write-back.

This keeps the Magento decision (and any future platform — Wix, Squarespace, Salesforce Commerce Cloud) reversible at low cost.

---

## 4. Summary

| Decision | Rationale |
|---|---|
| Shopify (v1) | Largest base, highest SaaS GMV, best distribution rails |
| WooCommerce (v1) | Comparable store count, European/global coverage, complements Shopify channel |
| BigCommerce (v1) | Best ICP density per store, low incremental integration cost, unsaturated marketplace |
| Magento (deferred) | High integration variance, enterprise GTM mismatch, revisit on paid demand |

Combined v1 coverage: ~10M+ stores across the two largest self-serve ecosystems, plus a high-value mid-market/B2B niche via BigCommerce.
