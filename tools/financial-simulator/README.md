# pdpd financial simulator

An internal, admin-only tool for experimenting with pdpd's pricing model and watching the P&L fall
out of it. It is how the placeholder subscription prices ($10 / $25 / $150) either survive or get
replaced. Approved shape and spec: [`PLAN.md`](PLAN.md).

> **This is NOT a financial document.** It is a **directional simulator**. See
> [What this is NOT](#what-this-is-not) before quoting any number it produces.

## How to run it

- **The tool:** double-click **`index.html`**. No server, no build step, no `npm install`, no
  dependencies — classic `<script>` tags, forever. Move a knob and the grid, charts, and headline
  recompute live. Edits persist to this browser's `localStorage`.
- **The tests:** `node engine.test.js` — no framework. Prints PASS/FAIL, exits non-zero on failure.
- **The numbers:** `node run-scenarios.js` — loads `base.json` + every scenario JSON, runs the engine
  headless, and prints each scenario's headline strip, annual P&L for years 1/3/5, and any red-flag
  findings. This is how the pricing analysis gets its numbers.

### Files

```
index.html          the UI (open by double-clicking)
engine.js           the model — a pure function, no DOM: assumptions in -> 60 months out
ui.js               inputs, grid, charts, scenario I/O — reads engine.js, holds no model logic
styles.css          theme-aware (light/dark), print-friendly
engine.test.js      node engine.test.js  — conservation, flatness, hand-computed month, whale regression
run-scenarios.js    node run-scenarios.js — headless number producer
scenarios/*.json    named, version-controlled assumption sets (base + stress library + realistic poles)
```

> **Note on `scenarios/base.json` vs. the browser.** Over `file://` the browser cannot `fetch()`
> local JSON, so `ui.js` carries a `DEFAULTS` object that **mirrors `scenarios/base.json`** and is the
> working default in the UI. `node` uses `base.json` directly. **Keep the two in sync.** Any scenario
> JSON can still be loaded in the UI via the "Load scenario" file picker; "Save scenario" downloads a
> JSON you drop into `scenarios/`.

---

## Every formula in the model

The model runs **60 months, monthly** (month 1 = **July 2026**; a five-years-from-now basis, not
calendar years — `yearIndex()` maps month → year). Years 3–5 in the UI are an aggregation of the same
monthly engine, not a coarser model. **The unit is a store:** 1 subscriber = 1 connected store = 1
subscription. Each formula below names the `engine.js` function that implements it.

### Populations — five states, two free pools

Tracked monthly: **free (never-trialed)**, **free (trial-spent)**, **trial**, **T1**, **T2**, **T3**.
The free base is split because the trial is **once per account, forever** — only never-trialed users
are trial-eligible; trial-spent users (ex-trialists + downgraded ex-payers) can only convert directly.
Applying the trial rate to the whole free base would overstate conversions, increasingly over 60
months.

**Monthly flow — run in this exact order** (`advancePopulation()`):

1. **Churn.** `churned_i = tier_i × churn_i`. A `downgrade_share` of paid churners **return to free**
   (as trial-spent — they keep everything and keep costing inference); the rest **exit** the model.
   Free loses `churn_free` (dormancy) to nothing, applied to both free pools.
2. **Trial resolution.** Trials started last month resolve: `trial_conv` **convert to paid** (split by
   `tier_mix`); the remainder **fall back to free** (now trial-spent).
3. **New free signups.** `signups[1] = signups_m1`; `signups[m] = signups[m−1] × (1 + growth_by_year[year])`
   (`computeSignups()`). All new users are never-trialed.
4. **Trial starts.** `new_trials = trial_start_rate × free_never` — the **never-trialed pool only**.
5. **Direct conversion.** `direct = conv_rate × (free_never + free_spent)` — the free base **net of this
   month's trial starts** (removed proportionally from both pools). Split by `tier_mix`.

**Conservation invariant** (asserted by the test): `end_total = prev_total + signups − exits −
free_dormancy`. Trial resolution, downgrade, and conversion are internal transfers; only signups
create and only exits + dormancy destroy.

### Revenue — `runModel()` + `meterVolumes()`

**Subscription** = `Σ subscribers_i × price_i`. **Trials contribute zero** (the trial waives the
subscription).

**Metered — the attempted → published → billable chain** (`meterVolumes()`), per tier per store:

```
attempted_per_store  = bulk_runs_per_store_month[tier] × avg_pdps_per_run[tier]
published_per_store  = attempted_per_store × (1 − skip_rate)      ← the gap (attempted−published) is Q37
```

We **pay AI on attempted**; we **bill on published**. `bulk_runs × avg_pdps_per_run` is a **blended
average** that folds the remediation burst into the steady state (a cohort model is deliberately out
of scope — PLAN §3.5/§13). Billing per tier:

- **T1 / T2:** every published PDP bills at list (`rate_t1`, `rate_t2` = $0.01).
- **T3 allotment cutoff:** `billable_per_store = max(0, published_per_store − t3_allotment)`, at
  `rate_t3` ($0.005). Volume **inside** the allotment earns nothing incremental and still costs AI.
- **Trial:** bills at the T3 rate with **no allotment** (the allotment is part of the subscription the
  trial waives).

**Pre-buy blended rate.** `prebuy_share` of billable volume is bought as credits at a bundle discount:
`effective_rate = rate × (1 − bundle_discount(volume) × prebuy_share)` (`bundleDiscount()` — a step
curve defaulting to a flat 25% until tiers are set). `blended_rate = gross_metered$ / billable_volume`
(the flat-rate blended average across tiers).

**Usage rebate — a liability, not a deduction** (`rebatePct()`), applied **per store** on monthly
credits used:

```
credits_earned[m]   = Σ_stores rebate_pct(billable_per_store) × billable_per_store
credits_redeemed[m] = min(credit_balance[m−1], billable_volume[m])       ← redeemed BEFORE cash bills
metered_revenue[m]  = gross_metered$[m] − credits_redeemed[m] × blended_rate
credit_balance[m]   = (credit_balance[m−1] − credits_redeemed[m] + credits_earned[m]) × (1 − breakage_rate)
```

Returned credits are **future volume that bills at $0** — so a rebated PDP costs COGS twice (produce
the earner, produce the redemption) and bills once. `breakage_rate` defaults **0** and should stay
there — credits never expire (RULED). The rebate is a **step function** (a cliff at each threshold),
modeled as a step because that's what was ruled. **The realistic ladder tops out at 25% (500k/mo)**
— Ry capped it there on 2026-07-17 after the first run proved the 1M→75% step is gross-margin
negative. The retired 75% step lives on **only** in `scenarios/whale-75-rebate.json` and
`scenarios/all-of-it.json`, which override `rebate_table` to keep it as an adversarial test.

**Gross revenue** = subscription + metered.

**Deductions** →
- **App-store rev share** (`appStoreFee()`): 0% on the first `app_store_threshold` ($1M) of **annual**
  gross revenue, `app_store_pct` (15%) thereafter — the `$1M` cliff is applied within each model year.
  Toggleable off for direct distribution.
- **Payment processing:** `processing_pct` (2.9%) × gross revenue + `processing_per_invoice` ($0.30) ×
  invoices, where `invoices = paid_subs + one per metered-billing store`.

**Net revenue** = gross revenue − app-store share − processing. (Top of the P&L.)

### COGS — `runModel()`

**AI — four lines + the rebate-redeemed line** (kept separate because they tell different stories):

| Line | Formula |
|---|---|
| AI — free tier | `free_subs × edits_per_free_store × cost_per_edit` |
| AI — paid single edits | `(paid + trial) × edits_per_paid_store × cost_per_edit` |
| AI — bulk billable | `PDPs_published_total × cost_per_bulk_pdp` (all published, incl. within-allotment) |
| AI — bulk skipped (Q37) | `(attempted − published) × cost_per_skipped_pdp` |
| AI — rebate redeemed | `credits_redeemed × cost_per_bulk_pdp` (work we do and never bill) |

where **`cost_per_skipped_pdp = judge_tier1_cost + escalation_rate × judge_model_cost`**. The judge is
heuristics-first: tier 1 spends ≈$0, a model call fires only on the `escalation_rate` share that tier 1
hands up. Charging `judge_model_cost` on 100% of attempted pages is the single easiest way for this
model to be wrong.

**Infrastructure:**
- Hosting = `hosting_base + hosting_per_sub × all_subscribers` (free included).
- **Storage** = `cumulative_stored_versions × storage_per_version` — the only expense that **never
  decreases**. Each month adds `published_total + free_edits + paid_edits` to the cumulative; a churned
  customer's history does not evaporate.

**Gross profit** = net revenue − COGS. **Gross margin %** = gross profit / net revenue.

### Operating expenses → EBITDA — `payroll()` + `runModel()`

- **Payroll** (`payroll()`): milestone table keyed to **paid-subscriber count**, ratcheted (never
  un-hires when subs dip — tracked on `paid_peak`). `monthly = Σ (triggered salaries) / 12 ×
  loading_factor` (default 1.25 for benefits + payroll tax).
- **S&M**: entered as `$/month per year` (`sm_by_year`). Does **not** drive signups; it drives two
  displayed sanity checks — **implied signup CAC** = `S&M / new_free_signups`, **implied paid CAC** =
  `S&M / new_paid_subs`.
- **G&A** = `ga_pct` (10%) × (payroll + S&M).

**EBITDA** = gross profit − payroll − S&M − G&A. **The model stops here** — no taxes, depreciation, or
cash.

### Headline & findings — `summarize()` + `evaluateFindings()`

Headline: **Exit ARR** (net revenue at month 60 × 12), **paid subs at exit**, **gross margin %** (month
60), **EBITDA breakeven month** (first month EBITDA ≥ 0), **peak cumulative loss** (the worst running
sum of EBITDA).

**Red-flag findings** are not errors — they are results the model must **name, not bury** (red in the
UI, named in `run-scenarios.js`):
- **Negative gross margin** — losing money on delivery.
- **Effective $/PDP below `cost_per_bulk_pdp`** — selling metered volume below what it costs to produce.
- **Rebate liability exceeding cumulative revenue** — the rebate schedule owes more than the business
  has ever billed.

The stress scenarios double as regression tests: if a change ever makes `whale-75-rebate` look
profitable, that is a **bug in the engine** (asserted in `engine.test.js`).

---

## Scenarios

**Realistic:** `base` (placeholder defaults), `conservative`, `aggressive`, and the two ICP poles
`content-team` (meter small vs. the subscription) and `million-sku-catalog` (meter dominates).

**Adversarial stress library** — breaking the model on purpose is a feature (PLAN §3.8):

| Scenario | Breaks |
|---|---|
| `whale-75-rebate` | One 1M-credit store at 75% rebate. Does the biggest customer make money? (Expected: no.) |
| `judge-escalates-always` | `escalation_rate = 1.0` — every skipped page takes a model call. Q37 restored. |
| `free-tier-runaway` | Enormous free base, near-zero conversion — the free tier as pure cost. |
| `all-prebuy` | `prebuy_share = 1.0` at the deepest bundle discount — every PDP at the floor. |
| `t3-allotment-eats-everything` | Allotment so generous T3 metered ≈ 0 while AI runs full volume. |
| `high-churn` | Churn outruns acquisition — does storage (which never decreases) become the P&L? |
| `burst-then-collapse` | Usage high for the whole horizon — the "burst held forever" bracket. |
| `all-of-it` | Every adversarial knob at once — the floor of the business. |

---

## What this is NOT

- **Not a financial statement, not for accounting.** No cash, balance sheet, working capital, deferred
  revenue, or taxes. **Stopping at EBITDA is a feature.** A real operations/CFO financial model is a
  different artifact and is out of scope for pdpd.
- **Directional only.** Its job is to let you move a price and watch the shape of the business change —
  not to be right to the dollar.
- **Every default is a placeholder** and carries a provenance marker in the UI — **ruled** (from
  summary 01), **researched**, or **guessed**. Guessed is the default and looks like it. The most
  load-bearing guesses: the **tier mix**, the **free→paid conversion rate**, the **subscription prices**
  ($10/$25/$150 — the numbers most likely to get quoted back as decided; this tool exists to replace
  them), and **`escalation_rate`**.
- **Deliberately excluded** (decisions, not gaps): a **spend-cap clamp** (a cap is the user's
  accident-prevention device, not a limit on willingness to spend) and a **cohort/burst usage model**
  (too complex for a directional tool; the burst is absorbed into the flat usage rate as a blended
  average). When a new dynamic appears, the rule is **name the simplification, don't build the
  mechanism**.

`engine.js` and this README must not drift — each formula above names the function that implements it.
