# CLAUDE.md — pdpd-alpha

## Canonical repository
**`wolfpackdata/pdpd-alpha`** — always target this `owner/repo` for issues, PRs,
and labels. Resolve it from git (`gh repo view --json nameWithOwner`), never from the
selected subfolder name.

## Identity — who "me" is
When Ry says **"me" / "I" / "assign to me" / "my"**, he means the human **Ryan** —
`ryan@wolfstrategyllc.com` (Notion user id `255d872b-594c-8138-bcae-000259c16f42`).
**Claude's own connected identity is `main@wolfstrategyllc.com`** (Notion user "Main",
id `39cd872b-594c-817a-8412-00023f0d7dc8`) — Claude signs in and acts as `main@`, which is
**never** "me." Any assignee, calendar invite, document ownership, task owner, or @-mention
made on Ry's behalf must target `ryan@`, never `main@`.

## GitHub workflow
This repo follows the Wolfpack GitHub SOP (the `github-gitflow` and `create-github-issue`
skills + the [`wolfpackdata/wp-github-sop`](https://github.com/wolfpackdata/wp-github-sop)
repo). Nothing here overrides it — see those
for branching, commits, PRs, labels, versioning, and releases.

### Repo specifics
- **Build/test surface:** the backend is a [`uv`](https://docs.astral.sh/uv/)-managed Python
  3.12+ project under [`backend/`](backend/). From `backend/`:
  - `uv sync` — create the venv and install deps.
  - `uv run ruff check . && uv run ruff format --check .` — lint + format gate.
  - `uv run pytest` — the full suite (unit + component + acceptance). Component/acceptance
    tests stand up **real** Postgres 16 clusters in throwaway data dirs; they need Postgres
    16 binaries discoverable (`PDPD_PG_BIN` or a standard install location) and run in a few
    minutes. `uv run pytest -m unit` is the fast, Postgres-free subset.
  - CI: [`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs ruff + the suite on every
    PR into `develop`. PRs state the local `pytest` result as their verification.
- **Version strings:** the project is pre-release at `0.0.0`; a bump PR must update all three:
  [`backend/pyproject.toml`](backend/pyproject.toml) (`project.version`),
  [`backend/src/pdpd/__init__.py`](backend/src/pdpd/__init__.py) (`__version__`), and the
  FastAPI `version=` in [`backend/src/pdpd/app/factory.py`](backend/src/pdpd/app/factory.py).
- **Changelog:** root [`CHANGELOG.md`](CHANGELOG.md).
- **Round reports:** [`build-notes/reports/vX.Y.Z-report.md`](build-notes/reports/) —
  [`TEMPLATE.md`](build-notes/reports/TEMPLATE.md) is there.
- **Development timeline:** [`build-notes/development-timeline.md`](build-notes/development-timeline.md).
  Append-only, at merge time, when a merge earns an entry. Never a source of truth.
- **Branch protection:** **not enforced.** GitHub rejects branch protection for private repos
  on this plan (403, "Upgrade to GitHub Pro"). Never-commit-directly to `main`/`develop` holds
  as a convention here — nothing but discipline stops a direct push. Revisit if the repo goes
  public or the plan changes.

## Notion workspace
Work that touches my Notion team space follows the Wolfpack Notion SOP (the
`notion-create-project` / `-task` / `-product` / `-client` and `notion-link-task-github`
skills + the `wolfpackdata/wp-notion-team` repo's `docs/notion-sop/`). Nothing here
overrides it — the live Notion team space is authoritative for icons, templates, and schema.
Full SOP page (readable from any session, mobile included):
[Wolfpack Notion SOP](https://app.notion.com/p/39dc70e5c7b481078ab8e2f2de4603b8). If that
link doesn't resolve, warn Ry it's dead, then search the Notion teamspace for the
*Wolfpack Notion SOP* page to recover the current URL.

### This repo's Notion pages (permanent)
- **Product:** [pdpd-alpha](https://app.notion.com/p/399c70e5c7b4804c93e1d6eaf3c7685e) — the
  Wolfpack Product this repo implements. **This mapping does not change.**
- **Current project:** [pdpd R&D + Specification](https://app.notion.com/p/399c70e5c7b48093b76ed64c0a34a24c)
  — the project all work is under until the specification is done.

Tasks created for this repo link both. Per the task-status lifecycle, a task I am *working*
goes to `AI processing` at the start and `AI Done` when finished — and `AI Done` means done.

## What this repo is
**pdpd** (to be hosted at **pdpd.ai**) — an e-commerce frontend tool for working a catalog of
up to millions of **Product Description Pages**: fixing, generating, beautifying,
experimenting with, optimizing, categorizing, A/B testing, measuring, and version
controlling them.

Alpha-stage. The **application scaffold has landed** ([`backend/`](backend/)): the
data-directory + port seam (spec 07), a per-instance Postgres cluster, the cloud-ready
seams (blobs / model / secrets), a health endpoint, and the `pdpd` / `pdpd-test` launchers
in [`bin/`](bin/). Build/test commands and CI are recorded under **Repo specifics** above.
Schema, auth, and the frontend come in later units.

## The documentation workflow
The repo is currently in **pre-planning**. Documents flow in one direction and nothing skips
a stage — [`docs/README.md`](docs/README.md) is the map:

```
Loom recordings → docs/pre-planning/transcripts/  (verbatim, immutable)
               → docs/pre-planning/summaries/     (categorized; edited with Ry until settled)
               → docs/planning/ + docs/spec/ + docs/design/
               → docs/decisions/                  (ADRs — the record of what got chosen)
```

Two rules that matter more than the rest:

- **Never write a planning, spec, or design document straight from a transcript.** The
  settled summary is the only sanctioned input — it is the artifact Ry has actually reviewed.
- **Transcripts are never edited.** Not even typos. Ambiguity gets resolved in the summary,
  which cites the transcript.

### Planning-phase docs: one standing branch (Ry, 2026-07-13)
Planning documents churn fast through editing rounds, so a PR — let alone an issue — per chunk
of work is the wrong ceremony. **Until code lands, all planning, spec, design, and pre-planning
work happens on a single standing branch: `docs/planning-workstream`.**

- **No issue per chunk.** Issues get opened only when Ry says to. Commits reference nothing.
- **Commit freely** as work happens, still Conventional with an area scope
  (`docs(test-sites): …`) so the history stays readable.
- **One PR into `develop` when Ry calls a stopping point** — he calls it, not Claude. **Ask
  before merging; never self-merge this branch.** After the merge, cut a fresh
  `docs/planning-workstream` for the next stretch.
- Never commit directly to `develop` or `main`. That rule does not bend.

**This carve-out covers documentation only, and expires when code lands** — at which point the
full SOP snaps back: one issue → one branch → one PR, plain `#N` references, `fixed-on-develop`
after merge, and issues stay open until Ry closes them.

## Application-spec requirement — do not drop it
[`docs/spec/07-test-instance.md`](docs/spec/07-test-instance.md) specs an **isolated-profile
test instance**: a factory-fresh pdpd that runs beside Ry's production instance without
touching its data, via a single overridable data directory and an overridable port, set
**per-process only**. This is required by Ry's application-spec SOP for any app he will both
use and test, and it is an **architectural** decision — the data-directory seam has to exist
before the first line of storage code, not be retrofitted after.
