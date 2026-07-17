# 06 — Build-1 Gating Rulings

| | |
|---|---|
| **Source** | Ry's rulings, 2026-07-16 — 23 inline comments on the [Build1 imminent questions before spec docs](https://app.notion.com/p/3a0c70e5c7b4817799cae9badb5ac12e) Notion task. **Not a Loom transcript** — same precedent as [`03-mobile-build-1-scope.md`](03-mobile-build-1-scope.md), [`04-store-context-memory.md`](04-store-context-memory.md), and [`05-design-direction-rulings.md`](05-design-direction-rulings.md). |
| **Recorded** | 2026-07-16 (rulings, in writing) |
| **Summarized** | 2026-07-16 |
| **Status** | draft → under review → **settled** (2026-07-16) |

> ✅ **Settled at birth.** Every statement below is a direct Ry ruling or an explicit Ry
> delegation, delivered in writing the same day. These were the questions gating the writing
> of the build-1 planning, spec, and design documents; with them ruled, **the doc-writing
> batch is unblocked.** Re-open by adding a dated round if a future transcript or ruling
> touches these surfaces.
>
> **Why this document exists:** the gating questions were compiled from a fresh full-repo
> read (2026-07-16) and answered by Ry via Notion inline comments — none of it appears in a
> transcript. Those rulings need a pre-planning home; this is it. The same task's A1 ruling
> flipped [summary 01](01-vision-and-core-concept.md) to **settled**, so all six summaries
> are now sanctioned inputs.

## Conviction key

All points are **[DECIDED]** unless tagged otherwise. **[DELEGATED]** — Ry explicitly handed
the decision to Claude, with stated constraints. Claude's picks under a delegation are
defaults for the docs, marked as assumptions there for ratification.

---

## A — Gates & definitions

- **A1 — Summary 01 is settled.** Ry: *"flip to settled."* The settling pass is run; the
  status line and banner in [summary 01](01-vision-and-core-concept.md) now read settled
  (2026-07-16). **[DECIDED]**
- **A2 — "Build 1" ships as v1.0.0.** The two terms name the same thing; Ry: *"build 1 will
  be v1.0.0, I will be consistent from now on."* Docs use **v1.0.0** for the release and may
  keep "build 1" as the informal alias. **[DECIDED]**
- **A3 — The doc batch is `planning/` + `spec/` + `design/`; the per-site test-site build
  plans are OUT of scope.** Ry: *"the per-site test-site build is out of scope. any test site
  reference in the repository is purely for pre-planning context."* So `test-sites/01–03`
  are never written, and [`test-sites/00-overview.md`](../../test-sites/00-overview.md)
  stands as **pre-planning context only** — not a build workstream. **[DECIDED]**
- **A4 — v1.0.0 ships with Shopify and BigCommerce; WooCommerce is a future build.** Ry:
  *"build1/v1.0.0 ships with Shopify and BigCommerce. Woo will be added on a future build
  after testing with Shopify & BigCommerce is done."* This **re-stages the shipping order
  under [ADR 0001](../../decisions/0001-v1-platform-support.md)** (which keeps all three as
  supported v1 platforms in the product sense) — the doc batch carries an **amending ADR**
  recording the two-then-three staging. The adapter-as-plugin requirement is unchanged and
  is what makes this staging cheap. **[DECIDED]**
- **A5 — Definition of done, confirmed as proposed:** Ry runs the full loop — connect,
  single-PDP edit, publish, judge, version history, metrics baseline, one bulk run with
  staged rollout, an external-source watch, and a mobile revert — against the test stores,
  with free and paid paths both working. **[DECIDED]**

## B — Account, identity & money plumbing

- **B1 — Users and seats belong to each STORE, not the account.** Ry: *"users belong to each
  store, which is honest to how our costs scale. the 'account level' is purely for convenient
  switching between stores without logging out of PDPD."* Consequences: seat bands, admin
  role, tiers, and settings are all **per-store**; the account is a thin identity layer for
  store switching; stores under one account can sit on different tiers. **[DECIDED]**
- **B2 — pdpd login is email+password or Google OAuth.** (The store connection keeps its own
  store-email authentication per summary 01 R3 — two different identities.) **[DECIDED]**
- **B3 — Billing runs on Stripe.** *"Stripe works fine. We will figure out workarounds for
  each platform's requirements as needed"* — i.e. platform billing-rail constraints (e.g.
  Shopify App Store rules) are handled as they arise, not designed around up front.
  **[DECIDED]**

## C — Architecture

- **C1 — v1.0.0 can be single-tenant.** Multi-tenant SaaS is not a v1.0.0 requirement. Ry
  also confirmed the test-instance read: **the full stack must run locally/self-contained
  with one overridable data directory + port** (the SOP seam), beside the Azure deployment.
  **[DECIDED]**
- **C2 — Backend is Python; the rest of the stack is Claude's call.** Constraint: *"choose a
  stack that is known to play nice with Shopify and e-commerce in general."* Claude brings
  the full recommendation with [`spec/02-technical-architecture.md`](../../spec/02-technical-architecture.md)
  → ADR. **[DECIDED (Python) / DELEGATED (rest)]**
- **C3 — Postgres is the sole primary datastore** — accounts, version store, metrics events,
  job queue — unless the spec argues otherwise. Consistent with
  [ADR 0002](../../decisions/0002-version-control-storage.md). **[DECIDED]**

## D — Planning-doc specifics

- **D1 — Write `05-pricing` now**, carrying the ruled structure with the placeholder numbers
  ($10/$25/$150 + the rebate ladder) explicitly flagged as placeholders-pending-simulator.
  The [financial simulator](../../../tools/financial-simulator/PLAN.md) still settles the
  real numbers later. **[DECIDED]**
- **D2 — Judge-efficiency NFR: Claude proposes the numbers as marked assumptions** (e.g. a
  tier-1 escalation-rate ceiling and/or $/page-judged target) for Ry to ratify. **[DELEGATED]**
- **D3 — Other NFR targets (single-PDP loop latency, bulk throughput, uptime): Claude
  proposes marked assumptions.** **[DELEGATED]**
- **D4 — The internal metric set is ruled.** pdpd tracks, for itself:
  1. **# of stores signed up**
  2. **total # of published PDPs**
  3. **average logins per day**
  4. **total revenue through SKUs pdpd has published**
  5. **average % change of published PDPs, before pdpd touched them vs. after, over a 90-day
     window**
  6. **average user session length**

  → [`planning/07-success-metrics.md`](../../planning/07-success-metrics.md). The "single
  metric that says v1 is working" remains Claude's to propose from this set. **[DECIDED]**
- **D5 — Go-to-market rulings:**
  - **(a)** A Shopify App Store **listing is post-build-1** *provided* the app works for Ry's
    test store without app-store approval; **developer approval at minimum is a build-1
    requirement** to make the connection work.
  - **(b)** The launch beachhead is **Shopify**.
  - **(c)** The **ROI-calculator page is a build-1 deliverable**; the **marketing site is out
    of scope**. **[DECIDED]**

## E — Spec-doc specifics

- **E1 — Spec 06 is the internal frontend↔backend contract only; a public integrator API is
  later.** **[DECIDED]**
- **E2 — Anti-abuse guardrails go in on free AND all paid plans** — bot-signup detection,
  concurrency limits, extreme fair-use throttles — sized so no honest human hits them, and
  **editable by Ry in a config file or admin interface.** This coexists with "truly
  unlimited" as product policy: the guardrails are safety, not quota. **[DECIDED]**
- **E3 — Retention on disconnect / account deletion:** keep the deleted account's/store's
  data **up to 6 months**, purely so a customer can retrieve lost data; **purge at 6
  months**. A **purge-on-request is honored but not openly offered**. Public copy states
  data is *"automatically purged"* **without stating a date**; the actual period lives in
  the terms. → [`spec/08-security-and-compliance.md`](../../spec/08-security-and-compliance.md).
  **[DECIDED]**
- **E4 — The "draft" collision is resolved:**
  - saved unpublished PDP version = **"draft PDP"**
  - saved bulk setup = **"saved bulk action"**

  Together with **WIP PDP** (summary 05 §1) the three formerly-colliding objects now have
  distinct names; all docs and UI copy follow. **[DECIDED]**

## F — Design-doc specifics

- **F1 — The bulk-queue proposal (Shopify Plus mirror) and the Version Manager sketch are
  delivered inside [`design/04-key-flows.md`](../../design/04-key-flows.md) as part of the
  doc batch** — not as standalone proposals awaiting a separate ruling. **[DECIDED]**
- **F2 — The connection-proof fallback on WooCommerce/BigCommerce is accepted** — where
  native reporting is thinner than Shopify's 90-day-revenue best-seller proof, degrade
  gracefully (best seller by units, or a catalog signal). Closes the open question in
  [summary 05 §11](05-design-direction-rulings.md). **[DECIDED]**
- **F3 — Petey ships with an avatar placeholder** — the persona is text-first in build 1,
  with a reserved slot for a visual identity later. **[DECIDED]**

## ADR follow-ups this creates

Carried into the doc batch (Ry saw the note on the task without objection, plus A4's new one):

1. **Azure as the cloud** — summary 01 Q30 (R7): *"graduates into an ADR."*
2. **BigCommerce test-site subdomain move** — accepted 2026-07-15; the
   [test-sites overview](../../test-sites/00-overview.md) says it *"still deserves an ADR."*
3. **v1.0.0 platform staging (Shopify + BigCommerce first, Woo later)** — amends the
   shipping order under [ADR 0001](../../decisions/0001-v1-platform-support.md) (A4 above).

## Scope calls

| In v1.0.0 | Deliberately out (v1.0.0) | Later / maybe |
|---|---|---|
| Shopify + BigCommerce adapters (A4) | WooCommerce adapter (A4 — future build) | WooCommerce adapter, after Shopify/BigC testing |
| Single-tenant deployment allowed (C1) | Multi-tenant as a requirement (C1) | Multi-tenant SaaS |
| Stripe billing (B3) | Platform-specific billing rails designed up front (B3) | Per-platform billing workarounds as needed |
| ROI-calculator page (D5c) | Marketing site (D5c) | Shopify App Store listing (D5a — post-build-1) |
| Anti-abuse guardrails, Ry-editable (E2) | Per-site test-site build plans (A3) | Public integrator API (E1) |
| Shopify developer approval for the test store (D5a) | | Petey visual identity (F3 — placeholder now) |

## Notable verbatim

> "users belong to each store, which is honest to how our costs scale. the 'account level'
> is purely for convenient switching between stores without logging out of PDPD." *(B1)*

> "build1/v1.0.0 ships with Shopify and BigCommerce. Woo will be added on a future build
> after testing with Shopify & BigCommerce is done" *(A4)*

> "python backend, the rest up to your decision. choose a stack that is known to play nice
> with shopify and e-commerce in general." *(C2)*

> "yes absolutely put in guardrails on free and all plans, which are editable in a config
> file or interface for me." *(E2)*

> "we will state that data is automatically purged without stating a date, and put the
> actual length of time in the terms." *(E3)*

## Open questions & contradictions

- [ ] _(none — all 23 gating questions were ruled 2026-07-16; the delegated items (C2 stack,
  D2/D3 NFR numbers) resolve as marked assumptions inside the docs they belong to)_
