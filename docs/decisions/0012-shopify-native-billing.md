# 0012 — Shopify-sourced merchants bill through Shopify's native Billing API

| | |
|---|---|
| **Status** | **accepted** |
| **Date** | 2026-07-31 |
| **Deciders** | Ry |
| **Source** | Ry's ruling of 2026-07-31, recorded on [#121](https://github.com/wolfpackdata/pdpd-alpha/issues/121) and in [`integrations/shopify-app.md` §4](../integrations/shopify-app.md) · [ADR 0009](0009-v1-application-stack.md) · [ADR 0001](0001-v1-platform-support.md) · [ADR 0010](0010-pre-buy-credit-lifts-the-cap-window.md) |

## Context

[ADR 0009](0009-v1-application-stack.md) picked **Stripe** as pdpd's billing rail, in one row,
for the whole product. That was decided before there was a Shopify app and before anyone asked
what the Shopify App Store requires of an app that charges money.

It requires its own rail. A **listed** Shopify app must charge merchants through Shopify's
**Billing API** — the charge lands on the merchant's own Shopify invoice — and app reviewers
reject apps that send a merchant to an external checkout. [ADR 0001](0001-v1-platform-support.md)
names App Store distribution as one of the reasons Shopify was chosen at all, so the listing is
not an optional extra that could simply be dropped to keep Stripe everywhere.

pdpd's money model makes this more than a swap of payment processor. Billing is
**subscription + a usage meter** (one PDP successfully published,
[planning 05](../planning/05-pricing-and-packaging.md)), and the meter is governed by a
**user-set spend cap** with a pre-run breach forecast and the pre-buy credit door
([ADR 0010](0010-pre-buy-credit-lifts-the-cap-window.md)). Shopify's usage charges carry their
own merchant-approved **capped amount**, so adopting the rail means two caps exist for the same
spend.

## Decision

**Each platform gets its own billing rail as its connector ships. Shopify-sourced merchants are
billed through Shopify's native Billing API; Stripe remains the rail for direct signups.**

1. **This supersedes the Billing row of [ADR 0009](0009-v1-application-stack.md)** — Stripe is
   no longer "the" billing rail, it is the direct-signup rail.
2. **A Shopify-sourced merchant never sees Stripe.** No external payment page, no outbound
   billing link, anywhere in the embedded experience or in the pdpd SPA for that merchant.
3. **The backend composes and executes every billing mutation and usage record.** They are Admin
   GraphQL calls, so [ADR 0011](0011-the-shopify-app-installs-the-backend-calls.md)'s rule
   applies unchanged: only the adapter talks to Shopify. The app owns plan selection UI and the
   merchant approval redirect and return.
4. **pdpd's own spend cap is the inner brake; Shopify's approved capped amount is the outer
   ceiling** — `pdpd_cap <= shopify_capped_amount`, enforced at write time. Raising a cap,
   including [ADR 0010](0010-pre-buy-credit-lifts-the-cap-window.md)'s pre-buy credit, becomes
   one flow with a Shopify approval step inside it.

**The premise, stated so it can be checked later:** this is worth building **because pdpd intends
to list on the App Store**. v1.0.0 itself ships on developer approval — the app working for Ry's
store, no listing ([spec 08 §8](../spec/08-security-and-compliance.md)) — where native billing is
not yet forced. **Submission is the deadline, not v1.0.0.**

## Alternatives considered

| Option | Why not |
|---|---|
| **Stripe everywhere, including Shopify** | Blocks the App Store listing, which ADR 0001 counts as a reason to be on Shopify. Reviewers reject external checkout, and the rejection arrives after the product is built around it. |
| **Shopify Billing everywhere, drop Stripe** | Direct signups and BigCommerce merchants have no Shopify account to bill against. It would make a platform pdpd merely supports into the payment system for merchants who never chose it. |
| **Defer the decision until listing time** | The cap interaction (below) is not a payments detail — it reaches into the meter, the forecast, and the pre-buy door. Discovering it during a listing review would mean re-opening ADR 0010's flow under deadline. |
| **Bill Shopify merchants outside the app entirely** (invoice, direct contract) | Abandons self-serve on the platform whose distribution rails are the point, and reads to a merchant as an attempt to route around Shopify. |

## Consequences

**What this buys us.** A listable app, and a simpler PCI story on that path — the charge is on
the merchant's Shopify invoice and pdpd sees no payment instrument at all. Merchants approve
spend in the surface they already trust.

**What it costs us.** **Two billing implementations, permanently**, over one pricing model that
must stay identical across them — same tiers, same meter, same rebate ladder — or pdpd's pricing
page stops being true for half its users. Shopify's revenue share applies to Shopify-sourced
revenue and is **not modeled in the financial simulator**
([planning 05 §10](../planning/05-pricing-and-packaging.md)); the ruled launch numbers were set
without it.

**The cap invariant is the sharp edge.** If the outer ceiling were the binding one, a merchant
would meet it as a **failed charge after a PDP was already published** — metered work pdpd cannot
bill and cannot un-publish. That is why the inner brake must be the one that ever fires.

**What it makes harder to change later.** Unifying the rails. Once subscription state, meter
events, and credit ledgers have two sources of truth for their money side, consolidating means
migrating live subscriptions on a platform that owns the billing relationship.

## Open — carried, not decided here

- **Shopify's current revenue-share terms**, and whether the Billing API needs a scope of its own
  — **verify at build**, not assumptions to code against.
- **The cap re-consent flow**: raising `pdpd_cap` above the approved `shopify_capped_amount`
  needs a merchant approval round trip inside a flow ADR 0010 wrote as immediate.
- **Trial mapping**: pdpd's once-ever 30-day trial versus Shopify's trial semantics. The trial
  ships as ruled; what needs settling is how it is expressed on a rail that has its own trial
  primitives.

## Revisit when

- **The App Store listing is abandoned** — the whole premise of this ADR goes with it.
- **Shopify's terms change materially** (revenue share, usage-charge caps, or the external-payment
  prohibition).
- **A third rail appears** — a second platform requiring its own billing means the per-platform
  rail is a pattern, and belongs behind an interface rather than in two bespoke implementations.
