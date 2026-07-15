# ROI Calculator — Plan

| | |
|---|---|
| **What** | A **customer-facing** webpage that turns a prospect's own PDP workload into a dollar figure |
| **Who uses it** | **Ry, in a sales conversation** — and eventually the prospect, unattended, on the marketing site |
| **Status** | **plan — not yet built** |
| **Decided** | 2026-07-14 (round 5) — *"this math should turn into an ROI calculator webpage for my sales process"* |
| **Sources** | [summary 01 §10.9](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#109-the-roi-case--the-arithmetic-that-sells) — Ry's worked arithmetic, and the two framings it has to support |
| **Feeds** | [`docs/planning/06-go-to-market.md`](../../docs/planning/06-go-to-market.md) — this **is** the wedge, expressed as a tool |

> **Do not confuse this with the [financial simulator](../financial-simulator/PLAN.md).** They are
> opposites and they must never share a codebase.
>
> | | Financial simulator | **ROI calculator** |
> |---|---|---|
> | Audience | **Ry only. Never a customer.** | **The customer.** |
> | Question | *Does pdpd make money?* | *Does pdpd make **you** money?* |
> | Contains | Our costs, margins, churn, payroll | **None of that. Ever.** |
> | Failure mode | Flattering ourselves | **Overpromising to a prospect** |
>
> The simulator's numbers are commercially sensitive and its assumptions are guesses. **Nothing from
> it may leak into this page.** The only shared value is the published price.

---

## 1. Why this exists

Ry answered [Q42](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#business-model)
— *does flat per-store pricing survive a 20-store merchant paying $3,000/mo?* — not with a pricing
argument but with arithmetic:

> *"A 20-store merchant pays 6 or 7 figures to their tech stack and has a huge payroll, so $3,000/mo
> is arguably insignificant if they free up tens or hundreds of hours of human capital per month."*

**The arithmetic is the sales pitch.** pdpd is not competing against another SaaS line item — it is
competing against **a payroll line**, and against the enormous pile of PDP work that never gets done
because there was never enough human time to do it. A price only looks expensive next to the wrong
denominator, and this page's entire job is to **put the right denominator on screen, in the
prospect's own numbers.**

That makes it a **go-to-market artifact of the first rank**, not a marketing garnish. It is the
clearest statement of pdpd's value the project has produced.

## 2. The model

Deliberately small. **Five inputs, one multiplier, two answers.** If it needs a sixth input, argue
hard first — every additional field is a chance for the prospect to disengage.

### 2.1 Inputs

| Input | Default | Why it's a default and not a constant |
|---|---|---|
| People doing PDP work | 10 | |
| Hours per person per week on PDP work | 30 | |
| Fully-loaded hourly cost | $30 | **Loaded**, not salary — say so in the label, or we understate their cost and undersell ourselves |
| Number of stores | 20 | Drives the subscription line |
| PDPs published per month | *derived, editable* | Defaults from hours ÷ minutes-per-PDP; a prospect who knows their real number should type it |
| **Productivity multiplier** | **3×** | **The headline slider. See [§4](#4-the-multiplier-is-the-whole-argument).** |

### 2.2 The arithmetic

```
current_monthly_wages = people × hours_per_week × 4.3 × hourly_cost

pdpd_subscription     = stores × tier_price
pdpd_meter            = pdps_published × meter_rate

# Framing A — cost avoidance: same output, fewer hours
wages_after           = current_monthly_wages ÷ multiplier
monthly_saving        = current_monthly_wages − (wages_after + pdpd_subscription + pdpd_meter)

# Framing B — capacity gain: same team, same cost, more output
extra_pdps_per_month  = pdps_published × (multiplier − 1)
cost_per_pdp_before   = current_monthly_wages ÷ pdps_published
cost_per_pdp_after    = (current_monthly_wages + pdpd_subscription + pdpd_meter)
                        ÷ (pdps_published × multiplier)
```

**Ry's worked case, which the page must reproduce exactly** (it is the regression test):

| | Manual | With pdpd |
|---|---|---|
| PDP wages | **$38,700 / mo** | $12,900 / mo |
| pdpd subscription (20 × $150) | — | $3,000 / mo |
| pdpd meter (~15,000 × $0.005) | — | **$77 / mo** |
| **Total** | **$38,700** | **$15,977** |
| | | **↓ $22,723 / mo · $272,676 / yr** |

> **Note what the meter does here: $77.** Against a $3,000 subscription and a $38,700 payroll, the
> usage charge is **invisible** — and the page should let the prospect *see* that it's invisible,
> because the single biggest objection to usage-based pricing is fear of an unbounded bill. **The
> honest number is also the reassuring one.** Show the meter line even though it rounds to nothing.
> Especially because it rounds to nothing.

## 3. Two framings, and the default is not the bigger number

**This is the design decision that determines whether the page works.**

| | **Cost avoidance** | **Capacity gain** ← **default** |
|---|---|---|
| Claim | Same PDP output, **fewer hours** | Same team, same cost, **3× the pages** |
| Headline | *"$272,676 a year."* | *"The 10,000 pages you were never going to get to."* |
| Implies | You need fewer people | Your people do the work that matters |

**Lead with capacity gain.** Two reasons, and they are not soft ones:

1. **The buyer is very often the manager of those ten people.** Nobody signs a purchase order whose
   business case is *"my team is 66% redundant."* The cost-avoidance number is real, and it is the
   one that wins a CFO conversation — but it is **the second slide, not the first**, and it should
   be offered as a toggle rather than as the pitch.
2. **Cost avoidance contradicts pdpd's own thesis.** The product exists to *"eliminate the tedious
   manual work… and bring more human creativity to the task"* `[01:03]`. A calculator whose primary
   output is a headcount reduction is **selling a different product than the one we're building**,
   and prospects notice that kind of dissonance even when they can't name it.

**Both numbers are computed and both are shown.** The choice is only which one is the headline, and
the toggle should be one obvious control, not a buried setting.

## 4. The multiplier is the whole argument

Everything on this page rests on **3×** — a number Ry estimated and believes is conservative
(*"I think it will be even more"*). **Every dollar figure the prospect sees is that guess, multiplied
out.** So:

- **It is the page's most prominent control**, not a hidden constant. A prospect who thinks 3× is
  optimistic should be able to drag it to 1.5× **and still see a compelling number** — and if they
  can't, we should know that before we're standing in front of them.
- **It must be defensible out loud.** Where does 3× come from? Right now: judgment. That is
  acceptable for a placeholder and **not** acceptable for a customer-facing claim we make a hundred
  times.
- **And it is measurable — by pdpd itself.** The product already plans to track *"hours of users
  spent in the tool"* against pages published
  ([summary 01 §4.11](../../docs/pre-planning/summaries/01-vision-and-core-concept.md#411-metrics--roi--in-scope-from-day-one)).
  **That is exactly the numerator and denominator of this multiplier.**

> **Build that loop on purpose.** The moment there are real users, the calculator's central claim
> stops being a guess and becomes an **observed median across the customer base** — *"our customers
> average 4.1×"* — which is a categorically stronger sentence than any estimate, and it is a sentence
> **no competitor can copy without having shipped first.** The sales asset gets validated by the
> product it sells. Very few companies get to close that loop; we should not fumble it by hard-coding
> a 3 somewhere it can't be changed.

## 5. Form factor

**Same discipline as the financial simulator, for the same reasons:** a single page, no build step,
no dependencies, opens by double-clicking.

```
tools/roi-calculator/
  index.html        # the whole thing
  calc.js           # pure: inputs → both framings. Testable, no DOM.
  styles.css
  calc.test.js      # node calc.test.js — Ry's worked case is the first test
  README.md
```

**Additional constraints, because this one faces a customer:**

- **It must survive being screenshotted.** The headline number, the inputs that produced it, and the
  multiplier all have to be legible in one frame — a prospect will send this to their boss, and the
  screenshot *is* the sales conversation once we're not in the room.
- **Shareable state in the URL.** Ry configures a prospect's numbers on a call and sends them the
  link. This is one line of code and it is the difference between a demo and a leave-behind.
- **No lead-gate on the first number.** Making someone give up an email before seeing the arithmetic
  turns a proof into a bait. If we want the email, ask *after* the number, to send the PDF.
- **It states its assumptions on the page.** 4.3 weeks/month, "fully-loaded" hourly cost, the
  multiplier. **A calculator whose assumptions are hidden is a calculator nobody believes** — and
  credibility is the entire product we are selling here.

## 6. What this page must never do

- **Never show our costs, margins, or the simulator's assumptions.** Different audience, different
  file, no shared code.
- **Never claim a revenue lift.** We can defend *hours saved* with arithmetic. We cannot yet defend
  *"and your conversion rate goes up"* — that is what pdpd's metrics exist to eventually prove, and
  claiming it before we can show it would poison the one differentiator Ry actually cares about
  (*"it sets this apart from other tools out there"* `[20:24]`). **When we have that data, it goes on
  this page, and not one day sooner.**
- **Never round in our favor.** Include the meter line even at $77. Show the subscription at full
  price. **A number a prospect can audit is worth ten they have to trust.**
