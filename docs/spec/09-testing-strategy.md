# Testing Strategy

> **Status:** placeholder — not yet written.
> **Built from:** the settled pre-planning-summary-docs in [`docs/pre-planning/summaries/`](../pre-planning/summaries/).
> **Blocked on:** the first Loom transcripts and their summaries.

## Purpose

How we prove pdpd works before a merchant's live catalog is the thing that finds out it doesn't.

## To cover

- [ ] The test pyramid, and what lives at each level
- [ ] Fixture strategy — synthetic catalogs at realistic scale
- [ ] Agent output evaluation (golden sets; regression when prompts change)
- [ ] Write-back testing against sandbox stores, per platform
- [ ] The full local suite that gates every PR (see the root CLAUDE.md)
- [ ] The CI workflow on PRs into develop
- [ ] Mobile acceptance criteria — each mobile function (reporting, team settings, PDP/version browsing, jobs log, revert) validated at phone viewports, and the test-site build plans include a phone-viewport pass per platform ([summary 03](../pre-planning/summaries/03-mobile-build-1-scope.md))

## Open questions

- [ ] _(none recorded yet)_
