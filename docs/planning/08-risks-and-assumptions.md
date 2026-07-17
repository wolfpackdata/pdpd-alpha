# Risks & Assumptions

> **Status:** **written** — v1.0.0 planning batch, 2026-07-16.
> **Built from:** the settled pre-planning-summary-docs (01–06), the
> [competitive research](../research/pdp-nl-editor-competitive-research.md), the
> [preservation-judge research](../research/preservation-judge-technique.md), and ADRs
> 0001–0009.

## Purpose

Everything we are betting on that could be wrong. Named early, revisited often. Each
assumption carries the way we would falsify it; each risk carries a mitigation and an
early-warning signal.

## 1. Assumptions the product rests on

| # | Assumption | How we would falsify it | If false |
|---|---|---|---|
| A1 | **The judge can be deterministic-first and still catch what matters.** Tier 1 resolves ~95%+ of pages without a model call, at ~zero cost, with zero false negatives on the hard-fail classes. | Golden-set regression: seed pages with every hazard class ([judge research §2](../research/preservation-judge-technique.md)); measure escalation rate and misses on the test storefronts. | The unit economics of bulk and the skipped-page absorption both break — this is the single biggest technical bet. |
| A2 | **The containment check is reliable across real themes.** Normalized fuzzy matching distinguishes "field renders" from "builder renders" and from "headless — can't verify," with thresholds that tune stably. | Run it against the three storefronts + a sample of real themes; count false refusals and false passes. | Page-builder refusal and free-tier verification — two load-bearing gates — get noisy; free-tier metrics baselines poison. |
| A3 | **The 3× productivity multiplier.** The entire ROI case (and the calculator's headline) rests on Ry's estimate. | pdpd's own telemetry: hours-in-tool vs. pages published, once a prototype exists (Q46). | The sales math weakens but doesn't die — the capacity-gain framing and the burst case survive smaller multipliers. |
| A4 | **The burst converts to an annuity.** The month after a catalog is clean, the scheduled source watch + media enrichment + metrics keep the subscription worth paying (Q47's answer). | Cohort behavior of the earliest whales: publishes and logins in months 2–6 after a burst. | Churn-after-burst; pdpd becomes a one-time cleanup service and the meter was the whole relationship. |
| A5 | **Platform reports are mirrorable exactly.** Metrics fidelity ("matches what the merchant sees") is achievable from the APIs on both v1.0.0 platforms. | Build-time verification against the test stores; BigCommerce's thinner reporting is already flagged (F2 fallback). | The differentiator (provable ROI) degrades to approximate ROI — a positioning problem, not just a bug. |
| A6 | **The free tier's cost stays affordable.** Truly-unlimited free editing, with the judge on every edit, is carried by heuristics-first economics + anti-abuse guardrails. | Watch cost per free store per month against tier-1 escalation rates and abuse-throttle hits. | Guardrail tuning (Ry-editable by design) or free-tier feature shape gets revisited — the free line itself is worth defending. |
| A7 | **Developer approval is enough to launch on Shopify** — the app works for real stores without an App Store listing (summary 06 D5a). | Verified the moment the test store connects under a dev-approved app. | The App Store listing gets pulled forward, with its review timeline on the critical path. |
| A8 | **Pricing placeholders don't leak.** Everything built against $10/$25/$150 + $0.01/$0.005 + the rebate ladder survives those numbers changing. | The simulator run, then a Ry pricing ruling. | If anything hard-codes a number, that is a build bug — the structure is ruled, the numbers are not. |
| A9 | **Single-tenant is acceptable for v1.0.0 operations** (summary 06 C1) and the store-boundary isolation inside it is enough. | First security review; first multi-store account behaving badly. | Multi-tenant work pulls forward — the store-as-tenant data model (ADR 0002) is the seam that keeps this cheap. |

## 2. Competitive risks — both flanks, plus the substitute

| Risk | Signal to watch | Mitigation |
|---|---|---|
| **Platform natives commoditize the wedge** — Sidekick et al. get safe, provable, layout-aware editing (research §2) | Shopify editions announcements; Sidekick shipping preservation-style guarantees or CSS-faithful preview | The cross-platform position (natives never ingest a competitor's store), the provable deterministic guarantee, and the ROI/version-control record — the parts a bundled assistant has no incentive to build. |
| **Content tools add layout/CSS awareness** — Describely/Hypotenuse grow up (research §3) | Their changelogs; "page-aware" marketing | pdpd's moat is write-back safety + version control + ROI, not generation quality. Keep the judge and the paper trail ahead of the copy tools' reach. |
| **The DIY substitute** — developer + coding agent + repo approximates the product (research §9) | Commerce-specific MCP servers / agent skills gaining traction | pdpd's user is the non-developer (the ICP has no developer in the loop); price under the cost of developer time; watch, don't chase. |
| **Marketplace-native AI expands** onto the owned-site turf (research §13) | Amazon/Walmart tooling reaching DTC storefronts | Out of scope by design; revisit only as a future connector. |

## 3. Technical risks

| Risk | Mitigation | Early warning |
|---|---|---|
| **A publish that breaks a live store** — the existential risk | The four hard constraints; fence-and-mask; deterministic judge with fail-closed unknowns; read-back after write with auto-revert; staged rollout; full-run revert at no cost | Judge soft-fail rates rising; any post-publish read-back failure — each one is a near-miss to be investigated |
| **The platform mangles what we preserved** (e.g. Shopify admin strips custom elements) | Read-back manifest check after every write; revert on mismatch (judge research §3) | Read-back deltas per platform version |
| **Catalog scale surprises** — million-SKU behavior only shows at a million | Nothing O(catalog) in the design; template clustering; queue/resume/rate-budget architecture specced now, exercised progressively | Bulk-run wall-clock and cost curves as batch sizes grow |
| **Agent failure modes** — confident errors at scale, off-brand output, layout restructuring (research §11) | Evidence gate before any fan-out; pre-flight divergence bucketing; context-memory guardrails (admin wins); exactly-as-live preview so a human sees the truth | Flag-and-skip bucket composition; revert frequency |
| **Platform API drift / rate limits** | Adapter isolation (ADR 0001); pinned API versions with build-time verification lists (ADRs 0003/0004) | Adapter conformance suite failures on version bumps |
| **Ingestion legality** — scraping/ToS exposure on external sources | ADR 0004's posture (single attested URL, no crawl, blocklist, attestation); **counsel review is tracked as [#8](https://github.com/wolfpackdata/pdpd-alpha/issues/8) and required before operating** | A source block, a C&D, or counsel's read changing |
| **Judge false sense of safety** — the confidence sample mistaken for the safety net | Naming: it is a *confidence sample*; the judge runs on 100%; "publish anyway" is per-product, typed, logged, never bulk | Any user-facing copy or doc that calls the sample a QA gate |

## 4. Market/scope risks already priced in (named, accepted)

- **Refusing page-builder stores removes a real slice of the paid market** — accepted; they
  are routed to the free clipboard path (summary 01 R4). Watch: refusal rate at onboarding.
- **Rejecting the enterprise segment is a revenue choice** — no SSO/SOC 2/procurement in
  v1.0.0 (summary 01 §3). Watch: inbound enterprise asks (also ADR 0001's revisit trigger).
- **Woo merchants wait a build** (ADR 0007) — accepted to concentrate testing. Watch:
  WooCommerce-specific demand volume.
- **The burst's meter revenue ends by design** — the model must never assume it recurs
  (summary 01 §10.10; the simulator deliberately blends it).

## 5. Standing review

**[ASSUMPTION — process]:** this document is re-reviewed at every milestone boundary in
[`04-roadmap.md`](04-roadmap.md), and any risk that fires gets a dated entry rather than an
edit-in-place, matching the repo's append-only habits.

## Open questions

- [ ] _(none — each row above carries its own watch condition)_
