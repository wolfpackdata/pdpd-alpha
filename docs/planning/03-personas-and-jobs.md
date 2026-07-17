# Personas & Jobs to Be Done

> **Status:** **written** — v1.0.0 planning batch, 2026-07-16. Assumptions are marked inline.
> **Built from:** the settled pre-planning-summary-docs
> ([01 §3](../pre-planning/summaries/01-vision-and-core-concept.md#3-users--personas) ·
> [02 §3](../pre-planning/summaries/02-external-source-context.md#3-users--personas) ·
> [03](../pre-planning/summaries/03-mobile-build-1-scope.md) ·
> [06](../pre-planning/summaries/06-build1-gating-rulings.md)) and the
> [competitive research](../research/pdp-nl-editor-competitive-research.md).

## Purpose

Who actually sits in front of pdpd. The research says the moat is a merchant-friendly,
non-developer UX — that only holds if we know precisely who that non-developer is.

## 1. The ICP — one rule, not a size band

**The ICP is defined by tech-stack autonomy, not company size** (summary 01 §3, R4):

- **In:** any e-commerce team whose stack is bespoke and built as-needed — no central
  authority deciding what an employee may install. *"There are $4B/year e-comm companies
  running 20 different stores and still doing PDP updates manually."*
- **Out:** enterprises with bureaucratic restrictions on tools outside a prescribed corporate
  stack, and anyone on Salesforce or a comparable AI-heavy suite. Not because they're big —
  because they cannot say yes.

The qualifying question: *"can this person connect a new tool to their store without asking a
committee?"* Nothing in the product may be sized, priced, or positioned by revenue, headcount,
or catalog size. Consequences carried through the doc set: the buyer and the user are often
the same person; the purchase is bottom-up (survives a credit card, not procurement); the
20-store merchant is an ICP case, not an agency edge case; and both scale targets — the
100-listing batch and the million-SKU catalog — are one ICP's two ends.

## 2. Primary personas

| Persona | Role in the product | Technical depth | What they own |
|---|---|---|---|
| **Front-line content editor** | The daily user, and who the interface is designed for. Works in natural language, not code. Doesn't control the budget — the *save the bulk action, go get approval* door exists for them. | Proficient with browser apps; zero dev skills assumed. Merchant-native vocabulary (SKU, PDP, variant), zero git/AI jargon. | The catalog's content quality, page by page. |
| **E-commerce founder / operator** | The buyer, and often also a user. Wants ROI reporting, catalog-scale leverage, and a guarantee the tool won't break the store. Sees metrics/ROI by default (admin surface). | Varies; can connect a store and grant scopes. | The P&L, the tool budget, the write-scope decision. |
| **The boss** | Never logs in. The reporting exists to be shown to them — *"so the users can show their boss how much ROI they're getting."* | n/a | Headcount and spend approval. |

The product's permission split mirrors the personas: **admin** users hold the AI settings,
the store-level context, metrics visibility grants, and team settings; **regular** users get
the editing loop and their own store-user-level context (summaries 01 R7 Q25, 04 §5).

## 3. Secondary personas

| Persona | Why pdpd fits | Comes from |
|---|---|---|
| **Technical-catalog merchant** (automotive, electronics, music/audio) | Lives by part numbers, fit, supersession; the manufacturer site is the authority — the external-source add-on is for them. | summary 02 §3 |
| **New store standing up whole brands** | Populates many PDPs from a brand's source fast via the group rule, then keeps them current. | summary 02 §3 |
| **Stable-catalog merchant** | Treats a spreadsheet or upload as the source of truth; served by upload-as-source. | summary 02 §3 |
| **Outdoors/adventure retailer** | Manufacturer tested-product caveats reflected in descriptions (parked as its own relationship type). | summary 02 §15 |
| **Multi-store operator** (the 20-store, $4B case) | Per-store pricing survives because the comparison is a payroll line, not a SaaS bill; account layer exists purely for store switching. | summaries 01 §10.9, 06 B1 |
| **On-the-road admin** (any of the above, on a phone) | The mobile view's three jobs: check metrics, fix a teammate's setting, revert a bad batch the moment it's spotted. | summary 03 |

Deliberately **not** personas: the agency-as-reseller (folded into multi-store), the
enterprise procurement officer, and the developer — pdpd is not an IDE tool, and the
developer + coding agent + repo combination is a named competitive risk, not a user
([`08-risks-and-assumptions.md`](08-risks-and-assumptions.md)).

## 4. Jobs to be done — in the user's words

1. *"Make this page conversational, pull the part numbers into a table at the top, cut the
   salesy lingo, give it an outdoorsy mountain tone."* — the canonical prompt (summary 01
   §14); fix/beautify one page without touching code.
2. *"Do that to everything in this collection — but show me one working live first."* —
   bulk with the evidence gate.
3. *"Prove last month's edits earned money, so I can show my boss."* — the ROI report
   against pre-edit baselines.
4. *"Put this catalog right once."* — the burst: a full-catalog remediation nobody would
   ever authorize as manual labor (summary 01 §10.10).
5. *"Keep my pages current with the manufacturer without me checking."* — the scheduled
   source watch; part-number supersession.
6. *"Undo what just happened, from wherever I am."* — revert, including a whole batch, from
   a phone.
7. *"Fill out my description with all of the manufacturer's details."* — field-to-source
   binding, live.
8. *"Let me try it without letting it touch anything."* — the read-only free tier; the
   judge's warning as the demo.

## 5. What each persona does today instead, and what it costs

| Today | Cost |
|---|---|
| Hand-editing one listing at a time in the platform admin | ~15 min/page; tedium crowds out creative work; at 10 staff × 30 hrs/wk ≈ **$38,700/mo** in PDP wages (summary 01 §10.9) |
| Flat-file / CSV round-trips | Error-prone at scale; no version control, no proof, no safety check |
| "Gen AI one by one" — pasting into a chatbot | No site CSS, no preservation guarantee, no publish path, no metrics |
| Dev tickets to an agency ($200–$400/hr) | Two-week turnarounds; a named churn driver off enterprise platforms (research §6.5) |
| Nothing — the catalog stays broken | The million-SKU case: ~250,000 hours of labor nobody authorizes, so *"the alternative to pdpd is that it never happens"* |

## Open questions

- [ ] _(none — §1–§5 trace to summaries 01/02/03/06 and the standing research)_
