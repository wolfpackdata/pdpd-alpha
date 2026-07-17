# pdpd

An e-commerce frontend tool for the Product Description Page (PDP) catalog — built for
catalogs that run to **millions** of pages.

To be hosted at **[pdpd.ai](https://pdpd.ai)**.

## What it does

pdpd treats the PDP catalog as something you can operate on at scale, rather than page by
page:

- **Fix** — find and repair broken, thin, or malformed pages.
- **Generate** — produce new page content and layouts.
- **Beautify** — improve presentation and layout quality.
- **Experiment** — try variants against real pages.
- **Optimize** — improve conversion and search performance.
- **Categorize** — organize and classify the catalog.
- **A/B test** — run controlled comparisons between variants.
- **Measure** — track the results of every change.
- **Version control** — keep a history of the catalog and roll back.

## Status

Alpha. The **application scaffold** has landed under [`backend/`](backend/) — a
uv-managed Python/FastAPI project with the isolated data-directory + port seam, a
per-instance Postgres cluster, cloud-ready storage/model/secrets seams, and a health
endpoint. Schema, auth, and the frontend follow in later units. See
[`backend/README.md`](backend/README.md) to build and run it.

The specification it is built from lives in the document tree. Work flows in one direction:
Loom recordings → verbatim transcripts → categorized pre-planning summaries (edited with Ry
until settled) → planning, specification, and design documents → ADRs. See
**[docs/README.md](docs/README.md)** for the map, and [docs/decisions/](docs/decisions/) for
what has actually been decided so far.

## Trying things out safely — the test instance

pdpd can run a second, completely separate copy of itself on your machine: a factory-fresh
pdpd with its own data, running at the same time as your real one. Your real data is
untouched — the two share nothing.

- **Start it:** run `pdpd-test` (`bin/pdpd-test.ps1` on Windows, `bin/pdpd-test.sh`
  otherwise). It opens on its own address (note the different port).
- **Stop it:** close it like the normal app.
- **Reset it:** `pdpd-test --reset` wipes only the test copy back to brand new. It cannot
  touch your real data.

**Cautions:** the two instances look identical — **check the address/port before doing
anything destructive**, and remember that restore/import/reset act on whichever instance
owns the tab you're in. The test badge in the corner tells you you're in the test copy.

The normal app is `pdpd` (`bin/pdpd.ps1` / `bin/pdpd.sh`); it has no reset command at all.

## Repository conventions

See [CLAUDE.md](CLAUDE.md) — the repo follows the Wolfpack GitHub SOP (GitFlow with permanent
`main` + `develop`, issue-driven branches, Conventional Commits).
