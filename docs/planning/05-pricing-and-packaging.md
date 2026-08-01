# Pricing & Packaging

> **Status:** **written** 2026-07-16; **pricing ruled 2026-07-17.** The
> [financial simulator](../../tools/financial-simulator/PLAN.md) has run (§10) and Ry ruled the
> launch numbers: **subscriptions $10/$25/$150 and the meter kept as-is; the usage-rebate ladder
> capped at 25%.** These are **ruled launch values — explicitly adjustable after the v1 build**
> as real assumptions (AI cost/edit, tier mix, conversion) firm up; the input-grounding research
> is deferred post-v1 (Ry, 2026-07-17). No dollar figure below is a placeholder-pending-simulator
> any longer.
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
cost and risk: post-to-site and bulk. **Billing runs on the rail the merchant arrived through:
Stripe for direct signups, Shopify's native Billing API for Shopify-sourced merchants**
([ADR 0012](../decisions/0012-shopify-native-billing.md), superseding summary 06 B3's
one-rail assumption). One platform's rail is therefore now designed for rather than handled as
it arises; the rest still are.

> ⚠️ **Amended 2026-07-31 — two rulings land on this document
> ([ADR 0012](../decisions/0012-shopify-native-billing.md) ·
> [ADR 0013](../decisions/0013-paid-first-and-write-at-install.md)), and neither changes a
> price.**
> - **The rail split is an implementation of this model, not a change to it.** Tiers, meter,
>   seat bands, and the rebate ladder are **identical on both rails** — if they ever diverge,
>   pdpd's pricing page stops being true for half its users.
> - **pdpd builds the paid product first**, and the **free tier is deferred** (§3 below): its
>   terms stand as written, but it is not what v1.0.0 is built and gated on, and on Shopify a
>   read-only install is not currently possible at all.
> - **Not modeled in §10's simulator:** Shopify takes a **revenue share** on Shopify-sourced
>   revenue. The ruled launch numbers were set without it, so blended margin on that path is
>   lower than §10 shows by whatever the current terms are — a **verify-at-build** input, not a
>   re-pricing.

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

### Free — forever · **deferred, not cancelled ([ADR 0013](../decisions/0013-paid-first-and-write-at-install.md))**

> **What "deferred" means here.** The terms below stand as ruled and nothing in them is
> withdrawn — but **v1.0.0 is built and gated on the paid product**, and the free tier is not
> designed around until Ry settles its shape. On **Shopify specifically it is not currently
> deliverable at all**: installing pdpd there grants write, so "connected but read-only" is not
> a state the platform can be in. Whether it returns via entitlement-gating inside this app or a
> **second, read-only Shopify listing** is open. It remains available on **BigCommerce**, where
> the write grant is still a separate consent.
>
> ⚠️ **Terminology to settle with Ry:** the direction was given as *"the free trial version"*,
> which merges **two different things** — this forever-free read-only tier, and the once-ever
> **30-day tier-3 trial** (§4). They defer differently: the trial is a paid-product mechanic and
> could ship with v1.0.0; the free tier is the one blocked by the Shopify grant.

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

All three unlock write access, post-to-site, and bulk. **No annual option.** *(Write access is
gated by pdpd's entitlement in every case. Whether the platform grant behind it is a second,
explicit authorization — BigCommerce, WooCommerce — or comes with the install — Shopify, [ADR
0013](../decisions/0013-paid-first-and-write-at-install.md) — is a platform mechanic, not a tier
distinction.)*

| | Subscription | Seats (per store) | Meter | Credits |
|---|---|---|---|---|
| **Tier 1** | $10 /store/mo | up to 5 | $0.01 /PDP published | pre-buy at 25% off |
| **Tier 2** | $25 /store/mo | up to 20 | $0.01 /PDP published | pre-buy at 25% off |
| **Tier 3** | $150 /store/mo | unlimited | $0.005 /PDP published | monthly allotment included + pre-buy 25% off |

**Ruled launch values (Ry, 2026-07-17)** — the simulator's first run (§10) validated the
structure as viable at these figures and Ry kept them. Adjustable after v1 as assumptions firm
up. The ruled **structure** is unchanged: flat per store, seat-banded, meter on bulk, tier 3 as
a step-change (unlimited seats, cheaper meter, included allotment, add-on bundled).

**Store-scoped everything** (summary 06 B1): seats, admin roles, tiers, and settings are all
per-store; the account is a thin identity layer for switching; stores under one account can
sit on different tiers.

### The add-on

**External source context: $10 per store per month, bundled into tier 3** (ruled, summary 02
§10; adjustable post-v1). Paid-only. Detection (scheduled watches, "look for changes now") is included in the
add-on subscription — never metered per check; an approved publish meters normally. The two
never stack on one event.

## 4. Volume: bundles in, rebates out

Large catalogs must not be punished for being large (summary 01 R4):

1. **Credits sell in larger increments at deeper discounts** — 25% off is the floor; bundle
   sizes for deeper discounts are set post-v1.
2. **A monthly usage rebate, paid in credits — ruled ladder (Ry, 2026-07-17):** 10k credits/mo
   → 10% back · 100k → 15% · 500k+ → **25% (the cap)**. The originally-floated **1M → 75% step
   is retired** — the simulator proved it gross-margin negative (§10), so it survives only as a
   named adversarial scenario in the tool (`whale-75-rebate`, `all-of-it`), never as a price.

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

User-set daily/monthly caps (defaults: $50 T1/T2, $100 T3 — ruled R3, adjustable post-v1;
never zero, never unset);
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
- **An outcome previously unavailable at any price.** The million-SKU burst: ~$8,000 once
  (illustrative, summary 01 §10.10) for a clean catalog whose manual alternative (~250,000
  hours) nobody would ever authorize.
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

**1 — The structure survives at these figures.** Across the realistic scenarios the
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

**Ry's rulings (2026-07-17):**
- **(a) Launch prices kept** — $10/$25/$150 and the meter stand as the launch values.
- **(b) Rebate ladder capped at 25%** — the 1M→75% step retired; adversarial-scenario-only in
  the tool.
- **(c) Input-grounding research deferred post-v1** — *"some assumptions could change and all
  these numbers are variables that can be adjusted."* So the launch numbers are ruled but
  explicitly provisional; they get re-run against measured AI cost, real tier mix, and observed
  conversion once the v1 edit loop exists.

## Open questions

- [x] ~~The real numbers.~~ **Ruled 2026-07-17** (§10): prices kept, rebate capped at 25%.
  The numbers are launch values, adjustable post-v1.
- [x] ~~Whether the 75% rebate step survives contact with our own cost per page.~~
  **Answered (§10): it does not — the realistic ladder is capped at 25%; 75% is adversarial-only.**
- [ ] **Post-v1 pricing re-run** (deferred by Ry, ruling c): re-run the simulator against
  *measured* AI cost/edit, real tier mix, and observed free→paid conversion once the v1 edit
  loop exists; adjust the launch numbers if the grounded inputs move them.
- [ ] BYO-API-key as a cost-control option for agency-ish users — precedented in market
  (research §10.7); **not** in the ruled structure, so parked unless Ry pulls it in.
