# Key Flows

> **Status:** placeholder — not yet written.
> **Built from:** the settled pre-planning-summary-docs in [`docs/pre-planning/summaries/`](../pre-planning/summaries/), plus the reference material in [`references/`](references/).
> **Blocked on:** the first transcripts, summaries, and design references.

## Purpose

The screens, in order, for the journeys that matter. A flow is not done until its failure and empty states are drawn.

## To cover

- [ ] Connect a store (URL or repo) and first ingest — **ruled**: blocking wizard, very basic steps, navy-dark, preemptive "why connect" copy (plagiarism gate · read-only until first publish · reporting access), 90-day best-seller connection proof → catalog-dimension agent flow ([summary 05](../pre-planning/summaries/05-design-direction-rulings.md) §6)
- [ ] Ask for a change in natural language, review it, apply it — before/after + diff policy ruled ([summary 05](../pre-planning/summaries/05-design-direction-rulings.md) §2–3)
- [ ] Bulk operation across a large slice of the catalog — queue design delegated to Claude ([summary 05](../pre-planning/summaries/05-design-direction-rulings.md) §7)
- [ ] Roll back a change — Version Manager ruled end-to-end: pdpd-changed-only list, always-a-dropdown of versions incl. baseline, Preview/Revert + confirm + invisible safety judges, 3-dot → metrics / edit-this-draft ([summary 05](../pre-planning/summaries/05-design-direction-rulings.md) §4)
- [ ] The mobile flows — check catalog metrics on the road; browse a PDP's versions and open the live page; fix a teammate's setting remotely; spot a bad batch in the activity log and **revert it from the phone** ([summary 03](../pre-planning/summaries/03-mobile-build-1-scope.md))
- [ ] Context-memory flows ([summary 04](../pre-planning/summaries/04-store-context-memory.md)): admin sets/edits the store-level AI context in admin settings; a user edits their own store-user-level context from inside their PDPD editing session; the session **reminds the user that a non-blank store-user-level context exists** (surface/placement is the design call — indicator at session start [PROPOSED])
- [ ] Failure, empty, and loading states for each of the above

## Open questions

- [ ] _(none recorded yet)_
