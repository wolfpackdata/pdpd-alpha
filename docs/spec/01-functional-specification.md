# Functional Specification

> **Status:** placeholder — not yet written.
> **Built from:** the settled pre-planning-summary-docs in [`docs/pre-planning/summaries/`](../pre-planning/summaries/).
> **Blocked on:** the first Loom transcripts and their summaries.

## Purpose

Precisely what the application does, behavior by behavior — the contract a developer or an agent builds against. Written so that a disagreement about intended behavior can be settled by reading this file.

## To cover

- [ ] Each capability specified as behavior: trigger, inputs, system response, failure modes
- [ ] Natural-language operation surface — what a merchant can ask for, and what happens
- [ ] Review-before-apply: how proposed changes are presented, approved, and applied
- [ ] Bulk and long-running operations across catalogs of up to millions of PDPs
- [ ] Version control and rollback semantics for catalog changes
- [ ] A/B testing: variant definition, traffic split, result attribution
- [ ] Error, conflict, and partial-failure behavior
- [ ] The mobile view, behavior by behavior — returning login only (no mobile onboarding); reporting viewer over the tier's tracked-SKU population (summary 01 R8); admin-only team-settings edit; PDP file-browser (live version → new tab, past versions → in-app, view-only); background jobs + activity log; revert of one PDP or an entire batch run — the **only** mobile write ([summary 03](../pre-planning/summaries/03-mobile-build-1-scope.md), [ADR 0005](../decisions/0005-mobile-support.md))
- [ ] Mobile-width PDP preview in the desktop editor — the mobile-layout QA mechanism (preview-only, human judgment; no automated visual check in v1)
- [ ] Store-specific context memory, two layers ([summary 04](../pre-planning/summaries/04-store-context-memory.md)): admin store-level context (admin settings, injected into **every** AI surface) and store-user-level context (per user + store, persists across sessions, injected into that user's chat/editing sessions only); **admin wins** on conflict; each a single free-text field capped at **2,000 characters**; pdpd **reminds the user when a non-blank store-user-level context exists**; no account-wide context in v1

## Open questions

- [ ] _(none recorded yet)_
