# Financial Simulator — Plan

| | |
|---|---|
| **What** | An internal, admin-only tool for experimenting with pdpd's pricing model and seeing the P&L fall out of it |
| **Who uses it** | Ry. Nobody else. Ever. |
| **Status** | **plan — approved shape, not yet built** |
| **Decided** | 2026-07-13 (form factor, growth driver, funnel dynamics, P&L lines) |
| **Blocks** | [`docs/planning/05-pricing-and-packaging.md`](../../docs/planning/05-pricing-and-packaging.md) — the subscription prices are still open ([summary 01 §10.8](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#108-still-open)), and this tool is how they get set |
| **Sources** | [summary 01 §10](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#10-business-model) — the tier structure, the meter, the trial, the downgrade rules |
| **Updated** | 2026-07-13 — **round-3 rulings**: placeholder prices ($10/$25/$150), the trial is **once per account**, and **spend caps** enter the model ([§10](#10-round-3-rulings--2026-07-13)) |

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

**And then the spend cap clamps all of it. [RULED — R3 — and this is the biggest single change R3
makes to this model.]**

Every paid account now carries a **default monthly spend cap** — **$50 (T1, T2) · $100 (T3)** — that
the user must deliberately raise. A cap on what a user will spend is, from our side of the table, a
**ceiling on metered revenue per subscriber per month**:

| Tier | Default cap | Meter | **Implied ceiling on billable volume** |
|---|---|---|---|
| **T1** | $50 | $0.01 | **5,000 PDPs/mo** |
| **T2** | $50 | $0.01 | **5,000 PDPs/mo** |
| **T3** | $100 | $0.005 | **20,000 PDPs/mo**, *plus* the included allotment |

So the metered chain gains a final clamp, applied **per subscriber, per month** — never to the
aggregate, because a cap that binds on a heavy user is invisible in an average:

```
billable_revenue_per_subscriber = min( metered_revenue_per_subscriber , effective_cap )
```

- **`cap_raise_rate`** — the share of subscribers who raise or remove their default cap — becomes a
  **new input**, and a load-bearing one. It is the knob that decides whether the caps are a footnote
  or a wall.
- **The clamp must be applied to a *distribution* of usage, not the mean.** With a mean of, say, 800
  PDPs/month the T1 cap looks irrelevant — but metered revenue is exactly the kind of quantity where
  a small tail of heavy users carries most of the volume, and **those are precisely the users the cap
  binds on.** A model that clamps the average will conclude the caps cost nothing. That conclusion
  would be an artifact of the averaging, not a finding. **At minimum, model a heavy-user share with
  its own volume assumption; a mean-only model must display the clamp as "not modeled" rather than
  as zero.**

> **Why this is worth the trouble:** the caps were ruled for *user trust* — a merchant who cannot
> bound the spend will not press the button ([summary 01 §10.7](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#107-spend-controls--usage-visibility)).
> But they are also, quietly, the thing that decides whether the metered line scales. The credit
> **pre-buy CTA at the cap breach** is the designed release valve — a capped user is offered credits
> at 25% off *at the exact moment they want more volume* — so `prebuy_share` and `cap_raise_rate` are
> now **coupled**, and the tool should let Ry see that: **the cap does not destroy the revenue, it
> reroutes it through the discount.** Whether that is accretive or dilutive is a question this
> simulator can actually answer, and it could not have been asked before R3.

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
| AI — **bulk, skipped (unbilled)** | `(PDPs attempted − published) × cost_per_bulk_pdp` ← **Q37** |

The free-tier line may well be the largest single expense in year one, and burying it inside a
blended "AI cost" number would hide the one thing about this business model that most deserves to be
watched.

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

## 4. Inputs — the full knob list

Every one of these is editable in the UI, and every one is a field in a scenario JSON.

| Group | Knobs |
|---|---|
| **Starting position** | Subscribers at month 0 for free / T1 / T2 / T3 |
| **Growth** | New free signups in month 1 · monthly growth rate, **overridable per year** (5 values) |
| **Funnel** | Free→paid monthly conversion % · **tier mix** (T1/T2/T3, sums to 100) · trial start rate (% of the **never-trialed** free pool/mo — see [§3.4](#34-monthly-flow--and-the-order-it-runs-in)) · trial→paid conversion % |
| **Retention** | Monthly churn % per paid tier · free dormancy % · **downgrade share** (what fraction of paid churn returns to free rather than leaving) |
| **Pricing** | Monthly price T1 / T2 / T3 — **placeholders: $10 / $25 / $150 [R3]** · **meter rate** per tier · **T3 credit allotment** (PDPs/mo included) · pre-buy discount % (default 25) · **pre-buy share** of volume |
| **Spend caps [R3]** | Default monthly cap per tier (**$50 / $50 / $100**) · **`cap_raise_rate`** (share of subscribers who raise or remove it) · daily cap (modeled only if it binds below the monthly one) |
| **Usage** | Bulk runs per store/month **per tier** · avg PDPs per run **per tier** · **skip rate %** · single-page edits per store/month, free vs. paid · **heavy-user share + their volume** (needed for the cap clamp to mean anything — see [§3.5](#35-revenue)) |
| **AI cost** | $ per single edit (incl. the judge) · $ per bulk PDP processed |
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
| 6 | **README** | **Every formula in the model stated explicitly** — see [§11](#11-the-readme-carries-every-formula). Written *against the finished engine*, not from this plan, so it documents what was built. |

Phase 1 is the only one with any real risk in it. Phases 2–5 are assembly. Phase 6 is where the tool
becomes defensible rather than merely usable.

## 7. Defaults, and the honesty problem with them

The tool ships with a `base.json` whose numbers are **placeholders, and marked as such in the UI**.
Four of them are load-bearing and currently invented:

- **The tier mix.** Ry's brief says this is *"what we will base on research."* It isn't researched yet.
- **The free→paid conversion rate.** Freemium conversion for a Shopify-app-distributed tool with a
  genuinely useful free tier is knowable from market data, and we don't know it.
- **The subscription prices — $10 / $25 / $150. [R3]** Ry set these *as placeholders, explicitly*,
  so this tool would have something to compute against. **They must render in the UI with the same
  "guessed" provenance marker as everything else** ([§8](#8-guardrails-against-being-mistaken-for-a-real-model)),
  and it is worth being blunt about the trap: **these are the numbers most likely to get quoted back
  as decided**, because they are the only ones that look like a price. The tool exists to *replace*
  them, and it should say so on the screen where they appear.
- **`cap_raise_rate`. [R3]** Pure invention today, and it sits directly on top of the metered line
  ([§3.5](#35-revenue)). Nothing in the market tells us what share of merchants raise a default spend
  cap; we will learn it from our own users and not before.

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
| **Default monthly spend caps — $50 / $50 / $100** | **The largest change R3 makes here.** A user's spend cap is our **metered-revenue ceiling per subscriber** — $50 at $0.01 is 5,000 PDPs/month, and it binds on exactly the heavy users who carry the volume. Adds `cap_raise_rate` and a heavy-user distribution, and **couples the cap to the pre-buy discount**, which is the designed release valve ([§3.5](#35-revenue)). |

> **The question R3 makes askable, and which the tool should be built to answer directly:** the
> credit **pre-buy CTA fires at the cap breach** — so a capped heavy user is offered volume at
> **25% off at the exact moment they most want it**. Every dollar the cap holds back is a dollar
> offered again at a discount. **Is that accretive or dilutive?** It depends on `cap_raise_rate`,
> `prebuy_share`, and the heavy-user tail, and it is precisely the kind of question that cannot be
> answered by intuition. Put it on the screen.

## 11. The README carries every formula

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
