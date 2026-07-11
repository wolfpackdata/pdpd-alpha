# Isolated-Profile Test Instance

> **Status:** placeholder — not yet written.
> **Built from:** the settled pre-planning-summary-docs in [`docs/pre-planning/summaries/`](../pre-planning/summaries/).
> **Blocked on:** the first Loom transcripts and their summaries.

## Purpose

A factory-fresh instance of pdpd that runs beside the production instance without touching its data. Required by Ry's application-spec SOP for any app he will both use and test — and specced now rather than later, because retrofitting a data-directory seam costs far more than designing one in.

## To cover

- [ ] A single overridable data directory holding ALL mutable state (database, settings, imported catalogs, work dirs), resolved to a platform default but overridable per-process (env var or flag, e.g. PDPD_DATA_DIR)
- [ ] An overridable port/address, set per-process only — never globally
- [ ] A separate test-instance launcher alongside the normal one, using a dedicated test data dir and an alternate port
- [ ] Production and test instances must run SIMULTANEOUSLY; any already-running guard must distinguish them
- [ ] A safe reset-to-fresh path, scoped so it cannot touch the production data dir
- [ ] The same seam doubles as the test hook for automated tests
- [ ] README instructions in the end-user voice: what it is, that real data is untouched, how to start/stop/reset — plus the caution that both instances look identical, so check the port before anything destructive

## Open questions

- [ ] _(none recorded yet)_
