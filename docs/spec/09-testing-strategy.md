# Testing Strategy

> **Status:** **written** — v1.0.0 spec batch, 2026-07-16. Assumptions are marked inline.
> **Built from:** summaries [01](../pre-planning/summaries/01-vision-and-core-concept.md) /
> [03](../pre-planning/summaries/03-mobile-build-1-scope.md) /
> [06 (A3/A5)](../pre-planning/summaries/06-build1-gating-rulings.md); the
> [judge research](../research/preservation-judge-technique.md); [spec 07](07-test-instance.md);
> the [test-sites overview](../test-sites/00-overview.md) (pre-planning context per A3).

## Purpose

How we prove pdpd works before a merchant's live catalog is the thing that finds out it
doesn't.

## 1. The pyramid

| Level | What lives there | Runs |
|---|---|---|
| **Unit** | Extractors (manifest, mask/unmask, containment normalization), bucket derivation, meter/ledger math, cap forecast, selection-rule resolution, lifetimes (drafts/media), context-cap enforcement | Every change, milliseconds |
| **Component** | The judge ladder end to end on fixture pages; adapter clients against recorded platform responses; queue semantics (resume, idempotency, SKIP LOCKED contention) | Every change |
| **Integration** | Adapter **conformance suite** against a **platform sandbox store** per platform; publish sequence (pre-read → write → read-back → commit) against sandboxes; **both billing rails** — Stripe test mode *and* Shopify Billing on a development store ([ADR 0012](../decisions/0012-shopify-native-billing.md)), including the `pdpd_cap <= shopify_capped_amount` invariant and the cap-raise re-consent round trip | PRs + nightly **[ASSUMPTION]** |
| **End-to-end** | Full flows through a **test instance** (spec 07): wizard → edit → judge → publish → version → revert → metrics; bulk with buckets/staging; free clipboard + check — **including, on Shopify, that a free-tier store cannot publish even though its stored token would allow it** ([ADR 0013](../decisions/0013-paid-first-and-write-at-install.md): entitlement, not scope, is what holds the line there); mobile flows at phone viewports | Nightly + pre-release |
| **Live-store verification** | The acceptance loop (A5) on the real storefronts — the *integration target, never the crash-test target* | Milestone gates + release |

## 2. Fixture strategy — synthetic catalogs at realistic scale

- **Generated catalogs** with controlled shape: template variants (for clustering and
  CSS-consistency bucketing), taxonomy richness (for bucket derivation), variant-heavy /
  service / mixed profiles, and deliberate pathologies (no tags, flat URLs, one template —
  the size-fallback case).
- **Scale tiers:** ~100 (the worked example), ~5,000, and a generated million-row identifier
  index for the O(catalog) assertions — scale is a requirement on the design, and the tests
  are where that claim is checked before a real million exists.
- **Hazard pages:** a seeded corpus carrying every load-bearing entity class from the judge
  research (scripts, noscript pixels, vendor mounts, shortcodes, block comments, JSON-LD,
  affiliate links, template tokens…), per platform.

## 3. Agent-output evaluation

- **Judge golden sets:** the hazard corpus × rewrite attempts. **Zero false negatives on
  hard-fail classes is a release gate.** False-positive (over-protection) rates tracked and
  tuned, never at the gate's expense — the failure asymmetry is the design (judge research).
- **Editing evals:** the canonical prompt battery (summary 01 §14) scored for constraint
  compliance (mask round-trip, no invented claims), context-memory adherence (admin-wins
  precedence probes), and structure. **Every prompt or model version change re-runs the
  full evaluation suite** before it ships.
- **Containment thresholds:** true-positive/false-refusal matrices across real themes —
  tuned on the live storefronts, frozen into regression fixtures once tuned.
- **Relevance cascade:** identifier/lexical stage accuracy on labeled source-product pairs;
  cache-hit behavior on re-runs.

## 4. Write-back testing, per platform

- **Sandbox stores** (Shopify development store; BigCommerce sandbox; later a staging
  WordPress) carry the **destructive-path testing** — anything that could corrupt a catalog
  runs here first, always.
- The **adapter conformance suite** (spec 04 §1) asserts identical interface semantics on
  every platform: identity check, field-scoped writes, read-back fidelity (including
  platform-mangling detection), media append-only positions, report reads, webhook
  handling, rule resolution.
- **Round-trip fidelity tests:** write a hazard page's mapped fields, read back, manifest
  must hold — per platform, per pinned API version; re-run on every version bump.

## 5. The live storefronts

Per A3 the per-site build plans are out of scope and test-site material is pre-planning
context; the *testing posture* they anchor is still binding
([test-sites overview](../test-sites/00-overview.md)):

- One live, transacting store per supported platform is the **integration target** for the
  acceptance loop — real themes, real apps, real consequences.
- **Rules of engagement:** no unreviewed destructive writes; snapshot before bulk; version
  control on everything; bounded blast radius; destructive paths only ever on sandboxes;
  real customer data stays out of logs and prompts.
- The safe combination for anything risky: **the test instance of pdpd pointed at a
  platform sandbox store.**

## 6. The suites and their gates

- **The full local suite gates every PR** (per the root CLAUDE.md's standing rule): unit +
  component + the sandbox-independent integration set. **[ASSUMPTION]** Target < 10 min.
- **CI on PRs into `develop`:** the same suite in a workflow (stood up with the first code,
  per CLAUDE.md); nightly adds sandbox integration + e2e + evals.
- **Release gate (v1.0.0):** the A5 acceptance loop — Ry runs connect, single-PDP edit,
  publish, judge, version history, metrics baseline, one bulk run with staged rollout, an
  external-source watch, and a mobile revert against the test stores, **free and paid paths
  both** — plus the NFR measurements against planning 01 §5 and a green conformance suite
  on both v1.0.0 adapters.

## 7. Mobile acceptance

Each mobile function — reporting, team settings (admin), PDP/version browsing, jobs +
activity log, revert (single + batch) — validated at phone viewports
(**[ASSUMPTION]** 360×640, 390×844, 430×932), plus: PWA-lite install (manifest, standalone
window), returning-login-only enforcement (no signup/connect routes reachable), the
server-side mobile write scope (revert + team settings only), and ≥44 px touch targets.
Desktop-editor mobile-width **preview** is human-judgment QA by ruling (summary 03 §6) — the
test asserts the preview renders at phone width, not visual correctness.

## 8. What is deliberately not tested in v1.0.0

Automated mobile visual QA (ruled out — preview-only human judgment); pixel-diff of PDP
renders (the judge's remit is text/links/media-links); load tests beyond the NFR targets;
penetration testing beyond a structured self-review **[ASSUMPTION — revisit before any
multi-tenant deployment]**.

## Open questions

- [ ] `[ASSUMPTION]` markers: suite budget, CI cadence, viewport set, security-testing
  depth — ratify at build.
