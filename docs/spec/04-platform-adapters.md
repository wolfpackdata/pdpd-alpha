# Platform Adapters

> **Status:** placeholder — not yet written.
> **Built from:** the settled pre-planning-summary-docs in [`docs/pre-planning/summaries/`](../pre-planning/summaries/).
> **Blocked on:** the first Loom transcripts and their summaries.

## Purpose

The per-platform plugin layer: auth, ingestion, and write-back. The architecture treats the platform as a plugin from day one — this document is what makes that promise real.

## To cover

- [ ] The adapter interface every platform must implement
- [ ] Shopify adapter — auth, API surface, app-store constraints
- [ ] WooCommerce adapter — WordPress plugin model, self-hosted variance
- [ ] BigCommerce adapter — REST/GraphQL, marketplace constraints
- [ ] Repo-based ingestion for headless and custom storefronts: read, edit, commit
- [ ] Write-back safety: conflict detection, two-way sync, rollback
- [ ] What a future adapter (Adobe Commerce, Wix, Salesforce) would have to satisfy

## Open questions

- [ ] _(none recorded yet)_
