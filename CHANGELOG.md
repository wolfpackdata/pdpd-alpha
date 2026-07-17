# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com), and this project adheres to
[Semantic Versioning](https://semver.org/).

Each version section links to its round report in
[`build-notes/reports/`](build-notes/reports/), which is the deep record — the changelog is
the scannable one.

## [Unreleased]

### Added

- Repository bootstrapped to the Wolfpack GitHub SOP: `main` + `develop`, PR and issue
  templates, label set, `.gitattributes`. (#1)
- Documentation tree for the pre-planning → planning → specification workflow, with
  placeholder documents throughout. (#1)
- ADR 0001: v1 platform support — Shopify, WooCommerce, BigCommerce; Adobe Commerce
  deferred. (#1)
- Background research: PDP competitive landscape and v1 platform-support justification.
- **Application scaffold (M0 unit 1):** uv-managed Python 3.12+ / FastAPI backend under
  `backend/` with the isolated data-directory + port seam (spec 07) — data dir and port set
  resolved flag > env > platform default, per-process only; an instance is its
  `(data dir, port set)` pair. Each instance runs its own Postgres 16 cluster under the data
  directory; per-directory lockfile guard; instance marker; `pdpd` / `pdpd-test` launchers in
  `bin/` with reset-to-fresh rails that cannot touch production. Cloud-ready seams (filesystem
  blob store, deterministic stub model gateway, data-dir keyring) behind protocols; health
  endpoint reporting instance identity; Alembic configured with zero migrations. CI runs ruff
  + the test suite (including the two-simultaneous-instances acceptance test) on PRs into
  `develop`. (#12)

### Changed

### Fixed
