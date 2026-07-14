# Financial Simulator — Plan

| | |
|---|---|
| **What** | An internal, admin-only tool for experimenting with pdpd's pricing model and seeing the P&L fall out of it |
| **Who uses it** | Ry. Nobody else. Ever. |
| **Status** | **plan — approved shape, not yet built** |
| **Decided** | 2026-07-13 (form factor, growth driver, funnel dynamics, P&L lines) |
| **Blocks** | [`docs/planning/05-pricing-and-packaging.md`](../../docs/planning/05-pricing-and-packaging.md) — the subscription prices are still open ([summary 01 §10.8](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#108-still-open)), and this tool is how they get set |
| **Sources** | [summary 01 §10](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#10-business-model) — the tier structure, the meter, the trial, the downgrade rules |
| **Updated** | 2026-07-13 — **round-3 rulings**: placeholder prices ($10/$25/$150), the trial is **once per account**, and **spend caps are deliberately not modeled** ([§10](#10-round-3-rulings--2026-07-13)) |
| **Updated** | 2026-07-14 — **round-4 rulings**: **volume credit bundles and a monthly usage rebate** paid in credits, and **the judge's cost splits in two** — a token-free tier-1 pass and a model call only on escalation ([§11](#11-round-4-rulings--2026-07-14)) |
| **Updated** | 2026-07-14 — **round-5 rulings**: **credits never expire** (breakage is 0 by ruling), and **breaking the model is now a feature** — a [stress-scenario library](#38-the-stress-scenario-library--breaking-the-model-is-a-feature) that runs as regression tests ([§12](#12-round-5-rulings--2026-07-14)) |
| **⚠ Updated** | 2026-07-14 — **round-6 ruling**: **a big catalog pays in a burst, not an annuity.** The flat usage model is **wrong** and inflates every large customer; it is replaced by a **cohort burst-then-maintenance model** ([§3.5](#35-revenue), [§13](#13-round-6-rulings--2026-07-14)). **Until that is built, this tool's large-customer numbers are too high.** |

> **This is not a financial document.** It does not do accounting, cash, working capital, deferred
> revenue, taxes, or a balance sheet. It is a **directional simulator** whose job is to let Ry move
> a price and watch the shape of the business change. A real financial model comes later and is a
> different artifact. The tool itself must say so on its face — see [§8](#8-guardrails-against-being-mistaken-for-a-real-model).

---

## 1. Why this exists

The business model is settled in structure and **deliberately provisional in numbers**.
[Summary 01 §10.3](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#103-paid--three-tiers-month-to-month)
fixes three tiers, a per-PDP-published meter at $0.01 / $0.01 / $0.005, a 25%-off credit pre-buy,
and an unspecified monthly credit allotment on tier 3.

**Round 3 gave the subscriptions numbers — and gave them as placeholders, in as many words:
$10 / $25 / $150 per store per month.** They exist precisely so this tool has something to compute
against instead of a blank, and **they are not a pricing decision.** This tool's job is unchanged
and, if anything, sharper: those figures cannot be *settled* by staring at them. They get settled by
watching what they do to the P&L across five years, against a free tier that costs real inference
and returns nothing. **The simulator is where the placeholders either survive or get replaced.**

So this tool comes **before** pricing, which comes before the pricing doc, which is a v1 planning
dependency. It is not a nice-to-have that waits for pdpd to exist.

It also does one thing nothing else in the repo does: it puts a number on **[Q37](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#business-model)**,
the skipped-page exposure. §10.4 states plainly that we eat tokens on every page a bulk run
pre-flights and then refuses to touch, and bill zero for them. That is the right incentive and an
unbounded cost, and nobody knows how big it is. The simulator makes it a visible line.

## 2. Form factor

**A standalone, zero-dependency tool in this repo.** Not a route inside pdpd — pdpd doesn't exist,
and the whole point is to produce numbers the build depends on.

```
tools/financial-simulator/
  index.html          # the UI. Open by double-clicking. No server, no build step.
  engine.js           # the model. A pure function: assumptions in → 60 months out.
  ui.js               # inputs, grid, charts. Reads engine.js; holds no model logic.
  styles.css
  scenarios/
    base.json         # named, version-controlled assumption sets
    conservative.json
    aggressive.json
  engine.test.js      # node engine.test.js — no framework
  README.md           # how to run it, and what it is not
```

**Constraints that keep it simple, and are load-bearing:**

- **No build step, no npm install, no dependencies.** Classic `<script src>` tags, not ES modules —
  ES modules are blocked over `file://`, classic scripts are not. So the tool opens by
  double-clicking `index.html`, forever, with no toolchain to rot.
- **Charts are hand-rolled SVG.** Three of them, all simple. A charting library would cost a build
  step, which costs the previous bullet.
- **`engine.js` is pure and has no DOM in it.** It takes an assumptions object and returns 60 months
  of results. That is what makes it testable from node with no harness, and what stops the model
  from getting tangled in the UI.
- **Scenarios are JSON files in git.** So "the numbers we showed that investor in September" is a
  commit, not a memory.

## 3. The model

### 3.1 Time

Sixty months. **Month 1 is the current month** (July 2026), and years run from there — this is a
five-year-from-now basis, not calendar years. Flag that in the UI so a year label is never
misread.

| Displayed as | Months |
|---|---|
| Monthly grid | 1–24 |
| Annual totals column | Year 1 (1–12), Year 2 (13–24) |
| Annual rows only | Year 3 (25–36), Year 4 (37–48), Year 5 (49–60) |

The engine runs all 60 months monthly regardless; years 3–5 are an **aggregation of the same
engine**, not a separate coarser model. One engine, two display resolutions.

### 3.2 The unit is a store

**Paid tiers are priced per store; free is capped at one store [RULED 2026-07-13].** So **one
subscriber = one connected store = one subscription**, not one company. Every per-subscriber assumption below (bulk actions,
edits, seats) is per store. This is worth stating in the UI too, because it is the thing most easily
misread when reading the grid six months from now.

### 3.3 Populations

Five states, tracked monthly:

| State | Revenue | AI cost | Notes |
|---|---|---|---|
| **Free** | none | **yes — unlimited edits, judge on every one** | The cost center with no revenue against it |
| **Trial** | **metered only** | yes, at tier-3 behavior | T3 features, subscription waived, bulk still bills (§10.5) |
| **Tier 1** | sub + metered | yes | 5 seats |
| **Tier 2** | sub + metered | yes | 20 seats |
| **Tier 3** | sub + metered *above allotment* | yes | unlimited seats, included credits |

### 3.4 Monthly flow — and the order it runs in

Order of operations is where cohort models silently break, so it is specified, not left to the code:

1. **Churn.** Each paid tier loses `churn_i`. A `downgrade_share` of those churners **return to free**
   (§10.6 — they keep everything, stay connected, keep costing us inference, and remain a
   re-conversion candidate); the rest exit entirely. Free loses `churn_free` (dormancy) to nothing.
2. **Trial resolution.** Trials started last month resolve: `trial_conv` convert to paid (split by
   the tier mix), the remainder fall back to free.
3. **New free signups.** `signups_m1 × (1 + g_year)^(m−1)`, where `g` is overridable per year so
   growth can decay instead of compounding to absurdity by month 60.
4. **Trial starts.** `trial_start_rate` × the free base.
5. **Direct conversion.** `conv_rate` × the free base **net of this month's trial starts** — a user
   cannot both start a trial and convert directly in the same month. Split across tiers by the tier
   mix.

> **The two conversion inputs are one knob.** The brief asked for both a per-tier conversion rate
> *and* a tier mix summing to 100%; those multiply out to the same thing. The tool takes **one
> overall monthly free→paid conversion rate × a tier mix**, and *displays the three per-tier rates
> as derived outputs*. The mix is the input to ground in research (§9); the rate is the input to
> argue about.

**The trial is once per account, forever [RULED — R3].** Summary 01 §10.5 ¶6 previously allowed a
re-offer after 6 months; **that is retired.** This *removes* the simplification the plan's first
draft carried (a flat `trial_start_rate` on the whole free base, folding re-trials in
approximately) — but it replaces it with a real constraint the model must now respect: **the free
base is not uniformly trial-eligible.** It splits into

- **never-trialed free users** — the only pool `trial_start_rate` may draw from, and
- **spent-trial free users** — downgraded ex-trialists and ex-payers, who can *never* trial again
  and can only convert **directly**.

Tracking the two pools separately is cheap (one extra state variable) and it matters more over time
than it looks: as the free base ages, an ever-larger share of it is **trial-spent**, so a model that
applies `trial_start_rate` to the whole base **overstates trial starts — and therefore conversions —
increasingly with every month of the 60-month horizon**. The error compounds in exactly the region
of the chart Ry will be looking at. Model the two pools.

### 3.5 Revenue

**Subscription** = `Σ (subscribers_i × price_i)`. Trials contribute **zero**.

**Metered — the chain that matters:**

```
bulk_runs_per_store_month[tier]  ×  avg_pdps_per_run[tier]   =  PDPs ATTEMPTED
PDPs attempted  ×  (1 − skip_rate)                           =  PDPs PUBLISHED   ← the only thing that bills
```

We pay AI on **attempted**. We bill on **published**. The gap is Q37, and it is a first-class line in
the output.

> ### ⚠ The usage model above is WRONG, and R6 is why. [RULED — R6]
>
> `bulk_runs_per_store_month × avg_pdps_per_run` is a **flat recurring rate**. It says a subscriber
> publishes roughly the same number of PDPs every month, forever. **For a large catalog that is not
> merely imprecise — it is the wrong shape**, and it inflates the most important customer in the
> model.
>
> Ry: *"$8,000 is easily justifiable for that month's PDP processing… **it's not like they'll need to
> spend that again month after month.**"*
>
> **A merchant with a million SKUs remediates their catalog once.** That is a **$5,000 meter month**.
> The month after, the catalog is correct, and their usage collapses to new products and revisions —
> perhaps 20,000 pages, **$100**. A flat-rate model bills them $5,000 **sixty times** and reports a
> business that does not exist.
>
> **The replacement — every subscriber has a catalog, and a catalog gets consumed:**
>
> ```
> catalog_size[tier]                         # NEW: how many PDPs this store actually has
> remediation_months[tier]                   # NEW: how long the initial sweep takes (e.g. 1–3)
> catalog_churn_rate                         # NEW: % of catalog that is new/changed per month
>
> # Burst — while remediating (month 1 .. remediation_months since subscribing):
> pdps_attempted[m] = catalog_size / remediation_months
>
> # Annuity — thereafter:
> pdps_attempted[m] = catalog_size × catalog_churn_rate     # new SKUs + revisions + re-edits
> ```
>
> **This is a cohort model, not a rate model.** Each subscriber's usage depends on **how long they
> have been a subscriber**, so the engine must track months-since-signup per cohort — which it
> already does for trials, so the machinery exists.
>
> **What it will show, and the reason it has to be built before anyone quotes this tool:**
>
> - **Metered revenue is front-loaded and decays.** A cohort's meter spikes on arrival and settles to
>   a trickle. **Growth in metered revenue therefore requires new customers**, not deeper ones — the
>   opposite of the expansion story a usage meter is normally assumed to tell.
> - **The subscription is the whole annuity.** Post-burst, a whale is a **$3,000/mo subscription
>   customer with a $100 meter.** Every retention argument in the business rests on the subscription
>   being worth that on its own → [summary 01 Q47](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#business-model).
> - **Churn timing becomes lethal.** A merchant who churns **right after their burst** took the entire
>   value and left the annuity behind. The model must expose **churn-by-months-since-signup**, not a
>   flat monthly churn rate, or it will not be able to see the one failure mode that matters.
>
> **Until this is built, every large-customer number this simulator produces is too high.** Flagged
> here rather than quietly fixed, because it changes the tool's headline outputs and Ry should see it
> change.

Then, per tier:

- **T1 / T2:** every published PDP bills at list ($0.01).
- **T3:** `max(0, published − monthly_allotment)` bills at $0.005. **Volume inside the allotment earns
  nothing incremental and still costs us AI** — so the allotment is a revenue suppressor and a margin
  risk, and sizing it is one of the main things the tool exists to do.
- **Trial:** bills at the T3 rate with **no allotment** — the trial waives the *subscription*, and the
  allotment is part of the subscription. **[RULED 2026-07-13 — §9]**
- **Pre-buy:** `prebuy_share` of billable volume is bought as credits at 25% off, giving an effective
  rate of `list × (1 − 0.25 × prebuy_share)`. Without this the model bills every PDP at sticker and
  overstates usage revenue.

**Volume bundles and usage rebates. [RULED — R4]**

R4's answer to *"don't penalize the million-SKU catalog"* is two discounts stacked on the same
volume, and **the model must apply them in the right order or it will flatter itself.**

**1. Volume bundles** — the 25% pre-buy is the *floor*; larger credit bundles discount further. Model
as a **bundle-discount curve**, `bundle_discount(volume)`, defaulting to a flat 25% until Ry sets the
tiers. This replaces the fixed 0.25 above wherever `prebuy_share` applies.

**2. The usage rebate** — a **monthly** threshold check on credits consumed, returning a percentage
**as credits**:

| Credits used in a month | Rebate |
|---|---|
| 10,000 | 10% |
| 100,000 | 15% |
| 500,000 | 25% |
| 1,000,000+ | **75%** |

**The rebate is not a revenue deduction. It is a liability.** Credits returned are not cash paid out —
they are **future metered volume that will bill at zero**. So the model carries a **credit balance as a
state variable**, and the mechanics are:

```
credits_earned[m]    = rebate_pct(credits_used[m]) × credits_used[m]
credit_balance[m]    = credit_balance[m−1] + credits_earned[m] − credits_redeemed[m]
credits_redeemed[m]  = min(credit_balance[m−1], billable_volume[m])   ← redeemed before cash bills
billable_cash[m]     = billable_volume[m] − credits_redeemed[m]
```

**Three consequences the model must show, not hide:**

- **A rebate credit costs us COGS twice and revenue once.** We pay AI to produce the PDP that *earned*
  the rebate, and we pay AI again to produce the PDP the rebate *pays for* — and bill for only the
  first. The rebate's true cost is therefore **rebate % × (rate + cost_per_pdp)**, not rebate % × rate.
  **This is the line that will decide whether 75% is survivable**, and it must be its own row.
- **Breakage is ~zero, and that is a ruling, not an assumption. [RULED — R5]** **Credits never
  expire.** An unredeemed credit is a liability that never ages off the books — it evaporates only
  when an account does. So `breakage_rate` **stays 0 by default and should be hard to move**: any
  positive value is the modeler assuming customers forget to spend money we owe them, which is how
  you talk yourself into a rebate schedule you can't afford.
- **The rebate is a step function, so it creates a cliff.** A store at 999,999 credits gets 25%; at
  1,000,001 it gets 75%. Model it as a **step, not a slope**, because that's what was ruled — and then
  look at the chart, because the cliff is the argument for making it a slope.

> **The flag, stated once and loudly.** At the 1M tier a T3 store pays $0.005, pre-buys at −25%
> (**$0.00375**), and is handed **75% back** — an effective **~$0.0009 per published PDP**, against an
> AI cost we have to pay on **every attempted** page. **Unless `cost_per_bulk_pdp` lands under about a
> tenth of a cent, the largest catalogs in the business are gross-margin negative** — the precise
> opposite of the ruling's intent, which was to *reward* them.
>
> **The 75% tier is a deliberate stress test. [R5]** Ry set it *to break the model on purpose* —
> *"I'm a seasoned, paranoid, worst-case modeler and I need to break everything in the model so I know
> it's good."* **That is a requirement, not an aside**, and it is why this plan grows
> [§3.8](#38-the-stress-scenario-library--breaking-the-model-is-a-feature): the 75% rebate stays in the
> repo as a **named adversarial scenario**, not as a proposed price, and the tool's job is to fail
> loudly and legibly when fed it.

**Spend caps are deliberately NOT modeled. [RULED — R3]**

R3 gave every paid account a default monthly spend cap ($50 / $50 / $100), and the obvious modeling
move — clamp metered revenue per subscriber at the cap — **is wrong, and Ry ruled it out
explicitly.**

**A cap is the user's device for not overspending by accident. It is not a limit on what they are
willing to spend.** A subscriber who hits a cap and wants the volume **raises the cap or buys the
credits** — that is precisely what the forecast and its three doors exist to make easy
([summary 01 §10.7](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#107-spend-controls--usage-visibility)).
Modeling the default cap as a ceiling would be **mistaking our own guardrail for their demand**, and
it would understate the business by construction.

So: **no `cap_raise_rate` knob, no per-subscriber clamp, no cap line in the P&L.** Metered revenue is
driven by usage assumptions and nothing else.

> **Recorded so it isn't rediscovered as an oversight:** this is a *decision*, not a gap. If caps
> ever turn out to bind in practice — a real cohort of subscribers who hit the cap and simply stop,
> rather than raising it — that is a **behavioral finding from live users**, and it would arrive as
> new usage assumptions (a lower `avg_pdps_per_run`, a lower run frequency), **not as a cap
> mechanic**. The model's honest position is that we do not yet know whether caps bind at all, and a
> ceiling we invented would look exactly like a finding once it was drawn on a chart.

**Revenue deductions** (shown as their own block, so gross-vs-net is never fudged):

| Line | Default | Note |
|---|---|---|
| **App-store revenue share** | 15%, above a **$1M/yr threshold**; toggleable | The largest line not in the original brief. Shopify takes 0% on the first $1M of annual app revenue and 15% thereafter. There is a **cliff in the model** at $1M and it should be visible. Toggle off for direct distribution. |
| **Payment processing** | 2.9% + $0.30 per invoice | The fixed 30¢ is a real drag on low-ticket monthly subs and worse on small metered invoices. Invoice count = paying subscribers, +1 per metered bill. |

`Gross revenue − deductions = **Net revenue**`, which is the top of the P&L.

### 3.6 COGS

**AI cost — four separate visible lines, because they tell four different stories:**

| Line | Formula |
|---|---|
| AI — **free tier** | `free_subs × edits_per_free_store × cost_per_edit` |
| AI — **paid single edits** | `(paid + trial) × edits_per_paid_store × cost_per_edit` |
| AI — **bulk, billable** | `PDPs published × cost_per_bulk_pdp` |
| AI — **bulk, skipped (unbilled)** | `(PDPs attempted − published) × cost_per_skipped_pdp` ← **Q37** |
| AI — **rebate credits redeemed** | `credits_redeemed × cost_per_bulk_pdp` ← **[R4]** work we do and never bill |

The free-tier line may well be the largest single expense in year one, and burying it inside a
blended "AI cost" number would hide the one thing about this business model that most deserves to be
watched.

**A skipped page is now much cheaper than a published one. [RULED — R4]**

The original model charged a skipped page the **full** `cost_per_bulk_pdp`, which assumed the judge
was a model call on every page. R4 ruled the judge is an **escalation ladder**: a deterministic tier-1
pass (table counts, blank destination, length ratios, link counts) that spends **no tokens**, with a
model call only when tier 1 can't classify what it found. So:

```
cost_per_skipped_pdp = judge_tier1_cost  +  (escalation_rate × judge_model_cost)
```

with `judge_tier1_cost` ≈ **$0** (it is a regex over a page we already read) and `escalation_rate` the
share of pages tier 1 hands up. **`escalation_rate` is the knob that decides whether Q37's exposure is
a rounding error or a real expense**, and the honest default is *unknown* — start it at **0.2** and
treat it as one of the model's most load-bearing guesses.

> This is the whole reason Ry could rule *"we eat the cost"* without a floor: he wasn't accepting an
> expense, he was **asserting an engineering requirement that makes the expense small**. The model has
> to reflect the requirement, not the old assumption — otherwise it will keep reporting a cost the
> product was explicitly designed not to have. **A `judge_model_cost` charged on 100% of attempted
> pages is the single easiest way for this simulator to be wrong.**

**Infrastructure:**

| Line | Formula |
|---|---|
| Hosting | `base_monthly + (per_subscriber × all subscribers, free included)` |
| **Storage & egress** | `cumulative_published_versions × $/version/month` |

Storage is the only expense in the model that **never goes down** — we keep the pristine original and
every published version forever, for catalogs "up to millions," and a churned customer's history
doesn't evaporate. It is a cumulative state variable, not a function of the current subscriber count.

`Net revenue − COGS = **Gross profit** / **gross margin %**`.

### 3.7 Operating expenses

**Payroll — milestone-driven.** An editable table keyed to **paid subscriber count** (not revenue —
say so if you'd rather key it to ARR):

| Trigger (paid subs ≥) | Role | Base salary |
|---|---|---|
| 0 | Founder | *(editable)* |
| … | … | … |

Monthly cost = `Σ salaries of every role whose threshold is met ÷ 12 × loading_factor`, where
`loading_factor` defaults to **1.25** (benefits, payroll tax). Roles never un-hire when subscribers
dip — a ratchet, which is both realistic and pessimistic.

**Sales & marketing.** Entered as a **$/month figure per year** (five values). It does **not** drive
signups — signups are entered directly. But the tool computes and displays two derived sanity checks:

- **Implied signup CAC** = `S&M ÷ new free signups`
- **Implied paid CAC** = `S&M ÷ new paid subscribers`

If either goes absurd, the assumption set is incoherent, and you see it immediately rather than
learning it from an investor.

**G&A / contingency.** A flat % of opex (default **10%**) covering legal, accounting, insurance,
software seats, and everything a high-level model shouldn't enumerate.

`Gross profit − payroll − S&M − G&A = **EBITDA**` — and the model **stops there**. No taxes, no
depreciation, no cash.

### 3.8 The stress-scenario library — breaking the model is a feature

**[RULED — R5]** Ry set the 75% rebate tier *specifically to break the model*. That is not a quirk to
work around — it is **the correct way to use a tool like this**, and it should be a first-class
capability rather than something he has to do by hand each time.

**So the repo ships a library of adversarial scenario JSONs, and they are as much a deliverable as the
engine.** A model is only trustworthy at the edges you have actually visited.

| Scenario | What it is designed to break |
|---|---|
| `whale-75-rebate.json` | **Ry's original.** One 1M-credit store at the 75% rebate tier. Does the biggest customer in the business make money? *Expected: no — and the tool must say so unmistakably.* |
| `judge-escalates-always.json` | `escalation_rate = 1.0` — the heuristics-first judge fails and every page takes a model call. Q37's exposure, fully restored. |
| `free-tier-runaway.json` | Enormous free base, near-zero conversion. The free tier as pure cost. |
| `all-prebuy.json` | `prebuy_share = 1.0` at the deepest bundle discount — every PDP billed at the floor. |
| `t3-allotment-eats-everything.json` | An allotment sized so generously that T3 metered revenue ≈ 0 while AI cost runs at full volume. |
| `high-churn.json` | Churn that outruns acquisition — does the storage line (which never decreases) become the whole P&L? |
| `all-of-it.json` | Every adversarial knob at once. The floor of the business. |

**Two engine requirements fall out of this, and they are the point of the section:**

1. **The model must not silently produce nonsense.** Negative gross margin, a rebate liability
   exceeding cumulative revenue, or an effective per-PDP price below `cost_per_bulk_pdp` are not
   errors — they are **findings**, and the output must **flag them in red and name them**, not bury
   them in a chart. A simulator that fails quietly is worse than no simulator.
2. **Every stress scenario is a regression test.** They live in git, they run headless, and if a
   change to the engine makes `whale-75-rebate` suddenly look *profitable*, that is a **bug in the
   engine**, and the test suite should say so. **This is how a paranoid model stays paranoid after
   the person who broke it has moved on.**

## 4. Inputs — the full knob list

Every one of these is editable in the UI, and every one is a field in a scenario JSON.

| Group | Knobs |
|---|---|
| **Starting position** | Subscribers at month 0 for free / T1 / T2 / T3 |
| **Growth** | New free signups in month 1 · monthly growth rate, **overridable per year** (5 values) |
| **Funnel** | Free→paid monthly conversion % · **tier mix** (T1/T2/T3, sums to 100) · trial start rate (% of the **never-trialed** free pool/mo — see [§3.4](#34-monthly-flow--and-the-order-it-runs-in)) · trial→paid conversion % |
| **Retention** | Monthly churn % per paid tier · free dormancy % · **downgrade share** (what fraction of paid churn returns to free rather than leaving) |
| **Pricing** | Monthly price T1 / T2 / T3 — **placeholders: $10 / $25 / $150 [R3]** · **meter rate** per tier · **T3 credit allotment** (PDPs/mo included) · pre-buy discount % (default 25) · **pre-buy share** of volume |
| **Volume & rebates [R4]** | **Bundle-discount curve** (volume → discount %; flat 25% until set) · **rebate table** (credits/mo → % back — **placeholders: 10k→10% · 100k→15% · 500k→25% · 1M+→75%**) · **breakage rate** (default **0**) · rebate-credit **expiry**, if any *(open — see summary Q44)* |
| **Usage — burst [R6]** | **`catalog_size` per tier** (how many PDPs the store actually has) · **`remediation_months`** (how long the initial full-catalog sweep takes) · **`catalog_churn_rate`** (% of catalog new/changed per month — the maintenance floor) · **skip rate %** · single-page edits per store/month, free vs. paid. **Replaces the old flat `bulk_runs × avg_pdps_per_run`, which modeled a one-time burst as a perpetual annuity** — see [§3.5](#35-revenue). |
| **Retention [R6]** | **Churn by months-since-signup**, not a flat monthly rate — the failure mode that matters is a merchant who churns **right after their remediation burst**, and a flat rate cannot see it |
| **AI cost** | $ per single edit (incl. the judge) · $ per bulk PDP **published** · **`judge_tier1_cost`** (≈$0, deterministic) **[R4]** · **`judge_model_cost`** · **`escalation_rate`** — share of pages tier 1 hands to a model (default **0.2**, and one of the model's biggest guesses) **[R4]** |
| **Infra** | Hosting base $/mo · hosting $/subscriber/mo · storage $/stored version/mo |
| **Deductions** | App-store rev share % · rev-share threshold ($) · app-store on/off · processing % · processing $/invoice |
| **Opex** | Payroll milestone table (threshold → role → salary) · loading factor · S&M $/mo per year · G&A % |

## 5. Outputs

**Headline strip** — the five numbers anyone asks for first:

- Exit ARR (month 60) · Paid subscribers at exit · Gross margin % · **EBITDA breakeven month** ·
  **Peak cumulative loss** (running sum of EBITDA at its worst — the closest thing to "how much money
  does this need," and the number an investor reaches for immediately)

**The grid** — months 1–24 across, with Year 1 and Year 2 total columns, then Year 3/4/5 as annual
rows. Rows are grouped and collapsible, because the full row list is long:

```
SUBSCRIBERS      free · trial · T1 · T2 · T3 · total paid
REVENUE          subscription · metered · gross · (app-store share) · (processing) · NET REVENUE
COGS             AI free · AI paid edits · AI bulk billable · AI bulk skipped · hosting · storage
                 GROSS PROFIT · gross margin %
OPEX             payroll (headcount) · S&M · G&A
                 EBITDA · EBITDA margin %
MEMO             implied signup CAC · implied paid CAC · PDPs published · PDPs skipped · cumulative EBITDA
```

**Three charts**, hand-rolled SVG (load the `dataviz` skill before writing any of them):

1. Subscribers by tier — stacked area, 60 months
2. Net revenue vs. total expense — two lines, with the crossover visible
3. Gross margin % — a line, because watching it sag as the free tier grows is the point

**Everything recomputes live.** Move a slider, the grid moves. That is the entire value of a
simulator over a spreadsheet, and it is why the engine has to be a fast pure function.

**Export:** CSV of the grid, and a print-friendly view. Scenarios save to and load from
`scenarios/*.json`.

## 6. Build phases

| # | Phase | Done when |
|---|---|---|
| 1 | **Engine** — `engine.js`, pure, 60-month loop | `node engine.test.js` passes: populations conserve (nobody is created or destroyed by accident), a zero-growth scenario stays flat, a known hand-computed month matches |
| 2 | **Inputs panel** | Every knob in §4 is editable and persists to localStorage |
| 3 | **Grid** | Monthly 1–24 + annual Y1–Y5, collapsible groups, live recompute |
| 4 | **Charts + headline strip** | The five headline numbers and three charts |
| 5 | **Scenarios + export** | Named JSON scenarios in git, CSV export, print view |
| 6 | **README** | **Every formula in the model stated explicitly** — see [§14](#14-the-readme-carries-every-formula). Written *against the finished engine*, not from this plan, so it documents what was built. |

Phase 1 is the only one with any real risk in it. Phases 2–5 are assembly. Phase 6 is where the tool
becomes defensible rather than merely usable.

## 7. Defaults, and the honesty problem with them

The tool ships with a `base.json` whose numbers are **placeholders, and marked as such in the UI**.
Three of them are load-bearing and currently invented:

- **The tier mix.** Ry's brief says this is *"what we will base on research."* It isn't researched yet.
- **The free→paid conversion rate.** Freemium conversion for a Shopify-app-distributed tool with a
  genuinely useful free tier is knowable from market data, and we don't know it.
- **The subscription prices — $10 / $25 / $150. [R3]** Ry set these *as placeholders, explicitly*,
  so this tool would have something to compute against. **They must render in the UI with the same
  "guessed" provenance marker as everything else** ([§8](#8-guardrails-against-being-mistaken-for-a-real-model)),
  and it is worth being blunt about the trap: **these are the numbers most likely to get quoted back
  as decided**, because they are the only ones that look like a price. The tool exists to *replace*
  them, and it should say so on the screen where they appear.

A simulator with plausible-looking defaults is more dangerous than one with obviously-fake defaults,
because plausible numbers get quoted. So: **the placeholder defaults are deliberately round and
obviously arbitrary** (5%, 50/30/20) until the research lands, and the UI marks any un-grounded
assumption. **Follow-on task: a research pass to ground the tier mix, the conversion rate, churn, and
the AI cost per edit** — the last of which we can measure ourselves once there's a working edit loop,
and should.

## 8. Guardrails against being mistaken for a real model

Small, cheap, and worth doing on day one:

- A persistent banner in the tool: *directional simulator — not a financial statement, not for
  accounting.*
- No cash, no balance sheet, no deferred revenue, no taxes. Stopping at EBITDA is a feature.
- Every displayed assumption carries its provenance: **ruled** (from summary 01), **researched**, or
  **guessed**. Guessed is the default and it should look like it.

## 9. Rulings — 2026-07-13

Every open question from the first draft of this plan was closed by Ry in one pass. They are folded
into the sections above; recorded here so the reasoning survives.

| Q | Ruling |
|---|---|
| **The unit** | **Confirmed: paid tiers are priced per store, free is capped at 1 store.** One subscriber = one connected store = one subscription. Every per-subscriber knob in [§4](#4-inputs--the-full-knob-list) is per store. |
| **What is a credit?** | **One credit = one PDP published.** Ry: *"most relatable for the customer — '10,000 credits = 10,000 posted edits.'"* So the T3 allotment is denominated in PDPs, and a credit is worth $0.01 (T1/T2) or $0.005 (T3) of meter. **This is a customer-facing decision as much as a modeling one** — it means the invoice, the credit balance, and the meter all speak the same unit, which is exactly the legibility [§10.4](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#104-the-meter--one-pdp-successfully-published) demands. It belongs in the pricing doc, not just here. |
| **Trialist allotment** | **No.** The trial waives the subscription, and the allotment is part of the subscription. A trialist's bulk bills from PDP #1 at $0.005. |
| **Payroll milestones** | Keyed to **paid subscriber count**, not ARR. |
| **The pricing doc** | [`05-pricing-and-packaging.md`](../../docs/planning/05-pricing-and-packaging.md) **cites the scenario JSON that produced its numbers**, so the pricing is reproducible rather than asserted. |

## 10. Round-3 rulings — 2026-07-13

Three changes from [summary 01's round 3](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#round-3--2026-07-13--media-safety-drafts-identity-spend).
Folded into the sections above; recorded here so the plan reads as one document rather than a diff.

| Ruling | What it does to this model |
|---|---|
| **Placeholder subscription prices — $10 / $25 / $150 per store/mo** | The model finally has a number for `price_i`. **It is a placeholder and must look like one in the UI** ([§7](#7-defaults-and-the-honesty-problem-with-them)). The tool's purpose is unchanged: it is how these get replaced with something defensible. |
| **The trial is once per account, forever** (R2's 6-month re-offer is retired) | **Removes** the plan's original simplification and **adds a real constraint**: the free base splits into **never-trialed** and **trial-spent** pools, and only the first can start a trial. Applying `trial_start_rate` to the whole base now **overstates conversions, increasingly over the 60-month horizon** ([§3.4](#34-monthly-flow--and-the-order-it-runs-in)). |
| **Default monthly spend caps — $50 / $50 / $100** | **Nothing. Deliberately.** Caps are the *user's* accident-prevention device, **not a limit on their willingness to spend** — a subscriber who wants the volume raises the cap or buys credits. Modeling them as revenue ceilings would mistake **our guardrail for their demand** and understate the business. **No cap knob, no clamp, no cap line** ([§3.5](#35-revenue)). |

> **Ry ruled this one against my first instinct, and he is right.** I had modeled the caps as a
> per-subscriber revenue ceiling and called it the biggest change in the round. It isn't a change at
> all. The cap is a **transparency control** — it exists so nobody wakes up to a bill they didn't
> mean to run up — and the entire design around it (forecast the breach, offer credits at 25% off,
> offer to save the run for approval) exists to **let a user through it**, not to hold them behind
> it. A ceiling drawn from a number we chose as a *safety default* would have shown up on a chart
> looking exactly like a finding about customer demand. **It would have been an artifact of our own
> UI.**

## 11. Round-4 rulings — 2026-07-14

Two changes from [summary 01's round 4](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#round-4--2026-07-14--the-icp-the-fields-scale-rebates-the-judges-economics),
and they pull in opposite directions — which is exactly why they belong in the same model.

| Ruling | What it does to this model |
|---|---|
| **Volume credit bundles + a monthly usage rebate** paid in credits — 10k→10% · 100k→15% · 500k→25% · **1M+→75%** | **A new revenue mechanic and a new state variable.** Credits earned are a **liability**, not a deduction: they are future volume that bills at **zero while still costing us AI**. So a rebated PDP costs `rebate% × (rate + cost_per_pdp)` — **we pay for the work twice and bill once** ([§3.5](#35-revenue)). Adds a credit balance, a redemption order, and a `breakage_rate` (default **0**). |
| **The judge is heuristics-first — tier 1 spends no tokens** | **Cuts the cost of a skipped page, possibly to near zero.** `cost_per_skipped_pdp = judge_tier1_cost + escalation_rate × judge_model_cost` replaces a full model call per attempted page ([§3.6](#36-cogs)). This is what let Ry answer Q37 with *"we eat it"* and no floor. |

> **These two rulings collide, and the collision is the most interesting thing in the model.**
>
> The rebate says *the biggest catalogs should pay the least per page*. The judge ruling says *the
> cost of a page can be driven very low*. **Whether the business survives the 75% rebate tier depends
> entirely on whether the second ruling delivers** — and both numbers are currently guesses.
>
> So the model's job just got concrete: **find the `cost_per_bulk_pdp` at which a 1M-credit store is
> gross-margin positive at a 75% rebate.** If that number is achievable, the rebate is a brilliant
> land-grab and the whale scenario prints. If it isn't, the rebate schedule needs a haircut — and it
> is far cheaper to discover that here than after someone has been promised it.
>
> **Neither of these is a pricing decision yet. Both are placeholders Ry set so this tool would have
> something to chew on.** That is the tool working as intended.

## 12. Round-5 rulings — 2026-07-14

| Ruling | What it does to this model |
|---|---|
| **Credits never expire** | **`breakage_rate = 0`, by ruling rather than by caution.** The credit balance is a permanent liability with no clock on it ([§3.5](#35-revenue)). Any positive breakage in a scenario is the modeler assuming customers forget to spend money we owe them. |
| **The 75% rebate was a deliberate stress test** — *"I need to break everything in the model so I know it's good"* | **Promotes adversarial scenarios to a deliverable.** [§3.8](#38-the-stress-scenario-library--breaking-the-model-is-a-feature): a library of scenario JSONs that exist to break the engine, run headless as **regression tests**, with an output that **flags impossible results in red instead of charting them**. |
| **The ROI case — pdpd's price is compared to a payroll line, not a SaaS bill** ([summary 01 §10.9](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#109-the-roi-case--the-arithmetic-that-sells)) | **Not a change to this model — a change to what it's for.** It is now clear that **the two ends of the ICP have different revenue physics**: at a 10-person content team the meter is **$77** against a **$3,000** subscription; at a million published PDPs it is **$5,000** against the same $3,000. **The scenario set must contain both**, and a pricing change that looks good in one may be invisible in the other. Adds `content-team.json` and `million-sku-catalog.json` as the two *realistic* poles, alongside the adversarial ones. |

## 13. Round-6 rulings — 2026-07-14

**One ruling, and it invalidates the usage model.**

| Ruling | What it does to this model |
|---|---|
| **A big catalog pays in a burst, not an annuity** — *"it's not like they'll need to spend that again month after month"* ([summary 01 §10.10](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#1010-the-burst-and-the-annuity--how-a-big-catalog-actually-pays)) | **The single biggest correction this plan has taken.** Flat `bulk_runs × avg_pdps_per_run` bills a one-time $5,000 remediation **sixty times**. Replaced with a **cohort usage model**: `catalog_size`, `remediation_months`, `catalog_churn_rate` — burst on arrival, maintenance thereafter ([§3.5](#35-revenue)). Also forces **churn-by-tenure**, because a merchant who leaves right after their burst took all the value and left the annuity behind. |

> **Two new stress scenarios fall straight out of it**, and they go in the library
> ([§3.8](#38-the-stress-scenario-library--breaking-the-model-is-a-feature)):
>
> | Scenario | What it breaks |
> |---|---|
> | `burst-then-churn.json` | Every whale remediates, then leaves at month 3. **Metered revenue looks spectacular for a quarter and the business is dead.** This is the model's true worst case, and it was **invisible under the flat-rate assumption.** |
> | `no-annuity.json` | `catalog_churn_rate = 0` — nothing new ever gets added. The maintenance floor is zero, and the subscription has to carry the entire business by itself. |
>
> **The uncomfortable version of R6, stated plainly so the model has to answer it:** if a merchant's
> catalog is a finite thing and we fix it, then **metered revenue is a function of new customers, not
> of customer depth.** A usage meter that decays is not the expansion engine a usage meter is usually
> assumed to be — it's an onboarding fee with a variable rate. **That may be completely fine** (the
> subscription is the business; the burst is the acquisition event), **but it is a different company
> than the one a flat-rate model describes**, and the simulator's whole job is to tell Ry which
> company he is actually building.

## 14. The README carries every formula

**A requirement, not a nicety.** `README.md` must state **every formula in the model explicitly** —
the population flows and their order of operations, the attempted→published→billable chain, the T3
allotment cutoff, the pre-buy blended rate, all four AI cost lines, storage as a cumulative, the
rev-share threshold cliff, and the walk from gross revenue down to EBITDA.

The reason is specific: the numbers this tool produces will be quoted — into the pricing doc, and
eventually at people writing cheques. A number nobody can trace back to an arithmetic statement is a
number nobody can defend. The README is where a reader (Ry in six months, or anyone he hands it to)
checks the math **without reading `engine.js`**.

`engine.js` and the README must not be allowed to drift. Each formula in the README carries the name
of the function that implements it.
