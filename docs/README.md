# pdpd — documentation

How a rough idea becomes a built feature in this repo. Documents flow **downward**; each
stage is the source material for the next, and nothing skips a stage.

```
  Loom recordings (Ry, stream of consciousness)
        │
        ▼
  pre-planning/transcripts/     raw transcript text, committed verbatim, never edited
        │
        ▼  Claude summarizes into categories
  pre-planning/summaries/       the "pre-planning-summary-docs"
        │
        ▼  Ry edits + discusses with Claude until they are right
  pre-planning/summaries/       (revised — these become the authoritative input)
        │
        ├──────────────┬────────────────┐
        ▼              ▼                ▼
  planning/         spec/            design/
  what & why        how it works     how it looks & feels
  (PRD, scope,      (functional,     (principles, IA,
   roadmap,          technical,       design system,
   pricing, GTM)     data, adapters)  flows)
        │
        ▼
  decisions/        ADRs — the record of choices made along the way
  research/         standing background research (market, competitors, platforms)
  test-sites/       the three storefronts we build and test pdpd against
  integrations/     role briefs for sibling repos that are part of pdpd but built elsewhere
```

## The folders

| Folder | Holds | Written by |
|---|---|---|
| [`pre-planning/transcripts/`](pre-planning/transcripts/) | Raw Loom transcripts, verbatim. **Never edited** — they are the primary source. | Ry (recorded), pasted in |
| [`pre-planning/summaries/`](pre-planning/summaries/) | Pre-planning-summary-docs: transcripts formatted and broken into categories, then edited through conversation. | Claude, edited by Ry |
| [`planning/`](planning/) | Product-level docs: what we're building, for whom, in what order, at what price. | Claude, from the summaries |
| [`spec/`](spec/) | The application specification: functional behavior, architecture, data model, platform adapters. | Claude, from the summaries |
| [`design/`](design/) | Design specification, plus reference material (example apps, screenshots). | Claude + Ry |
| [`decisions/`](decisions/) | Architecture Decision Records — one file per decision, append-only. | Whoever makes the call |
| [`research/`](research/) | Standing background research that informs everything above. | Ry / Claude |
| [`test-sites/`](test-sites/) | The three storefronts we run — one per supported platform — to build and test pdpd against. Standing reference, plus a build plan per site. | Ry / Claude |
| [`integrations/`](integrations/) | Role briefs for **sibling repos** that are part of pdpd but built outside `pdpd-alpha` — what each one is for, where its boundary sits, what it may never do. This repo holds the canonical copy; the sibling carries a pointer stub. | Claude + Ry |

## Rules

- **Transcripts are immutable.** Fix nothing in them — not typos, not garbled words. If a
  transcript is wrong or unclear, that gets resolved in the *summary*, which cites it.
- **Every downstream doc traces upward.** A planning or spec document should be able to
  point at the summary section (and through it, the transcript) that justifies it. Where
  it can't, it's an assumption — mark it as one.
- **Nothing here is a decision until it's in `decisions/`.** Discussion and drafts live in
  the docs; the choice that got made, and why, gets an ADR.
- **Placeholders are honest.** A stub says it's a stub. Never leave a document looking
  finished when it isn't.

## Workflow conventions

Until code lands, **all documentation work happens on one standing branch,
`docs/planning-workstream`** — no issue per chunk, commits as work happens, and a single PR
into `develop` when Ry calls a stopping point. See the root [`CLAUDE.md`](../CLAUDE.md) for the
full repo conventions.
