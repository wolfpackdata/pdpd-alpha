# Pricing & Packaging

> **Status:** **written** — v1.0.0 planning batch, 2026-07-16, per the D1 ruling: *write it
> now, carrying the ruled structure, with the placeholder numbers explicitly flagged.*
> ⚠️ **Every dollar figure in this document is a placeholder pending the
> [financial simulator](../../tools/financial-simulator/PLAN.md)** — the structure is ruled;
> the numbers are not a pricing decision and nothing may cite them as one.
> **Built from:** [summary 01 §10](../pre-planning/summaries/01-vision-and-core-concept.md#10-business-model) ·
> [summary 02 §10](../pre-planning/summaries/02-external-source-context.md#10-business-model) ·
> [summary 06 B/D](../pre-planning/summaries/06-build1-gating-rulings.md) ·
> [competitive research §10](../research/pdp-nl-editor-competitive-research.md).

## Purpose

How pdpd charges. The competitive research is emphatic: per-conversation pricing failed in
market, GMV revenue-share is the enterprise norm and is resented, and hidden AI-cost
pass-through breeds distrust. Those are constraints, not suggestions.

## 1. The model in one paragraph

**A forever-free read-only tier, and paid tiers defined by write access**, priced **flat per
store** (never per account, never by GMV), seat-banded, with a **usage meter on bulk** whose
unit is *one PDP successfully published*. The paid line sits precisely where pdpd takes on
cost and risk: post-to-site and bulk. Billing runs on **Stripe** (summary 06 B3); platform
billing-rail constraints are handled as they arise, not designed around up front.

## 2. The unit of value — the meter

**One PDP successfully published in a bulk run.** Nothing else ticks: not the pre-flight
read, not a flagged-and-skipped page, not the confidence sample. A 100-listing run that
buckets 12 bills 88 units. The invoice line reads *"88 PDPs published"* — predictable,
verifiable against the merchant's own store, and never in need of a definition. This is the
direct lesson of Salesforce's failed `$2/conversation` (research §10).

**We eat the skipped-page cost — no floor, no minimum, no skipped-page fee.** The exposure
is an engineering problem (the heuristics-first judge), not a billing one; charging for a
skip would bill the user for the safety feature at the moment it protected them
(summary 01 §10.4, R4).

## 3. Tiers

### Free — forever

| | |
|---|---|
| Store connection | **Required** (read scope) — no anonymous mode |
| Seats | Up to **5**, on **1 store** |
| Edits | **Truly unlimited** — no quota, no rate limit |
| Hand-off | Clipboard, one page at a time; no bulk, no CSV, no export |
| Preservation judge | Yes — warning, not gate |
| Version history | Yes — verified by the containment check |
| Metrics | Revenue/units/traffic · trailing 30 · SKUs sold in trailing 30 days + every pdpd-published SKU · Δ% vs. baseline |

Free differs from tier 1 by exactly one thing: the ability to touch your store. "Unlimited"
is product policy; the **anti-abuse guardrails** (bot-signup detection, concurrency limits,
extreme fair-use throttles — on free *and* all paid plans, Ry-editable) are safety, not
quota (summary 06 E2).

### Paid — three tiers, month-to-month, per store

All three unlock write access (behind a second, explicit authorization), post-to-site, and
bulk. **No annual option.**

| | Subscription ⚠️ | Seats (per store) | Meter ⚠️ | Credits |
|---|---|---|---|---|
| **Tier 1** | $10 /store/mo | up to 5 | $0.01 /PDP published | pre-buy at 25% off |
| **Tier 2** | $25 /store/mo | up to 20 | $0.01 /PDP published | pre-buy at 25% off |
| **Tier 3** | $150 /store/mo | unlimited | $0.005 /PDP published | monthly allotment included + pre-buy 25% off |

⚠️ Placeholders (R3, set to be modeled). What is **ruled** is the structure: flat per store,
seat-banded, meter on bulk, tier 3 as a step-change (unlimited seats, cheaper meter,
included allotment, add-on bundled). **The simulator's first run (§10, 2026-07-17) validates
this structure as viable at these figures** — but the numbers stay ⚠️ pending Ry's pricing
ruling and the input-grounding research the simulator's own defaults still need.

**Store-scoped everything** (summary 06 B1): seats, admin roles, tiers, and settings are all
per-store; the account is a thin identity layer for switching; stores under one account can
sit on different tiers.

### The add-on

**External source context: $10 ⚠️ per store per month, bundled into tier 3** (summary 02
§10). Paid-only. Detection (scheduled watches, "look for changes now") is included in the
add-on subscription — never metered per check; an approved publish meters normally. The two
never stack on one event.

## 4. Volume: bundles in, rebates out

Large catalogs must not be punished for being large (summary 01 R4):

1. **Credits sell in larger increments at deeper discounts** — 25% off is the floor; bundle
   sizes and rates are the simulator's job. ⚠️
2. **A monthly usage rebate, paid in credits:** 10k credits/mo → 10% back · 100k → 15% ·
   500k → 25% · 1M+ → **75%**. ⚠️ All placeholders; the 75% step is a **named adversarial
   scenario** (it plausibly prices the biggest catalogs below cost) and stays in the
   simulator as a stress test, not a proposal (summary 01 R5). **The simulator now confirms
   the 75% step is a loss-maker** (§10): recommend capping the realistic ladder at the 25%
   (500k) step and keeping 75% only as the stress scenario.

**Credits never expire** (ruled, not placeholder). The balance is a permanent liability;
`breakage_rate = 0` by policy; *"your credits never expire"* belongs on the pricing page.

## 5. The ladder — free → trial → paid

1. Every account starts free; onboarding recommends staying there.
2. The user pulls the **30-day tier-3 trial** themselves; the offer never expires and is
   **once per account, forever** — never re-offered.
3. The trial waives the subscription, not the meter.
4. **No card to start the trial; a card is required to run bulk**, with the cost estimated
   before commit.
5. **Downgrade keeps everything** — versions, originals, paper trails, metrics. They lose
   abilities, not the record.

## 6. Spend controls (a product surface, not a billing afterthought)

User-set daily/monthly caps (defaults ⚠️: $50 T1/T2, $100 T3 — never zero, never unset);
today's spend always on-screen; a Usage section in settings; and the pre-run breach
**forecast** with three doors — pre-buy at 25% off (the CTA), run-as-far-as-allowed (the
remainder returns as a saved bulk action), or save-and-go-get-approval. **Caps are the
user's accident brake and must never be modeled as revenue ceilings** — the simulator does
not model caps at all, deliberately (summary 01 §10.7).

## 7. Value anchors — what the merchant compares us against

- **A payroll line, not a SaaS bill.** The 20-store case: $3,000/mo of subscription against
  $38,700/mo of PDP wages; ~$22,700/mo released at 3× throughput. pdpd's price is ~13% of
  the value released (summary 01 §10.9). The 3× multiplier is an estimate until our own
  telemetry replaces it (Q46).
- **An outcome previously unavailable at any price.** The million-SKU burst: ~$8,000 ⚠️
  once for a clean catalog whose manual alternative (~250,000 hours) nobody would ever
  authorize (summary 01 §10.10).
- **Market anchors** (research §8/§10): dev tickets at $200–$400/hr; content-only tools at
  $28–$230/mo; Agentforce's $125/user/mo "unlimited assistant" seat; agency redesigns at
  $3K–$10K+.

**Two revenue physics, one product:** the labor-displacement customer is ~97% subscription;
the catalog-scale customer inverts to meter-heavy — and the meter is a **burst** that ends
when the catalog is clean, while the subscription is the **annuity** (metrics, version
control, new SKUs, the scheduled source watch, media enrichment). Pricing changes must be
evaluated against both (summary 01 §10.9–10.10).

## 8. Agency / multi-store packaging

There is no separate agency SKU: multi-store is an ICP case, priced per store, survivable
because of §7's arithmetic. The account layer gives one login across stores; each store
carries its own tier, seats, caps, and credits. **[ASSUMPTION]** Cross-store credit pooling
is *not* offered in v1.0.0 (credits are store-scoped like everything else); revisit if real
multi-store customers ask.

## 9. Explicitly rejected models

| Rejected | Why |
|---|---|
| Per-conversation pricing | Failed publicly (Salesforce $2/conversation) — nobody can answer "what counts as one" (research §10) |
| GMV revenue share | Enterprise norm and resented: bills grow with sales, negotiation opacity, true-ups (research §10) |
| Hidden AI-cost pass-through | The Data Cloud "tax" pattern breeds distrust; pdpd's meter is visible and bounded instead |
| Usage-based pricing for the add-on | *"Hard to defend and messy bookkeeping"* — subscription add-on instead (summary 02 §10) |
| Metered free tier | *"You have used up your creativity this month"* is the opposite of the thesis; free is bounded by seats/stores |
| Skipped-page fees | Charging for the promise (summary 01 R4) |
| Expiring credits | Punishing people for going slowly (summary 01 R5) |
| Annual contracts | Month-to-month everywhere, ruled with the tier structure (R2) |

## 10. What the simulator says — first run (2026-07-17)

Built and run: [`tools/financial-simulator/`](../../tools/financial-simulator/) (commit
`fbcdd31`); every number below is reproducible via `node run-scenarios.js`, and each scenario
is a version-controlled JSON — so this doc's pricing is reproducible, not asserted (the
[PLAN §9](../../tools/financial-simulator/PLAN.md) reproducibility ruling). **These are
directional numbers, not a financial statement.**

**1 — The structure survives at the placeholder figures.** Across the realistic scenarios the
$10/$25/$150 + $0.01/$0.005 model reaches EBITDA breakeven and holds high gross margin:

| Scenario | Exit ARR (mo 60) | Breakeven | GM (mo 60) |
|---|---|---|---|
| base | $11.7M | m11 | 90.8% |
| conservative | $1.67M | m31 | 89.5% |
| aggressive | $92.7M | m6 | 91.4% |
| content-team (labor-displacement pole) | $9.3M | m15 | 98.6% |
| million-SKU-catalog (scale pole) | $27.4M | m2 | 68.2% |

Both ends of the ICP print. The prices are **viable** — the open question is whether to raise
them (the §7 payroll-line comparison says there is headroom), which is a positioning call, not
a survival one.

**2 — The 75% rebate top step is a proven loss-maker → cap the ladder.** `whale-75-rebate`
(one 1M-credit store at 75%) runs **−143.7% gross margin**, effective price-per-PDP below cost
for 59 of 60 months — the model flags it red, as designed. The mechanic itself is fine (the
million-SKU pole, on a survivable rebate, holds 68%); only the top step is fatal.
**Recommendation: the realistic rebate ladder tops out at ~25% (the 500k step); 75% stays a
named adversarial scenario, never a price.**

**3 — Judge efficiency is now an economic requirement, quantified.** The skipped-page cost
(Q37) scales with `escalation_rate`. At the base 0.2 it is ~1.4% of revenue (GM 90.8%); at 1.0
(`judge-escalates-always`) it jumps to ~$2.1M/yr and GM falls to **71%**; in `all-of-it` the
skipped-page line alone ($35.6M/yr) drives GM **negative**. So the D2 NFR (tier-1 resolves
≥95%, escalation ≤5% — [planning 01 §5](01-product-requirements.md)) is worth **~20 points of
gross margin**, not just tokens.

**4 — The free tier is a bounded cost.** At healthy conversion the free-tier AI line is <0.1%
of revenue; only when conversion collapses (`free-tier-runaway`) does it dominate ($3.6M/yr).
The free tier's economics rest on conversion + the anti-abuse guardrails, not on price.

**5 — The load-bearing caveat.** The ~90% margins are **contingent on the AI-cost placeholder**
(`cost_per_bulk_pdp` = $0.001, an invented default). If the real, *measured* cost is 5–10×
that, margins compress materially — and the tier mix and free→paid conversion rate are likewise
un-grounded guesses. So the simulator validates the **structure and survivability**, not the
**exact prices**. Grounding those three inputs (measurable once the edit loop exists) is the
follow-on before prices are final.

**What still needs Ry** (the pricing ruling is his by rule across the repo):
- **(a)** Confirm or adjust the launch prices $10/$25/$150 (viable as-is; headroom to raise).
- **(b)** Rule the rebate-ladder correction (cap the realistic top step; keep 75% as a stress
  scenario only).
- **(c)** Authorize the input-grounding research pass (tier mix, conversion, AI cost/edit)
  before the numbers are declared final and the ⚠️ flags come off.

## Open questions

- [ ] **The real numbers — awaiting Ry's ruling.** The simulator is built and run
  (§10, commit `fbcdd31`); the structure is validated and the rebate correction is identified.
  Ry rules (a) prices, (b) rebate cap; then (c) the input-grounding research removes the last
  ⚠️ flags.
- [x] ~~Whether the 75% rebate step survives contact with our own cost per page.~~
  **Answered (§10): it does not — recommend capping the realistic ladder at 25%.**
- [ ] BYO-API-key as a cost-control option for agency-ish users — precedented in market
  (research §10.7); **not** in the ruled structure, so parked unless Ry pulls it in.
