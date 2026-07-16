# Security & Compliance

> **Status:** placeholder — not yet written.
> **Built from:** the settled pre-planning-summary-docs in [`docs/pre-planning/summaries/`](../pre-planning/summaries/).
> **Blocked on:** the first Loom transcripts and their summaries.

## Purpose

pdpd holds write credentials to live storefronts. That is the entire security story in one sentence, and it sets the bar for everything below.

## To cover

- [ ] Credential and token storage for merchant platform connections
- [ ] Tenancy isolation — one merchant's catalog can never reach another's
- [ ] Least-privilege scopes requested per platform
- [ ] Audit log: who changed which page, when, and via which prompt
- [ ] Data retention and deletion on disconnect
- [ ] Compliance obligations per marketplace (Shopify app review, and equivalents)
- [ ] Permission split on AI settings ([summary 04](../pre-planning/summaries/04-store-context-memory.md)): **all AI settings in admin settings — including the admin store-level context — are admin-only**; the store-user-level context is the deliberate exception (any user edits their own, in their own session)

## Open questions

- [ ] _(none recorded yet)_
