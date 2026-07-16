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

## Rules

- **Append-only.** A decision that turns out to be wrong is never edited or deleted — it is
  **superseded** by a new ADR that says so, and the old one's status changes to point at its
  replacement. The record of having been wrong is the value.
- **A decision isn't real until it's here.** Discussion lives in the planning and spec docs;
  the choice that got made, and what it cost, lives in an ADR. If you cannot find it here,
  it was not decided — it was merely discussed.
- **Write the "makes harder to change later" line honestly.** It is the line future-you will
  actually need.
