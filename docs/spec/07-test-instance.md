# Isolated-Profile Test Instance

> **Status:** **written** — v1.0.0 spec batch, 2026-07-16. Required by Ry's application-spec
> SOP for any app he will both use and test; confirmed for pdpd in summary 06 C1 (*the full
> stack must run locally/self-contained with one overridable data directory + port, beside
> the Azure deployment*). This is an **architectural** requirement — the seam exists before
> the first line of storage code.
> **Built from:** the application-spec SOP · summary 06 C1 · ADR
> [0009](../decisions/0009-v1-application-stack.md) · [spec 02 §5](02-technical-architecture.md).

## Purpose

A factory-fresh instance of pdpd that runs **beside** the production instance without
touching its data — for Ry's own use-and-test workflow, and as the seam automated tests run
through.

## 1. The single overridable data directory

**All mutable state lives under one data directory.** Nothing mutable is ever written
outside it — no home-dot-files, no system temp leakage, no global registries.

| State | Location under the data dir |
|---|---|
| Postgres cluster (`PGDATA`) | `postgres/` — each instance runs its **own** cluster |
| Object blobs (media, page snapshots) | `blobs/` |
| App settings & instance config | `config/` |
| Secrets keyring (local stand-in for Key Vault) | `secrets/` |
| Work dirs, ingest scratch, logs | `work/`, `logs/` |

**Resolution:** `PDPD_DATA_DIR` env var, or `--data-dir` flag (flag wins) → else the
platform default (`%LOCALAPPDATA%\pdpd\` on Windows; XDG data home on Linux;
`~/Library/Application Support/pdpd/` on macOS) **[ASSUMPTION — platform defaults]**.
Overrides are **per-process only — never set globally**, never persisted machine-wide.

## 2. The overridable port set

`PDPD_PORT` / `--port` sets the app's listen port (platform default **[ASSUMPTION:
prod 8776, test 8777]**); the instance's Postgres port derives from it deterministically
(**[ASSUMPTION:** app port + 1000**]**) and is likewise overridable (`PDPD_DB_PORT`).
Per-process only, like the data dir.

## 3. Instance identity

An instance **is** its (data dir, port set) pair. Consequences:

- **Simultaneous instances are a requirement, not an accident.** Production and test run
  side by side; nothing (lockfiles, named mutexes, port assumptions) may assume singleton.
- **The already-running guard is per-data-dir:** a lockfile *inside* the data directory
  stops two processes sharing one directory — and by construction cannot see, or block, an
  instance on a different directory.
- Every page of the UI exposes which instance this is (the port/address — see §6's
  caution), and the test instance's chrome carries a visible badge
  **[ASSUMPTION — badge; the design system carries the token]**.

## 4. Launchers

Two launchers ship side by side (scripts in the repo root's `bin/` or platform equivalents
**[ASSUMPTION — location]**):

| | `pdpd` (production launcher) | `pdpd-test` (test-instance launcher) |
|---|---|---|
| Data dir | platform default | a dedicated test dir (`<default>-test`) |
| Ports | default set | alternate set |
| Sets overrides | not at all (defaults) | **per-process env only** — never globally |
| Extra | — | `--reset` (see §5), `--fresh` alias |

The test launcher must work with zero arguments: `pdpd-test` starts a factory-fresh (or
previously-used test) instance that cannot see production data.

## 5. Reset-to-fresh — scoped so it cannot hurt production

`pdpd-test --reset` returns the test instance to factory-fresh. Safety rails:

- It operates **only** on the directory the test launcher itself resolved — the reset code
  path takes the directory from the same resolution logic, never from user input.
- It **refuses to run** if the target resolves to the production default directory, or if
  the directory lacks the instance marker file pdpd writes on first init (i.e. it deletes
  only things pdpd created).
- It requires the instance to be stopped (the per-dir lockfile check).
- Production has **no reset path at all** — the capability exists only in the test
  launcher.

## 6. The same seam is the test hook

Automated tests ([spec 09](09-testing-strategy.md)) start instances exactly the way the
test launcher does: a throwaway data dir + free ports per test session. No special test
mode exists inside the app — **the product's own isolation seam is the fixture**, which is
the SOP's point: if the seam breaks, the test suite is the first thing that notices.

## 7. README instructions (end-user voice — to be carried into the root README)

> **Trying things out safely — the test instance.** pdpd can run a second, completely
> separate copy of itself on your machine: a factory-fresh pdpd with its own data, running
> at the same time as your real one. Your real data is untouched — the two share nothing.
>
> - **Start it:** run `pdpd-test`. It opens on its own address (note the different port).
> - **Stop it:** close it like the normal app.
> - **Reset it:** `pdpd-test --reset` wipes only the test copy back to brand new. It
>   cannot touch your real data.
>
> **Cautions:** the two instances look identical — **check the address/port before doing
> anything destructive**, and remember that restore/import/reset act on whichever instance
> owns the tab you're in. The test badge in the corner tells you you're in the test copy.

## Open questions

- [ ] `[ASSUMPTION]` defaults: platform data-dir paths, port numbers, db-port derivation,
  launcher location, the visible badge — ratify at build.
- [ ] Cloud note: the Azure deployment configures the same variables (spec 02 §5); no
  separate "cloud test instance" is specced for v1.0.0 — the local test instance plus
  platform sandbox stores is the test posture.
