# AI Agent & Guardrails

> **Status:** placeholder — not yet written.
> **Built from:** the settled pre-planning-summary-docs in [`docs/pre-planning/summaries/`](../pre-planning/summaries/).
> **Blocked on:** the first Loom transcripts and their summaries.

## Purpose

What the agent may do, what it must ask about, and what it may never do. The research names the failure modes precisely — confident errors at scale, layout restructuring that breaks nested structures, changes that are technically correct but off-brand — and each guardrail here answers one of them.

## To cover

- [ ] Agent capabilities and the operations it can perform
- [ ] Model selection, and where each model is used
- [ ] Grounding: how ingested content, catalog data, and the design system reach the model
- [ ] Merchant-defined guardrails (brand voice, policies, limits) the agent cannot violate — the delivery mechanism is the **store-specific context memory** ([summary 04](../pre-planning/summaries/04-store-context-memory.md)): admin store-level context injected into every AI surface, store-user-level context into that user's chat/editing sessions, admin wins on conflict; summary 04 §7 carries Ry's worked example (PDP format ordering, "do not deviate")
- [ ] Review-before-apply as a hard gate — what may never auto-apply
- [ ] Brand-voice capture from the merchant's existing content
- [ ] Cost control and action budgeting per operation
- [ ] Evaluation: how we measure output quality before a merchant ever sees it

## Open questions

- [ ] _(none recorded yet)_
