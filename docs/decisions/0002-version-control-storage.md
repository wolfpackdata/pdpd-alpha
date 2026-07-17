# 0002 — Version control: GitHub-like semantics on Postgres, not a repo per store

| | |
|---|---|
| **Status** | **accepted** |
| **Date** | 2026-07-15 |
| **Deciders** | Ry |
| **Source** | [`../research/version-control-architecture-options.md`](../research/version-control-architecture-options.md) (ratified) · [summary 01 §4.7 / Q20 R7](../pre-planning/summaries/01-vision-and-core-concept.md#47-version-control) |

## Context

pdpd promises *"GitHub-like version control on every piece of PDP that the customer uses the
tool to edit."* `[12:37]` Ry knows and loves GitHub and initially asked whether pdpd should run
on **actual Git — a repo per store** — while explicitly saying he lacked the experience to judge
it: *"Is a repo per store a crazy idea?"*

Version history is not a nicety here; it is load-bearing. Revert, the diff, the free-tier
"did our text land?" check, every metrics baseline, and (v2) A/B all hang on it. So the storage
model has to answer product questions — *what was live on this page on this date, what changed in
this bulk run, show me the before/after* — at catalog scale (up to millions of PDPs). The one
thing Git is unbeatable at, merging concurrent divergent edits, is a thing pdpd never does.

This decision has to be made **before the first line of storage code**, because it is the seam
the data model is built around and it is expensive to reverse.

## Decision

**pdpd stores version history as an append-only, content-addressed version store in Postgres,
with Git's *semantics* surfaced in the product (history, diff, revert, tag, "what changed and
who did it") — not as a literal Git repository per store.** Ry's ruling: *"a GitHub-like approach
using Postgres, and not repo-per-store."*

A one-way **mirror to a real Git repo per store** may ship later as an **optional feature** for
customers who want it, but it is never the foundation. Four structural properties are fixed now,
because they are ruinous to retrofit:

- **Append-only, content-addressed — a version row is never mutated.**
- **Temporal validity** (`live_from` / `live_until`) on every version — this is what makes
  metrics and, later, A/B possible.
- **`bulk_run_id`** as a first-class grouping, so a bulk run is one revertable unit.
- **The store — not the account — is the tenant boundary.**

Consistent product rulings (summary 01 §4.7, R7): **history is per-PDP**; **a bulk run reverts in
full and a revert costs no credits**; **only the pristine original and published versions are
kept** (NL iterations are discarded; unpublished drafts live under the §4.3 draft rules);
**published versions are permanent, drafts are deletable.**

## Alternatives considered

| Option | Why not |
|---|---|
| **Git repo per store** (the original instinct) | Git excels at merging divergent branches — which pdpd never does — and is poor at the queries pdpd actually runs (temporal "what was live on date X", cross-page bulk-run grouping, metrics joins). Millions of PDPs across thousands of stores becomes an operational burden (repo sprawl, GC, checkout cost) with no payoff. The *granularity* instinct (per **store**) was right; Git as the *engine* was not. |
| **Git repo per account / per PDP** | Per-account mixes unrelated stores; per-PDP means millions of repositories. Per-store is the only sane Git unit, and we still reject Git as the engine. |
| **Mutable "current + history" rows** | Editing or overwriting a version row destroys the paper trail revert and metrics depend on, and a user who could delete a published version could delete the evidence of what pdpd did to their store. Append-only is non-negotiable. |

## Consequences

**What this buys us.** A storage model that answers pdpd's real questions cheaply (temporal
validity, bulk grouping, per-store tenancy) while still presenting the Git mental model Ry
wants on the surface. Revert, diff, and metrics baselines are first-class, not bolted on.

**What it costs us.** We build history/diff/revert/tag semantics ourselves rather than getting
them free from Git. The optional Git mirror is additional, later work.

**What it makes harder to change later.** The four structural properties above are the whole
point — they are chosen precisely because they are the expensive-to-reverse ones. Get
append-only, temporal validity, `bulk_run_id`, and store-tenancy right on day one; everything
else (blob-vs-inline thresholds, the diff UI, whether the Git mirror ever ships, whether NL
iterations are ever retained → [Q19]) is a Tuesday.

## Revisit when

A concrete product need appears that the DB model genuinely cannot serve and a Git engine
would — for example, customer-driven branching/merging of PDP variants that isn't just A/B. The
optional Git mirror is the first place to look before reopening the engine choice.
