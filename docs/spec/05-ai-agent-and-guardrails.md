# AI Agent & Guardrails

> **Status:** **written** — v1.0.0 spec batch, 2026-07-16. Model-tier picks and NFR numbers
> are Claude proposals under the C2/D2 delegations, marked as assumptions.
> **Built from:** summaries [01](../pre-planning/summaries/01-vision-and-core-concept.md) /
> [02](../pre-planning/summaries/02-external-source-context.md) /
> [04](../pre-planning/summaries/04-store-context-memory.md) /
> [06](../pre-planning/summaries/06-build1-gating-rulings.md); the
> [judge-technique](../research/preservation-judge-technique.md) and
> [per-platform risk](../research/pdp-preservation-risk-by-platform.md) research; ADRs
> [0003](../decisions/0003-external-source-group-rules-and-field-access.md) /
> [0004](../decisions/0004-external-source-ingestion-and-legal-posture.md) /
> [0006](../decisions/0006-azure-as-the-cloud.md).

## Purpose

What the AI may do, what it must ask about, and what it may never do. The research names the
failure modes precisely — confident errors at scale, layout restructuring that breaks nested
structures, changes that are technically correct but off-brand — and each guardrail here
answers one of them. UI copy never says "agent" or "judge" — a user sees "safety check"
(design 01); this document uses the internal names.

## 1. The inventory — every model-touching component

| Component | Job | Autonomy |
|---|---|---|
| **Editing agent** ("Petey" in the UI) | Turn NL prompts + the fenced page + context memory into a WIP PDP in the site's CSS; conversation; asset-placement questions; on-request text diffs | Proposes only. Nothing it produces reaches a store without the publish machinery. |
| **Style/CSS learner** | Learn the site's CSS well enough to render a faithful preview — an internal preview stylesheet, never the merchant's | Read-only by constraint #3. |
| **Catalog-dimensions agent** | Enumerate template variants + taxonomy; **propose** bulk buckets from URL/tags/brand | Proposes; the user only orders buckets. |
| **Preservation judge — tier 2** | Classify entities tier 1 couldn't; explain manifest deltas in merchant English; propose repairs | **Never a gate.** Unknown → protected regardless; a model verdict can never pass a page. |
| **Rule authoring (onboarding)** | Sample the store's descriptions and propose its protect-rules (vendor widgets, theme delimiters, protected phrases) | Output is a reviewed, versioned config **a human confirms once**; executed deterministically forever after. |
| **Relevance judge (sources)** | Stage-2 of the heuristics cascade for group rules | Flags `needs_review`; never silently skips (ADR 0003). |
| **Source-usability judge** | Is this spreadsheet/PDF/URL parseable enough to trust? | Rejects up front; start minimal — *"we can't give the judge too many rules to start"* (ADR 0004). |
| **SEO generator** | Propose SEO field content | Same publish machinery as everything else. |

**What is deliberately not a model:** the publish veto (judge tier 1), containment,
page-builder detection, bucket derivation, the meter, the cap forecast — all deterministic
code.

## 2. Model selection

All model access goes through the **model gateway** (one interface: Azure AI Foundry
primary, Anthropic API from Azure compute on version lag — ADR 0006).

**Ruled** (Ry ratified 2026-07-17, Pre-Development Questions A2):

| Tier | Used for | Rationale |
|---|---|---|
| **Frontier (Opus-class)** | The editing agent's generation turns; onboarding rule authoring | The product *is* this output; quality is the moat. |
| **Mid (Sonnet-class)** | SEO generation; source flesh-out drafting; tier-2 judge classification; explanation/repair proposals | Structured tasks with tight grounding. |
| **Small (Haiku-class)** | Relevance-judge stage 2; unknown-entity triage (cached by fingerprint); source-usability screens; asset-placement Q&A | High-volume, narrow-answer calls. |

Model/prompt versions are configuration, recorded per call in `usage_event`, and every
prompt change re-runs the evaluation suite (§7).

## 3. Grounding — what reaches the model

- **The page, fence-and-masked:** load-bearing entities are extracted and replaced with
  opaque tokens **before** the model sees the fragment — *the model cannot delete what it
  never saw* (judge research §1). Re-injection is verified (every token back exactly once,
  valid tree).
- **The loaded CSS** (the session's one template) for faithful rendering; generated markup
  may use only classes the stylesheet already defines or self-contained inline styles.
- **Context memory** (summary 04): admin store-level context into **every** AI surface;
  the user's store-user-level context into that user's chat/editing sessions only; **the
  admin layer is appended last with an instruction that it wins on conflict**
  (ruled 2026-07-17); both capped at 2,000 chars so prompt overhead is bounded.
- **External sources** (when bound): the parsed source data for the designated fields —
  only user-designated metafields, default none (ADR 0003).
- **Catalog data:** identifiers and taxonomy as needed by the operation — never the whole
  catalog in a prompt.

## 4. Hard guardrails — what may never happen

The four hard constraints and the must-never list (planning 01 §3, summary 01 §7), enforced
**in code, not in prompts** — prompts also state them, but the enforcement point is the
publish machinery and the adapters:

- Never create a page (no canary pages — the judge's remit is text/hyperlinks/media links,
  not rendered pixels, precisely so no canary is needed).
- Never write outside the explicitly mapped fields; never the title; no default fields.
- Never modify theme/CSS assets; never request a theme-write scope.
- Media additive-only; primary slot frozen; removal only of pdpd-added media, only on
  request; a revert never strips media.
- Never publish without: a judge pass (or the free-tier warning shown), a pre- and
  post-read with a diff on file, and explicit human approval.
- Never delete a published version.
- Never auto-publish a scheduled-watch detection — draft + notify, always.
- Never resurrect merchant-deleted media by default; never resolve a reality-mismatch
  behind the user's back.
- Stop mid-flight when a run would pass the user's spend cap (predicted before the run;
  enforced during it).

**Merchant-defined guardrails** ride the context memory: the admin layer is the delivery
mechanism for standing instructions the agent cannot violate (summary 04 §7's worked
example — PDP format ordering, *"do not deviate"*). Precedence: hard constraints > admin
context > user context > the turn's prompt.

## 5. Review-before-apply — the hard gate

Everything the AI produces is a **proposal** in the sandbox. The gate is graduated:

| Action | Gate |
|---|---|
| Single publish (paid) | Explicit user approval + judge pass |
| Single publish (free) | The user is the publish mechanism (clipboard); judge findings shown as a warning first |
| Bulk | **Two approvals:** the exemplar published live and verified by hand, then the batch approved against it; plus per-page judge, flag-and-skip, staged rollout, and the stop between buckets |
| Judge hard-fail override | Per-product, typed confirmation, attributed, logged — never bulk, never a default |
| Revert | Confirmation; judges run invisibly; an error surfaces if one fails |

## 6. Cost control — the token budget as architecture

*"We're going to have to optimize model use… so token use doesn't go out of control"* —
engineered, not aspired to:

- **Heuristics before models, everywhere:** judge tier 1, the relevance cascade's
  identifier/lexical stages, containment, builder signatures — the model is the exception.
- **Fence-and-mask** cuts generation cost (no vendor scripts sent to a model).
- **Caches:** relevance verdicts by content-hash pair; unknown-entity triage by entity
  fingerprint (one call per widget, not per SKU); template clustering bounds per-cluster
  work.
- **Attribution:** every call metered in `usage_event` (store/user/operation/job) —
  feeding caps, the usage dashboard, and the NFR watch-metrics.
- **Budget targets (D2/D3, [ASSUMPTION — planning 01 §5]):** tier-1 resolves ≥95% of bulk
  pages with no model call; average judge cost ≤ $0.0005/page; a fully-refused batch is a
  rounding error. **The one thing that breaks the economics is a tier-1 that escalates too
  often** — escalation rate is a first-class ops metric (spec 10).

## 7. Evaluation — before a merchant ever sees it

- **Judge golden sets:** seeded pages carrying every hazard class from the
  [per-platform risk research](../research/pdp-preservation-risk-by-platform.md);
  **zero false negatives on hard-fail classes** is a release gate, tracked by regression
  suite on every prompt/model/extractor change ([spec 09](09-testing-strategy.md)).
- **Editing-quality evals:** the canonical prompt (summary 01 §14) and a battery like it,
  scored on: constraint compliance (mask round-trip, no invented claims — a named market
  failure mode), brand-voice adherence to context memory, and structural quality; run on
  every prompt/model change.
- **Containment thresholds:** tuned against real themes on the test storefronts;
  false-refusal and false-pass rates tracked.
- **In production:** judge near-misses, flag-and-skip compositions, and revert frequency
  are the standing quality signals (planning 08).

## Open questions

- [x] ~~Ratify the model-tier mapping (§2) and the admin-wins prompt mechanism (§3).~~ **Ruled 2026-07-17.**
- [ ] Judge-efficiency NFR numbers (D2) — proposed in planning 01 §5; measure, then ratify.
- [ ] Source-usability thresholds — calibrate post-prototype, start minimal (ADR 0004).
