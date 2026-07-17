# Version control for PDPs — is "a Git repo per store" a crazy idea?

| | |
|---|---|
| **Question** | [Q5 / Q20](../pre-planning/summaries/01-vision-and-core-concept.md#version-control--ab) — *"I want to set up a github-like version control on every piece of PDP that the customer uses the tool to edit… if I can use [Git] to do the version tracking per account, that would be great because I know GitHub and love it. But if there's some other version control front end that's better, I will adopt that instead."* `[12:37]` `[24:30]` |
| **Asked by** | Ry, editing round 1 — *"Is a repo per store a crazy idea? I don't have the experience to answer this."* |
| **Status** | **RATIFIED by Ry, 2026-07-15** — *"a GitHub-like approach using Postgres, and not repo-per-store."* Graduated → [ADR 0002](../decisions/0002-version-control-storage.md). |
| **Written** | 2026-07-13 |

> **✅ Decision (Ry, 2026-07-15).** On the [Open-Questions Backlog](https://app.notion.com/p/39ec70e5c7b48110a326eb2c5122021c)
> task, Ry ruled **exactly this doc's recommendation**: *"use a GitHub-like approach using Postgres
> and not use repo-per-store."* So the storage engine is a **database (Postgres), append-only and
> content-addressed, with Git's *semantics* in the product** (history, diff, revert, tag) — **not a
> literal Git repo per store.** The optional one-way Git mirror (below) stays a *later feature*, not
> a foundation. This now needs an **ADR** to record it, and it is **blocking for the data model**
> ([summary 01, Q20/R7](../pre-planning/summaries/01-vision-and-core-concept.md#round-7--2026-07-15--the-editing-loop-the-free-tier-hand-off-explicit-field-mapping-version-control-and-the-retention-answer)).
> The four "decide now" structural items in [§What to decide now](#what-to-decide-now-and-what-can-wait)
> are part of that ADR. Related R7 rulings: **history is per-PDP**, **bulk runs revert in full at no
> credit cost**, and **NL iterations are discarded** (only the pristine original + published
> versions are kept).

## The short answer

**No, it isn't crazy — and your instinct about *granularity* is exactly right.** If pdpd ran on
Git, **per store** is the correct unit: it matches the tenant boundary, the CSS, the catalog, and
the auth grant, all at once. Per-account would mix stores that have nothing to do with each
other; per-PDP would mean millions of repositories. So the question you asked is the right
question, and your answer to it is the right answer.

**But I recommend Git not be the storage engine.** Not because Git is bad at versioning — it's
superb at it — but because **the questions pdpd needs to ask of its version history are almost
all queries Git cannot answer**, and the one thing Git is unbeatable at (merging concurrent
divergent edits) is a thing pdpd never does.

What I recommend instead is an **append-only, content-addressed version store in the database,
with Git's *semantics* in the product** — history, diff, revert, tag, "what changed and who did
it" — and then, as a **feature rather than a foundation**, an optional **one-way mirror to a real
Git repo per store** for the customers who want it. You get the model you love, on the surface
where it delights people, without betting the data model on it.

Here's the reasoning, because you said you don't have the experience to judge it and I'd rather
hand you the judgment than the conclusion.

---

## What pdpd actually asks of its version history

Before comparing storage, be precise about the workload. From the vision summary, version history
must support:

| # | Requirement | Source |
|---|---|---|
| R1 | Keep the **pristine original** of every PDP, untouched, forever | `[12:37]` |
| R2 | Keep **every published version** (and, in the free tier, every **exported** one) | `[12:37]`, R1 ruling |
| R3 | **Diff** any two versions — both source and rendered | `[12:13]` |
| R4 | **Revert**: re-push a stored version to the store | `[12:13]` |
| R5 | Group a **bulk run** so its ~10,000 writes are one reviewable, revertable unit | `[16:15]` |
| R6 | Answer *"which version was live on this date?"* so a **metrics window can be attached to a version** | `[20:24]` |
| R7 | Query across the catalog: *"show me every PDP changed by run 42 whose revenue fell"* | `[22:33]` |
| R8 | Multi-tenant isolation, per-store deletion on offboarding | implied |
| R9 | Scale to a large catalog per store — the repo README says *"up to millions"* | [`CLAUDE.md`](../../CLAUDE.md) |

**Look at R6 and R7.** They are the ROI story — the thing you said sets pdpd apart and *"has to be
in scope from the beginning"* `[20:24]`. They are also **the two requirements Git is worst at**.
Git has no concept of "this version was live from March 3rd to April 12th," and no way to ask a
question across ten thousand files' histories without walking every commit. To serve R6 and R7 on
a Git backend you would build a relational index alongside the repo — and the moment you do that,
you have two sources of truth that can silently drift, which is strictly worse than either one
alone.

That single observation is most of the decision.

---

## Option A — Git as the storage engine (a bare repo per store)

One bare repository per store. One file per PDP (`products/<sku>.html`, plus a sidecar for
metadata). A publish is a commit. A bulk run is **one commit touching 10,000 files** — which,
I'll admit, is a genuinely beautiful property.

### What it buys

- **Immutability, content-addressing, and deduplication for free.** Ten thousand PDPs that share
  boilerplate store that boilerplate once. Git's object model is very good at this.
- **A bulk run is a commit.** Reverting an entire bulk action becomes `git revert <sha>` — one
  operation, atomically consistent, trivially explainable to a merchant. This is the strongest
  argument for Git and it deserves to be taken seriously.
- **The paper trail is inherent**, not something you have to remember to write.
- **You already know it.** Not a small thing on a solo build. Familiarity is real velocity.

### What it costs

1. **Git is not a query engine, and pdpd's hot paths are queries.** R6 and R7 above. Everything
   the reporting layer wants — group by run, filter by outcome, join to revenue, order by change —
   is a `SELECT` in a database and a full history walk in Git.
2. **Git wants a POSIX filesystem and a single writer.** Two people editing different PDPs in the
   same store at the same time contend on the same repo; you serialize commits behind a per-store
   lock or queue. Workable, but it is a bottleneck you are choosing on purpose, and it gets worse
   exactly when a customer is most valuable (a big team, a big catalog, a bulk run in flight).
3. **It fights a cloud deployment.** Stateless containers don't have your repos on disk. Your
   options are sticky persistent volumes (throws away most of the benefit of managed compute),
   clone-per-request (too slow), or a custom Git object backend on S3/Postgres via libgit2/JGit —
   at which point **you are maintaining a Git implementation**, which is a much larger project
   than the versioning feature you set out to build.
4. **Operating 50,000 repositories is a job.** Packing, `gc`, backup, per-tenant restore, quota,
   and the sharded directory layout you'll need so one filesystem directory doesn't hold 50,000
   entries. None of it is hard; all of it is yours forever.
5. **Deletion is adversarial.** Git is *designed* to make history hard to erase. A merchant
   offboarding and demanding deletion is fine (delete the repo), but any narrower deletion —
   one product, one region, one mistaken upload of something sensitive — means history rewriting.
6. **You pay for a feature you never use.** Branching and merging are Git's crown jewels. pdpd
   never merges divergent edits: a version supersedes its parent, full stop. You are adopting the
   complexity of a distributed VCS to use it as an append-only log.

**Verdict:** defensible, not crazy, and it would work — right up until the reporting layer, where
it would quietly force you to build a database anyway.

## Option B — Append-only version store in Postgres *(recommended)*

Versions are rows. Content is content-addressed by hash. Git's *semantics* are implemented in the
product, where the user actually experiences them.

```
pdp_versions
  id                uuid pk
  store_id          uuid            -- tenant boundary (your "repo per store", as a column)
  pdp_id            uuid            -- the product
  parent_version_id uuid null       -- the chain; null = the pristine original
  content_sha       char(64)        -- sha256 of the body; the content-addressing
  body              text            -- inline when small (most descriptions are a few KB)
  blob_url          text null       -- object storage when large
  kind              enum            -- original | draft | published | exported
  bulk_run_id       uuid null       -- R5: the "commit" that produced it
  author_id         uuid
  created_at        timestamptz
  live_from         timestamptz null   -- R6: temporal validity —
  live_until        timestamptz null   --     the thing Git cannot express
```

- **R1/R2** — `kind = original` is written once and never updated; rows are never mutated or
  deleted. Append-only is enforced with a database rule, not a convention.
- **R3** — diff is computed between any two rows, on demand.
- **R4** — revert re-publishes a prior row's content as a *new* row whose parent is the current
  one. History stays linear and truthful: *"we went back"* is itself an event, which is what a
  merchant's auditor wants to see.
- **R5** — `bulk_run_id` is the commit. Reverting a run is one transaction over its rows, and —
  unlike `git revert` — it can be **partial**, which you will want the first time a bulk run is
  95% right.
- **R6** — `live_from` / `live_until` make *"which version was live on this date"* an index scan.
  This is the join the entire ROI feature stands on, and it is the reason I'm recommending this
  option over Option A.
- **R7** — ordinary SQL.
- **R8** — deletion is a `DELETE ... WHERE store_id = ?`, and a GDPR request is answerable.
- **R9** — a hundred million rows is unremarkable for Postgres with the right indexes, and the
  content-addressing gives you Git's dedupe anyway (identical boilerplate across a catalog stores
  one blob, referenced N times).

**What you give up:** the elegance of `git revert <sha>`, and the Git plumbing you already know.
You reimplement diff and history — but "reimplement" here means *a diff library and two queries*,
not a version-control system.

## Option C — Dolt / a "Git for data" database

Real thing; genuinely clever (a SQL database with branches, commits, and diffs natively). It looks
like it dissolves the whole tradeoff.

**Not for v1.** It is a young, MySQL-flavored engine with a small operational community, and you'd
be betting the durability of customer data — the one thing pdpd promises never to lose — on it,
while simultaneously learning it. The failure mode is severe and the upside is convenience. If it
matures and pdpd's history needs get genuinely Git-shaped, revisit.

## Option D — Object storage + a manifest

Blobs in S3 keyed by hash, a manifest per PDP. Cheap, simple, scales infinitely. But it's Option B
with the index removed and the queries made painful, and it saves you very little. Mentioned to be
dismissed honestly.

---

## The recommendation

**Option B for the engine. Git for the experience.**

1. **Build the version store as an append-only, content-addressed table** (Option B). It serves
   every requirement, and it serves R6/R7 — the ROI reporting you called the differentiator —
   natively rather than grudgingly.

2. **Speak Git in the product, because Git is the right *mental model*.** The user should see
   history, diffs, "this is the original," "this bulk run changed 412 pages," and a revert button.
   Your instinct that this is GitHub-shaped is correct. What's being rejected is Git as a
   *filesystem*, not Git as a *metaphor*.

3. **Then ship the thing you actually want, as a feature: `Export to Git`.** An optional per-store
   **one-way mirror** to a real Git repository — one file per PDP, one commit per publish, one
   commit (and a tag) per bulk run, authored with the pdpd user's name. Generated *from* the
   version store by a background worker.

   This is worth more than it costs. It gives technical merchants a genuine `git log` of their
   catalog and a diff view they already know how to read; it makes an offboarding customer's data
   portable, which is a trust argument competitors can't easily make; and it costs a worker
   process rather than an architecture. And if it turns out that every customer lives in that
   view, you'll have learned that cheaply — with the option to invert the design later, which the
   reverse order does not give you.

**Where I could be wrong:** if pdpd's bulk runs turn out to be the dominant unit of work — if
merchants rarely edit one page and constantly rewrite ten thousand — then "a bulk run is a commit"
becomes the central abstraction, and Option A's elegance starts to earn its operational cost. I
don't think that's the shape (the evidence gate at `[16:15]` *requires* single-page editing before
any bulk run, by design), but it's the assumption to watch.

## What to decide now, and what can wait

| Decide now (it's structural) | Can wait |
|---|---|
| Append-only, content-addressed, **never mutate a version row** | Whether `Export to Git` ships in v1 |
| **Temporal validity** (`live_from` / `live_until`) on every version — this is what makes metrics and, later, A/B possible | The diff UI |
| `bulk_run_id` as a first-class grouping | Whether NL iterations are retained ([Q19](../pre-planning/summaries/01-vision-and-core-concept.md#version-control--ab)) |
| The store — not the account — is the tenant boundary | Blob-vs-inline storage thresholds |

The first two are the ones that are ruinous to retrofit. Everything else is a Tuesday.
