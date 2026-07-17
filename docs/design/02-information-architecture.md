# Information Architecture

> **Status:** placeholder — not yet written.
> **Built from:** the settled pre-planning-summary-docs in [`docs/pre-planning/summaries/`](../pre-planning/summaries/), plus the reference material in [`references/`](references/).
> **Blocked on:** the first transcripts, summaries, and design references.

## Purpose

How the product is organized: what the merchant sees first, how they get to a page among millions, and where each capability lives.

## To cover

- [ ] Top-level navigation and the mental model behind it
- [ ] Catalog browsing and search at million-page scale — **ruled**: topbar omnibox; paste-the-public-URL = no-click straight-to-load (primary), stored-identifier search secondary ([summary 05](../pre-planning/summaries/05-design-direction-rulings.md) §5)
- [ ] Where each capability lives (fix, generate, optimize, categorize, test, measure, history)
- [ ] The natural-language surface: is it a page, a panel, or omnipresent?
- [ ] Review-and-approve queue placement — it is a primary surface, not a modal; build 1's single-PDP review story = chat diff-card + carousel/side-by-side, **no in-preview diff** ([summary 05](../pre-planning/summaries/05-design-direction-rulings.md) §3); bulk queue delegated to Claude, Shopify Plus bulk actions as the mirror ([§7](../pre-planning/summaries/05-design-direction-rulings.md))
- [ ] The mobile view's own IA — login → reporting · team settings (admin) · PDP browser · jobs/activity · revert; a distinct limited surface, **not** the desktop panels collapsed ([summary 03](../pre-planning/summaries/03-mobile-build-1-scope.md), [ADR 0005](../decisions/0005-mobile-support.md))

## Open questions

- [ ] _(none recorded yet)_
