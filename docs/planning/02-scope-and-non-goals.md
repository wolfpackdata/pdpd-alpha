# Scope & Non-Goals

> **Status:** placeholder — not yet written.
> **Built from:** the settled pre-planning-summary-docs in [`docs/pre-planning/summaries/`](../pre-planning/summaries/).
> **Blocked on:** the first Loom transcripts and their summaries.

## Purpose

The fence around v1. A feature is in scope, deliberately out, or deferred — and each has a stated reason. Non-goals are as load-bearing as goals: they are what stops the roadmap from eating itself.

## To cover

- [ ] In scope for v1
- [ ] Deliberately out of scope, and why (e.g. Adobe Commerce — see decisions/0001)
- [ ] Deferred to a later version, with the trigger that would pull it forward
- [ ] Mobile hard restrictions (v1): no onboarding, no NL prompt, no batch creation, nothing publishes from a phone except revert, no desktop UI on a phone — and **no tablet support at all** (deferred to a future release); see [summary 03](../pre-planning/summaries/03-mobile-build-1-scope.md) + [ADR 0005](../decisions/0005-mobile-support.md)
- [ ] Explicit non-goals — things pdpd will not become
- [ ] Account-wide AI context: **out of v1** (store-level only); v2 candidate, trigger = v1 testing shows the store-level context memory earns it ([summary 04](../pre-planning/summaries/04-store-context-memory.md))
- [ ] A/B testing: **out of build 1 — v2, and only maybe** (confirmed by Ry 2026-07-16; [summary 05](../pre-planning/summaries/05-design-direction-rulings.md) §10)
- [ ] Light theme: **out of build 1 but a priority** for a later build — navy-dark ships first ([summary 05](../pre-planning/summaries/05-design-direction-rulings.md) §8)

## Open questions

- [ ] _(none recorded yet)_
