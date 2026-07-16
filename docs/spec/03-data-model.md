# Data Model

> **Status:** placeholder — not yet written.
> **Built from:** the settled pre-planning-summary-docs in [`docs/pre-planning/summaries/`](../pre-planning/summaries/).
> **Blocked on:** the first Loom transcripts and their summaries.

## Purpose

The normalized product/PDP schema — deliberately independent of any single platform's object model, so that platform support stays a plugin decision rather than an architectural one.

## To cover

- [ ] Normalized PDP entity and its fields
- [ ] Catalog, collection, and category modeling
- [ ] Design-system / CSS representation extracted from the merchant's site
- [ ] Version history and diff storage at a scale of millions of pages
- [ ] Experiment, variant, and measurement entities
- [ ] Mapping tables per platform — what is lossy, and what we do about it
- [ ] Context-memory entities ([summary 04](../pre-planning/summaries/04-store-context-memory.md)): admin store-level context (one per store) and store-user-level context (one per user + store, persistent), each a single capped free-text field

## Open questions

- [ ] _(none recorded yet)_
