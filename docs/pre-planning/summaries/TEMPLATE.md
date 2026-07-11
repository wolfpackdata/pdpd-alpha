<!--
  Pre-planning-summary-doc template.

  Copy to `NN-<topic>.md` (e.g. `01-core-concept.md`) for each transcript or batch of
  transcripts. Claude fills it; Ry then edits it and talks it through with Claude until it
  is right. The edited result — not the transcript — is what the planning, spec, and design
  documents are built from.

  See ../../README.md for where this sits in the flow.
-->

# NN — <Topic>

| | |
|---|---|
| **Source transcripts** | [`../transcripts/NN-<name>.md`](../transcripts/) |
| **Recorded** | YYYY-MM-DD |
| **Summarized** | YYYY-MM-DD |
| **Status** | draft → under review → **settled** |

## Conviction key

Stream-of-consciousness thinking mixes decisions with musings. Every point below is tagged
so the downstream docs know what they're allowed to treat as fixed:

- **[DECIDED]** — Ry stated it as a settled call.
- **[LEANING]** — a clear preference, but still open to argument.
- **[EXPLORING]** — thinking out loud; no commitment.
- **[UNCLEAR]** — said, but ambiguous or contradicted elsewhere. Needs a ruling.

---

## 1. The idea in one paragraph

<The core concept as Ry described it, in his framing, not sanitized into marketing copy.>

## 2. Problem & who has it

<The pain, and the specific person or business feeling it.>

## 3. Users & personas

<Who uses this, what they know, what they can't do today.>

## 4. Capabilities & features

<The substance. Group into coherent capabilities rather than a flat feature list. Tag each.>

## 5. User flows

<Walk-throughs Ry described: what the user does, in order, and what the system does back.>

## 6. Data, platforms & integrations

<What gets ingested, from where, written back to what.>

## 7. AI behavior & guardrails

<What the agent is allowed to do on its own, what needs review, what it must never do.>

## 8. Design & UX cues

<Look, feel, comparisons to other apps, specific interactions described.>

## 9. Scale & non-functional constraints

<Catalog size, performance, security, cost ceilings — anything numeric he named.>

## 10. Business model

<Pricing, packaging, tiers, who pays and for what.>

## 11. Competitive positioning

<Who he compared this to, favorably or otherwise, and why.>

## 12. Scope calls

| In v1 | Deliberately out | Later / maybe |
|---|---|---|
| | | |

## 13. Open questions & contradictions

<Things that need a ruling before the planning docs can be written. Be specific — a
question here should be answerable in one sentence by Ry. This section is the agenda for
the editing conversation.>

## 14. Notable verbatim

> <Quotes worth preserving exactly — a phrase that captures the product better than a
> paraphrase would.>

## 15. Parked ideas

<Good thoughts that don't belong to this product, or not to this version. Not lost, not
in scope.>
