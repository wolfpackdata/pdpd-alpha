# pdpd ROI calculator

A **customer-facing** webpage that turns a prospect's own PDP workload into a dollar
figure — for Ry in a sales conversation, and eventually the prospect, unattended, on the
marketing site. It is the go-to-market wedge expressed as a tool: it puts the right
denominator on screen, in the prospect's own numbers, so a $3,000/mo subscription is
weighed against a **payroll-sized** pile of PDP work rather than against another SaaS bill.

Built to [`PLAN.md`](PLAN.md) (source: summary 01 §10.9). Issue #113.

## Open it

Double-click `index.html`. No build step, no server, no dependencies — one page that reads
`calc.js`. Every figure it shows is the prospect's own input or on-screen arithmetic on it.

## This is NOT the financial simulator

`tools/financial-simulator/` answers *"does pdpd make money?"* — our costs, margins,
churn, payroll. This page answers *"does pdpd make **you** money?"* and shares **no code**
with it. The only value the two share is the **published price**, which appears here as an
**editable placeholder**, clearly labelled, never as a decided number (the M8 rule). A
test sweeps the rendered DOM to prove none of the simulator's vocabulary leaks in.

## The model (five inputs, one multiplier, two answers)

Inputs: people on PDP work, hours/person/week, fully-loaded hourly cost, number of stores,
PDPs published/month. One **productivity multiplier** (the headline control). Placeholder
pricing: subscription per store, meter per published PDP.

Arithmetic (`calc.js`, verbatim from PLAN §2.2):

```
current_monthly_wages = people × hours_per_week × 4.3 × hourly_cost
pdpd_subscription     = stores × tier_price
pdpd_meter            = pdps_published × meter_rate

# Framing A — cost avoidance: same output, fewer hours
wages_after    = current_monthly_wages ÷ multiplier
monthly_saving = current_monthly_wages − (wages_after + pdpd_subscription + pdpd_meter)

# Framing B — capacity gain (the default headline): same team, same cost, more output
extra_pdps_per_month = pdps_published × (multiplier − 1)
cost_per_pdp_before  = current_monthly_wages ÷ pdps_published
cost_per_pdp_after   = (current_monthly_wages + pdpd_subscription + pdpd_meter)
                       ÷ (pdps_published × multiplier)
```

**Ry's worked case is the default page state and the regression test** — it reproduces exactly:

| | Manual | With pdpd |
|---|---|---|
| PDP wages | **$38,700 / mo** | $12,900 / mo |
| pdpd subscription (20 × $150) | — | $3,000 / mo |
| pdpd meter (15,400 × $0.005) | — | **$77 / mo** |
| **Total** | **$38,700** | **$15,977** |
| | | **↓ $22,723 / mo · $272,676 / yr** |

The `pdps_published` default (15,400) is the worked-case volume that yields the $77 meter
exactly; it is editable — a prospect who knows their real monthly volume types it.

### Two framings, and the default is not the bigger number

The page **leads with capacity gain** ("the pages you were never going to get to"), not cost
avoidance ("$272k/yr"), because the buyer is often the manager of the ten people, and because
cost-avoidance contradicts pdpd's own thesis (PLAN §3). Both numbers are computed and both
are shown; a single toggle chooses which one is the headline.

### The multiplier is the whole argument

Every dollar rests on the multiplier. It is the page's most prominent control, draggable from
1.5× to 6×, and the number stays compelling even at 1.5×. It is a stated estimate today —
pdpd's own telemetry (hours in the tool vs. pages published) is designed to replace it with an
observed median, and the page says so.

## What it never does

- Never shows our costs, margins, or the simulator's assumptions.
- Never claims a revenue or conversion lift — only *hours saved*, which arithmetic can defend.
- Never rounds in our favor: the meter line is shown even at $77, the subscription at full price.

## Screenshot / share

The headline, the inputs, and the multiplier are legible in one frame — a prospect screenshots
it. State lives in the URL (`?people=…&multiplier=…&framing=…`), so a configured page is a
shareable leave-behind: **Copy shareable link**. No lead-gate — the first number is free.

## Tests

```
node calc.test.js        # pure math + view-model copy sweep. Zero dependencies. Ry's case is first.
npm install && npm test  # the above PLUS dom.test.js, which drives the real rendered DOM (jsdom)
```

- `calc.test.js` (no deps): the worked case reproduces exactly; both framings are distinct and
  input-driven; the multiplier stays compelling at 1.5×; the meter is shown and is < 1% of the
  wage bill; placeholder pricing renders as placeholder; no simulator vocabulary or overpromising
  language in the copy; assumptions stated; URL state round-trips.
- `dom.test.js` (jsdom, **test-only** dependency — the page ships with none): loads `index.html`,
  drives the inputs through DOM events, reads the figures back off the DOM, and runs the
  vocabulary sweep over `document.body.textContent` — static template copy and dynamic output
  alike (D-023: sweeps run over the rendered DOM).

Every advertised behaviour is pinned so that mutating it alone fails a check (D-025).
