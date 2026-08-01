# Go-to-Market

> **Status:** **written** — v1.0.0 planning batch, 2026-07-16. Assumptions are marked inline.
> **Built from:** [summary 01 §10](../pre-planning/summaries/01-vision-and-core-concept.md#10-business-model) ·
> [summary 06 D5](../pre-planning/summaries/06-build1-gating-rulings.md) ·
> [competitive research](../research/pdp-nl-editor-competitive-research.md) ·
> [ADR 0001](../decisions/0001-v1-platform-support.md) / [0007](../decisions/0007-v1-platform-staging.md).

## Purpose

How merchants find pdpd and how they buy it. The distribution rails differ sharply per
platform, and the buying motion is already designed into the product — this document names
it rather than inventing a new one.

## 1. Beachhead: Shopify

Ruled (summary 06 D5b). Rationale on the record: the largest addressable base, the best
app rails, and the default merchant profile pdpd must be excellent at (ADR 0001). The
launch sequence follows the platform staging: **Shopify first, BigCommerce beside it,
WooCommerce in a later build** (ADR 0007).

**The wedge message** (from the research's whitespace + the product's own rulings):

> **Fix your product pages in plain language — without risking them.** pdpd edits only the
> fields you point at, never your theme, never your media, never creates a page, and proves
> every change against the sales it earned. Free until it touches your store.

The claims in that sentence are all product facts (hard constraints, meter, free tier), which
is what makes it a wedge and not copywriting.

> ⚠️ **Amended 2026-07-31 —
> [ADR 0013](../decisions/0013-paid-first-and-write-at-install.md).** pdpd builds and tests the
> **paid tier first** (a build order — **the free tier is unchanged**), and on Shopify the
> merchant grants `write_products` **at install**. Two sentences above are affected, and they
> fail differently:
> - *"Free until it touches your store"* is a **pricing** claim and stays true — pdpd bills at
>   publish, and holding a scope costs nothing. Keep it.
> - *"read-only until your first publish"* — used in onboarding copy
>   ([design 04 flow A](../design/04-key-flows.md)) — is a **permissions** claim and is **false
>   on Shopify**. It must not be shown there.
>
> The motion below still stands. What it must survive on Shopify is a **weaker guarantee**:
> pdpd holds write permission and declines to use it, rather than lacking it. Whether a second,
> read-only Shopify listing should restore the stronger version is open.

## 2. Distribution, per platform

| Platform | Rail | v1.0.0 posture |
|---|---|---|
| **Shopify** | App install (OAuth); App Store later | **Developer approval at minimum is a build-1 requirement** so the connection works on the test store; **the App Store listing is post-build-1**, provided the app works without it (summary 06 D5a). The saturated App Store is a later channel, not the launch channel. |
| **BigCommerce** | Marketplace (far less saturated — ADR 0001) | Ships in v1.0.0; marketplace listing timing is a post-build-1 call. **[ASSUMPTION]** Same "works via API account/dev approval before listing" posture as Shopify. |
| **WooCommerce** | WordPress plugin directory | Future build (ADR 0007); no GTM motion until the adapter ships. |

## 3. The motion: self-serve, bottom-up

The ICP's buying process is already expressed as product (summary 01 §3, §10.5):

1. **Free tier is the funnel.** A skeptical front-line user proves value without publishing
   anything; the judge's warning is the best free advertisement pdpd has. **The motion holds on
   both platforms** — but on Shopify the phrase *"zero write access"* is no longer literally
   true ([ADR 0013](../decisions/0013-paid-first-and-write-at-install.md)): the install grants
   `write_products`, and it is **pdpd's entitlement check** that keeps a free store read-only.
   Sell what remains true and provable — *pdpd never publishes anything you did not approve* —
   rather than a permission pdpd no longer lacks.
2. **The trial is a lever, not a countdown** — pulled by the user, once ever, no card.
3. **The two scary asks are separated** — write access and the card each land at the moment
   their value is most obvious (write scope at first publish; card at first bulk). **The first
   half no longer holds on Shopify:** the write ask moves to install, which is the *earliest*
   moment rather than the most-earned one. The card ask is unchanged, and the honest
   compensation is that the install screen must carry the hard constraints
   ([planning 01 §3](01-product-requirements.md)) plainly — the promise is doing the work the
   withheld scope used to do.
4. **The spend-approval door** ("save the bulk action, go get permission, come back") turns
   a budget ceiling into a purchase conversation with the boss.
5. **Downgrade keeps everything** — every day a downgraded user doesn't pay, their ROI
   charts argue harder that they should.

No sales-assisted motion in v1.0.0. The 20-store merchant enters through the same door —
per-store pricing and the ROI arithmetic are the pitch, not a sales team.
**[ASSUMPTION]** Founder-led (Ry-led) demos for lighthouse accounts, nothing more formal.

## 4. The GTM assets

- **The ROI-calculator page — a build-1 deliverable** (summary 06 D5c); the marketing site
  is **out of scope**. Plan: [`tools/roi-calculator/PLAN.md`](../../tools/roi-calculator/PLAN.md).
  Two framings, defaulting to **capacity gain** (*"the 10,000 pages you were never going to
  get to"*) over cost avoidance — never lead with "fire six of your ten people"; the 3×
  multiplier is the prominent slider, replaced by telemetry once measured (summary 01 §10.9).
- **The test storefronts are the demo** — screenshots, the launch narrative, and the sales
  story come from stores that genuinely run on pdpd (pre-planning context; per-site build
  plans are out of doc scope, summary 06 A3).
- **Spend-triggered swag** — *"free pdpd.ai hats for all that spend"*: a gesture that lands
  at the burst, the moment a merchant has written the biggest cheque of the relationship
  (summary 01 §10.10).
- **"Your credits never expire"** goes on the pricing page (summary 01 R5).

## 5. Positioning against the platform natives

| Against | Their position | pdpd's counter |
|---|---|---|
| **Shopify Sidekick / Magic** | Free with the plan; best-in-class inside the walled garden; struggles with layout restructuring and lacks full design context (research §2.1) | pdpd is cross-platform, renders in *your* CSS, and its safety is **provable** (deterministic veto), not "review it yourself." Sidekick is also the reason the wedge is *not* "AI writes your copy" — it's *safe editing + proof*. |
| **Salesforce Merchant Agent / SAP Joule** | Enterprise-only ($150K+ floors), GMV pricing, platform-locked (research §6–7) | pdpd's entire segment is the one they cannot address; transparent non-GMV pricing is itself a differentiator. |
| **Content tools (Describely, Hypotenuse)** | Copy at scale, $28–$230/mo; no layout/CSS awareness, no in-place write-back guarantees | pdpd edits the page the shopper sees, in place, under version control with ROI attached. |
| **The DIY substitute** (developer + coding agent + repo) | Free-ish, powerful, developer-gated | pdpd's user is the non-developer; the moat is merchant-friendly UX + PDP intelligence + the safety guarantee (research §9). Watched as a risk in [planning 08](08-risks-and-assumptions.md). |

**Positioning sentence:** *the "bring your own store" PDP editor* — every platform vendor's
agent is a moat around its own platform; pdpd is the one that works where you already are.

## 6. What GTM deliberately does not do in v1.0.0

No marketing site; no App Store launch dependency; no enterprise motion (SSO/SOC 2/
procurement — out of ICP); no marketplace-listing connectors (red ocean, research §13); no
paid acquisition assumptions — the plan above is entirely product-led + founder-led.
**[ASSUMPTION]** Content/SEO efforts (e.g. the GEO/AI-search angle the research flags as a
tailwind) are post-build-1 opportunities, not launch requirements.

## Open questions

- [ ] BigCommerce marketplace timing and requirements — verify at build (marked assumption
  in §2).
- [ ] Launch pricing-page copy vs. the placeholder numbers — blocked on the simulator
  ([planning 05](05-pricing-and-packaging.md)).
