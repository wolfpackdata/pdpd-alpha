# Decisions (ADRs)

Architecture Decision Records. One file per decision, numbered sequentially, using
[`TEMPLATE.md`](TEMPLATE.md).

| ADR | Decision | Status |
|---|---|---|
| [0001](0001-v1-platform-support.md) | v1 supports Shopify, WooCommerce, BigCommerce; Adobe Commerce deferred | accepted |
| [0002](0002-version-control-storage.md) | Version control: GitHub-like semantics on Postgres, not a repo per store | accepted |
| [0003](0003-external-source-group-rules-and-field-access.md) | External sources: dynamic group rules, user-designated field access, heuristics-first relevance | accepted |
| [0004](0004-external-source-ingestion-and-legal-posture.md) | External-source ingestion: buy-not-build stack, single attested URL, no crawling | accepted |
| [0005](0005-mobile-support.md) | Mobile: dedicated viewer-and-revert PWA-lite web view; no phone editing; tablets deferred | accepted |
| [0006](0006-azure-as-the-cloud.md) | Azure is the cloud; Claude on Azure AI Foundry, Anthropic-API-from-Azure fallback | accepted |
| [0007](0007-v1-platform-staging.md) | v1.0.0 ships Shopify + BigCommerce; WooCommerce in a later build (amends 0001's shipping order) | accepted |
| [0008](0008-bigcommerce-test-site-subdomain.md) | BigCommerce test site serves from a subdomain, not a subpath | accepted |
| [0009](0009-v1-application-stack.md) | v1.0.0 stack: Python/FastAPI + Postgres (queue included) + React; blobs in object storage | accepted |
| [0010](0010-pre-buy-credit-lifts-the-cap-window.md) | A credit pre-buy lifts the cap window it was bought in, so the pre-buy door delivers the run it promises | proposed |
| [0011](0011-the-shopify-app-installs-the-backend-calls.md) | The Shopify app owns install/OAuth/webhooks and the merchant installs it *during* onboarding; the backend makes every Admin API call | accepted |
| [0012](0012-shopify-native-billing.md) | Shopify-sourced merchants bill through Shopify's native Billing API; Stripe stays the direct-signup rail (supersedes ADR 0009's Billing row) | accepted |
| [0013](0013-paid-first-and-write-at-install.md) | The paid tier is built and exercised first; `write_products` is granted in the Shopify install consent, so free-tier read-only becomes an entitlement guarantee (supersedes the two-stage connection for Shopify) | accepted |

## Rules

- **Append-only.** A decision that turns out to be wrong is never edited or deleted — it is
  **superseded** by a new ADR that says so, and the old one's status changes to point at its
  replacement. The record of having been wrong is the value.
- **A decision isn't real until it's here.** Discussion lives in the planning and spec docs;
  the choice that got made, and what it cost, lives in an ADR. If you cannot find it here,
  it was not decided — it was merely discussed.
- **Write the "makes harder to change later" line honestly.** It is the line future-you will
  actually need.
