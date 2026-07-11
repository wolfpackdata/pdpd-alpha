# Technical Architecture

> **Status:** placeholder — not yet written.
> **Built from:** the settled pre-planning-summary-docs in [`docs/pre-planning/summaries/`](../pre-planning/summaries/).
> **Blocked on:** the first Loom transcripts and their summaries.

## Purpose

How the system is put together: services, boundaries, and the flow of a change from natural-language request to live page. Includes the stack decision and what it buys us.

## To cover

- [ ] System diagram — ingestion, normalization, agent, review, write-back, measurement
- [ ] Stack decision (frontend, backend, datastore, queue/worker) and its rationale (record as an ADR)
- [ ] How a single request travels the system end to end
- [ ] Scale strategy for million-page catalogs (batching, incremental sync, cost control)
- [ ] Isolated-profile test instance — see 07-test-instance.md (required, not optional)
- [ ] Deployment topology and environments

## Open questions

- [ ] _(none recorded yet)_
