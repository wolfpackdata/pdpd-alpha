# Development timeline

An **append-only** project-management log of how pdpd got built. One entry per notable merge,
added at merge time when the merge earns one — trivial merges are skipped.

> **This is not documentation.** Never read it as a source of truth about how pdpd works;
> facts live in the spec, the ADRs, and the code. Never revise a past entry — the timeline is
> a historical record, and a corrected history is a useless one. It is distinct from
> [`../CHANGELOG.md`](../CHANGELOG.md), which is per-version and authoritative about what
> shipped.

---

## 2026-07-11 — Repository stood up

Repo created (`wolfpackdata/pdpd-alpha`, private), bootstrapped to the Wolfpack GitHub SOP,
and seeded with the documentation tree for the pre-planning → planning → specification
workflow. Branch protection could not be applied — GitHub rejects it for private repos on the
free plan — so never-commit-directly to `main`/`develop` is convention here, not enforcement.

Two pieces of background research were already in hand and were committed as-is: the PDP
competitive landscape, and the v1 platform-support justification. The latter was promoted to
[ADR 0001](../docs/decisions/0001-v1-platform-support.md) — Shopify, WooCommerce, and
BigCommerce in v1; Adobe Commerce deferred until a paying enterprise customer pulls it forward.

Next: Ry records Loom walkthroughs of the application; Claude turns them into
pre-planning-summary-docs; those get edited in conversation and become the input to every
planning, spec, and design document. Nothing downstream gets written before then.
