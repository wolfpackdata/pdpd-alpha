# 01 — Vision & Core Concept

| | |
|---|---|
| **Source transcripts** | [`../transcripts/01-vision-and-core-concept.md`](../transcripts/01-vision-and-core-concept.md) |
| **Recorded** | 2026-07-13 |
| **Summarized** | 2026-07-13 |
| **Status** | draft → **under review** → settled |
| **Editing rounds** | **Round 1 — 2026-07-13** (Ry ruled on 7 of 29 questions; see [§13](#13-open-questions--contradictions)) |

> **Not settled.** Nothing in [`planning/`](../../planning/), [`spec/`](../../spec/), or
> [`design/`](../../design/) may be written from this document until its status reads
> `settled`. [§13](#13-open-questions--contradictions) is the agenda for getting it there.
>
> **Round 1 rulings are folded in below** and marked **[RULED — R1]**. Six of the seven
> blocking questions are answered; the seventh (Q17, the preservation judge) was handed back
> to Claude as a research task, and Q5/Q20 (version-control storage) as a recommendation to
> bring back. Everything still tagged `[UNCLEAR]` or `[EXPLORING]` remains open.

## Conviction key

- **[DECIDED]** — Ry stated it as a settled call.
- **[LEANING]** — a clear preference, but still open to argument.
- **[EXPLORING]** — thinking out loud; no commitment.
- **[UNCLEAR]** — said, but ambiguous or contradicted elsewhere. Needs a ruling.

Citations are timestamps into the transcript, e.g. `[09:21]`.

---

## 1. The idea in one paragraph

pdpd is a tool for working on **Product Description Pages** — the product page body that
e-commerce teams edit by hand today. A user connects their store (Shopify, WooCommerce, or
BigCommerce), pdpd learns the site's styling, and the user opens one PDP inside pdpd and
describes in plain language what they want it to become: *make this conversational, pull the
part numbers into a table at the top, cut the salesy lingo, give it an outdoorsy mountain
tone.* pdpd renders the before and the after side by side in the site's own CSS, in a sandbox
that never touches the live store. The user iterates in conversation until they like an
option, pdpd checks the new version didn't drop anything the old one carried, and only then
does it push — and it pushes **only to specific fields** (the description field, or a metafield
the user points at), never a whole page and **never a new page**. Every published version is
kept under GitHub-like version control so the user can always revert, compare, or A/B. Once a
page is edited, pdpd tracks its traffic, revenue, and conversion against the pre-edit baseline,
so the work has a provable ROI. The single-page loop is then the *evidence gate* for bulk: you
must publish one page live and approve it before pdpd will apply the same logic across a
hundred, or ten thousand. `[00:30]` `[04:45]` `[09:21]` `[16:15]` `[20:24]`

The point is not to automate description writing. It is to **delete the data entry and leave
the creativity**: *"eliminate the tedious manual work of making excellent descriptions and
bring more human creativity to the task."* `[01:03]`

## 2. Problem & who has it

- **The pain is manual, repetitive PDP editing.** Front-line e-commerce staff edit product
  content by hand, one listing at a time, and the tedium crowds out the creative work that
  actually moves the number. **[DECIDED]** `[00:30]` `[01:03]`
- **The proof problem sits right behind it.** Teams can't show that a content change earned
  anything, so PDP work is unfunded and unprioritized. Ry treats this as the thing that
  separates pdpd from the field, and traces it to his own operating experience *"from the P&L
  all the way down to the front line."* **[DECIDED]** `[22:03]`
- **The fear problem is the third.** The reason merchants don't let tools near their product
  pages is that PDPs carry custom code, third-party app hooks, and advertising integrations,
  and breaking them is *"just brutal for the client… we will get terrible reviews and we will
  break sites."* **[DECIDED]** `[11:18]`

## 3. Users & personas

| Who | Role in the product |
|---|---|
| **E-commerce founders / operators** | The buyer. Wants ROI reporting, catalog-scale leverage, and a guarantee the tool won't break the store. `[00:30]` `[22:03]` |
| **Front-line content editors** | The daily user, and the one the interface is designed for: *"a lot of front-line people who currently manually edit e-commerce content."* Works in natural language, not code. `[00:30]` `[05:36]` |
| **The boss the user reports to** | Never logs in, but the reporting exists to be shown to them — *"so the users can show their boss how much ROI they're getting."* `[22:03]` |

**[UNCLEAR]** Nothing was said about company size, team size, or whether an agency managing
several stores is a target. → [Q3](#users--personas-1)

## 4. Capabilities & features

### 4.1 Site & style ingestion — three paths

pdpd has to render a PDP the way the merchant's own site renders it, which means getting the
site's CSS. Three routes, all named: **[DECIDED]** that all three exist. `[02:10]`–`[03:43]`

| Path | How | Notes |
|---|---|---|
| **A. URL** | User enters a site URL; an agent crawls it and *"is taught how to learn a CSS and write a new one."* | The most convenient, the least reliable. `[02:10]` |
| **B. File upload** | User uploads their own stylesheet from a local path — *"that way you know that PDPD is getting exactly your site."* | The escape hatch, and the fallback when A and C fail. **[DECIDED]** `[02:42]` |
| **C. Platform API** | User signs into Shopify / WooCommerce / BigCommerce from inside pdpd and grants access; the connector reads the styling directly. *"A very easy fail-safe way to get exactly the site's styling."* | Ry's preferred path. **[LEANING]** `[03:12]` |

> **[RULED — R1] pdpd never writes the merchant's CSS.** The style agent learns the site's CSS
> *well enough to render a faithful preview* — nothing more. Ry's framing: *"we will never edit
> the site's actual CSS, just like a front-end employee couldn't."* The transcript's *"write a
> new one"* `[02:10]` is therefore about pdpd's internal preview stylesheet, not the merchant's.
>
> This is a **third hard constraint**, and it belongs beside the other two (never create a page,
> never write outside the designated field): **never modify theme or stylesheet assets.** Its
> practical consequence is a scope consequence — pdpd should ask for **no theme-write scope on
> any platform**, which is also the cheapest possible answer to an app-store reviewer. It also
> sets a hard bound on what the AI may emit: new markup must style itself using classes the
> merchant's stylesheet **already** defines, or with self-contained inline styles. Any generated
> HTML that would need a new CSS rule to look right is a bug, not a feature.

### 4.2 Site-map / catalog learning

A second agent (*"another agent. Or skill set"*) reads the site's **sitemap** to learn how to
navigate it — chiefly to learn *"where PDP files live in what subfolder of the domain. Because
that's where the work is going to occur."* **[EXPLORING]** — the intent is clear, the mechanism
is not (a platform-API connection already knows where products are; see
[Q8](#site--style-ingestion)). `[03:43]`

### 4.3 Single-PDP editing in the sandbox — **the core loop**

The heart of the product, and everything else's prerequisite. **[DECIDED]** `[04:45]`–`[08:24]`

1. User picks one PDP from the connected store.
2. User writes a natural-language prompt describing the outcome they want. Ry's own example
   is the best spec of the feature that exists — see [§14](#14-notable-verbatim).
3. pdpd runs its skills/agents and produces **an option**: a new PDP rendered **in the site's
   loaded CSS**.
4. The user sees **before and after** — *"either left panel, right panel or a carousel."*
   `[06:35]`
5. The user iterates conversationally. Each turn either **overwrites the current option or
   forks a new one** — option 1, option 2, option 3 — and they can move between them. `[07:13]`
6. **Nothing has touched the live site at any point in this loop.** *"They're just completely
   in a safe sandbox."* **[DECIDED]** `[07:13]`

The kinds of improvement the loop is for, in Ry's words: break a wall of text into bullets and
tables; add product images where there's only one; build an explanatory graphic showing where
the product fits in a workflow; add tabs for things like specifications. `[04:45]`

### 4.4 Asset upload & placement

*"Anything at all can be uploaded"* — another product view, a close-up, an infographic. Assets
land in the sandbox first, never the live site. On upload, pdpd **prompts back**: *"asset
saved, where would you like to put this on the PDP you're working on, or would you just like to
store it for later?"* The user answers in natural language — *"put it in the main image carousel,"*
*"put it in the description body where you think is necessary,"* or somewhere theme-specific.
**[DECIDED]** `[07:40]`

Note the implication: there is a **persistent asset library** per account, not just per edit.
**[LEANING]** — implied by *"store it for later,"* never stated outright. → [Q12](#assets)

### 4.5 The preservation judge (pre-publish integrity check)

When the user settles on a layout, **a separate agent judges the final version against the
original input** and *"makes sure that it contains everything that the input had as far as
technical backend that wouldn't be lost on the update."* Ry flags this as the piece that
*"still requires R&D and a lot of testing"* before a push can be called safe. **[DECIDED] that
it exists; [EXPLORING] how.** `[08:43]`

This is the technical crux of the product. Everything about pdpd being trustworthy runs through
this agent. → [Q17](#publishing--safety)

### 4.6 Publishing — the hard constraints

Stated with more force than anything else in the recording. **[DECIDED]**, all of it.

- **Never create a new page. Ever. On any platform.** *"That is a hard constraint… We are never,
  ever going to create a new page."* Rationale: loose, unlinked pages are *"bad for SEO and bad
  for their advertising connections"* — page creation stays entirely in the merchant's hands.
  `[09:21]`
- **Write to individual fields only.** The push is *"API calls to individual properties or
  variables on the platform"* — in Shopify, the description field or a **metafield the user
  points us at** — *"and not touch anything else."* `[10:01]`
- **Read the whole page before and after the push.** The merchant grants this in the terms of
  use at the moment they ask to publish. Purpose: hold a **source of truth** before any change,
  because the PDP may carry custom code wired into third-party apps and advertising, and
  *"it's crucial that PDPD not interfere with that code."* `[11:18]`
- **Diff and paper trail.** Compare before/after against what the user provided, keep the trail,
  *"so we can always revert."* `[12:13]`

**[UNCLEAR]** BigCommerce and WooCommerce field mechanics — *"I don't know how BigCommerce and
WooCommerce would be different, but it's probably very similar."* `[10:01]` → [Q14](#publishing--safety)

### 4.7 Version control

*"GitHub-like version control on every piece of PDP that the customer uses the tool to edit."*
**[DECIDED]** `[12:37]`

- Keep the **pristine original** — *"the version that they sent us that has never been touched
  by PDP"* — forever.
- Keep **every version they publish**.
- **Do not** keep every conversational iteration: *"We don't necessarily need to save every
  iteration that they do interfacing with the natural language. But I do want to save any
  version that they post to their site."* **[LEANING]** — worth re-litigating, see
  [Q19](#version-control--ab).
- Implementation preference: **actual Git**, if it fits — *"if I can use [Git] to do the version
  tracking per account… that would be great because I know GitHub and love it. Uhm, but if
  there's some other version control front end that's better, I will adopt that instead."*
  **[LEANING]** `[24:30]` (transcript reads "GIMP" — see [§16](#16-transcription-notes))

### 4.8 A/B testing — versions yes, test engine probably no

Version history unlocks A/B: mark one version **A**, another **B**, and compare on conversion,
revenue (trailing 30 / trailing 90), traffic, and click-through rate. `[13:19]`

But Ry talks himself to a scope call in real time: using the platform's built-in metrics would
be *"quite simple… but not very good,"* so *"running the A-B test is out of scope, but we can
set the data up for another A-B testing platform to easily use multiple versions from within
[pdpd]."* **[LEANING — out of scope for v1]** `[14:07]`

Open even so: *"how to host the alternate versions will have to be written into this plan."*
`[15:03]` → [Q21](#version-control--ab)

> **[RULED — R1] All A/B functionality is deferred to v2** — not just the test engine, but the
> version-marking and data hand-off too. This retires the hardest unresolved problem in the
> recording (Q21: *something has to host version B, but pdpd may never create a page*) rather
> than solving it under time pressure.
>
> **What v1 still owes v2:** the version history must be *capable* of supporting A/B later —
> every published version addressable, immutable, and attributable to a date so a metrics window
> can be attached to it. That is free if the version model is right, and expensive to retrofit if
> it isn't. **No A/B feature in v1; no v1 decision that forecloses A/B in v2.**

### 4.9 Preview / sandbox-site publishing

*"An additional feature that I want to explore"*: publish to a **preview or test store** instead
of the live one. Ry expects bigger companies to require it. Shopify supports multiple test
sites; picking one from inside pdpd should be *"a very frictionless option."* For users running
pdpd with no store connection, they can paste a test-site URL instead. Any friction between the
preview path and the live path must be **documented well**. **[EXPLORING]** `[15:03]`

### 4.10 Bulk actions — gated on published evidence

The scale play, and the most procedurally specific thing in the recording. **[DECIDED]** `[16:15]`–`[20:23]`

**Selection.** The whole catalog, a collection, everything whose **URL** shares a pattern, or
everything whose **title** shares a pattern. `[16:21]`

**The evidence gate — a hard constraint.** The user *must* first take one PDP through the normal
loop and **publish it to their live site**. Not to a preview — to the live site, so they can
confirm the real listing still works. `[16:56]`

**The flow, in Ry's order:**

1. Edit one representative PDP in the sandbox, approve it, publish it live. `[18:20]`
2. Verify the live page by hand: *"make sure images load, make sure the images are loading into
   their media library on their site."* `[18:23]`
3. Return to pdpd, where the bulk action sits **queued, pending evidence and approval**. `[18:34]`
4. Supply the **evidence** — the link to that one published page (picked from inside pdpd, or
   pasted as a URL) — and approve: *"I approve this, it looks good."* `[18:42]`
5. Agents take the approved page as **the source of truth** and apply the same logic across the
   selected PDPs. `[18:56]`
6. **Pre-flight each target:** read every PDP in the batch *first* and check the new formatting
   applies. If a page *"looks wildly different than the user's input,"* **flag it, don't touch
   it**, and drop it into a **review-before-apply bucket**. `[19:00]` `[19:21]`
7. Push only the fields/variables — same field-scoped constraint as a single push. `[19:34]`
8. **Spot-check at the end:** ~**10% of the batch, capped at 25 listings**, compared against the
   original. `[19:34]`
9. **Report**, and prompt the user to work the skipped bucket — which *"could also flag to the
   user issues that they didn't know existed."* `[20:07]`

**Cost is an explicit constraint:** *"we're going to have to optimize model use and content
reading, so token use doesn't go out of control for these actions."* `[19:58]`

Worked example Ry gave: 100 listings for the same water gun in different models and sizes — a
spec table at the top, feature bullets, two paragraphs of brand voice at the bottom, and the
same branding image in the carousel across all 100. `[17:35]`

### 4.11 Metrics & ROI — in scope from day one

**[DECIDED]**, and explicitly framed as the differentiator: *"a key feature that has to be in
scope from the beginning because it sets this apart from other tools out there."* `[20:24]`–`[23:47]`

- **What's tracked, per edited SKU:** traffic, revenue, conversion if the platform gives it,
  and *"really the top five KPIs that the platform can give us about that SKU."* `[20:24]`
- **Baselines:** pull the page's pre-edit revenue so pdpd can show **trailing 30 / 90 / 365**
  before-vs-after, with percent change on demand. `[21:06]`
- **Opt-in:** ask the user whether to track, and *"highly recommend it."* `[20:54]`
- **Not our system of record.** pdpd queries the platform's own reports so the numbers match
  what the merchant already sees: *"All we're going to do is download them, do math and populate
  those values in PDPD. We're not going to actually track that revenue data ourself in some
  difficult way."* **[DECIDED]** `[23:24]`
- **Internal use too:** revenue flowing through pages pdpd touched, and rough ROI as *"hours of
  users spent in the tool"* against revenue on those pages. `[21:06]`
- **Later, at data scale:** with e.g. 10,000 SKUs edited over a year, catalog-wide reports — top
  10 lists, percent changes — *"powerful because they're easy to understand and real-time,
  without needing to do heavy statistics or have massive data models."* **[EXPLORING]** `[22:33]`

### 4.12 SEO description generation

After the user settles their new PDP, offer: *"would you like to generate SEO content for
this?"* Propose it, and push it to **its own field** — same field-scoped safety as everything
else. **[LEANING]** `[10:44]`

### 4.13 Claude's proposed primary / secondary split

> Ry explicitly delegated this: *"There are many features which I'm going to have Claude break
> into primary and secondary because he'll do a better job than me."* `[01:36]` The split below
> is Claude's; **Ry ruled on it in round 1** — the ruling is the box at the end of this section,
> and it is what governs. Read the two tables as a *dependency order*, not a release plan.

The ordering principle: **the single-page loop is the spine, and the publish-safety machinery is
what makes the spine load-bearing.** Bulk, metrics, and A/B all consume artifacts that only the
spine produces (a published version, a pristine baseline, an approved exemplar), so nothing
above the line can be traded away without collapsing what sits below it.

**Primary — pdpd is not pdpd without these:**

| # | Capability | Why it's primary |
|---|---|---|
| P1 | Platform connect + catalog read (Shopify, Woo, BigCommerce) | Nothing happens without a store. |
| P2 | Style ingestion (upload path at minimum) | Without site CSS, the before/after render is a lie. |
| P3 | Single-PDP NL editing loop + before/after render | The product. |
| P4 | Asset upload & placement | Named as part of the basic loop, not an add-on. `[07:40]` |
| P5 | Preservation judge | The thing standing between us and *"we will break sites."* |
| P6 | Field-scoped publish: whole-page read → diff → paper trail → revert | The hard constraints. Non-negotiable. |
| P7 | Version control (pristine original + every published version) | Required for revert, which P6 promises. |
| P8 | Metrics & ROI baselines | Ry ruled this in scope from day one, and it must start collecting *at first edit* or the baseline is gone forever. |

**Secondary — the leverage layer, immediately after:**

| # | Capability | Depends on |
|---|---|---|
| S1 | **Bulk actions** with the evidence gate, flag bucket, and spot-check | All of P1–P8. Highest-value item in the product, and *architecturally* it is a loop around the spine — which is exactly why it can't come first. |
| S2 | SEO field generation | P6 |
| S3 | Preview / test-store publishing target | P6 |
| S4 | A/B version marking + data hand-off to an external A/B tool | P7, P8 |
| S5 | Catalog-wide reporting, top-10 lists | P8 at data scale |

**Deliberately not now:** running the A/B test engine ourselves `[14:07]`; Magento/Adobe Commerce
and custom sites `[01:36]`; anything that writes to a page beyond its designated fields.

> **[RULED — R1] Bulk ships in the first shippable version, and A/B does not.** The split above
> survives as a *dependency order*, not a release boundary. Corrected:
>
> | | Capability |
> |---|---|
> | **v1 — must ship** | P1–P8 **plus bulk actions (S1)**, SEO field generation (S2), and the free-tier read-only path (see [§10](#10-business-model)). |
> | **v1 — if it's cheap** | Preview / test-store publishing (S3). Still `[EXPLORING]`; nothing depends on it. |
> | **v2** | All A/B (S4). Catalog-wide reporting and the data-science layer (S5) — they need a year of data before they can say anything true. |
>
> "Secondary" now means only *"built on top of the spine, therefore built second"* — same
> release, later in the dependency graph. **Bulk is the reason a founder buys pdpd, and it is
> in v1.** `[Q1, Q2 — resolved]`

## 5. User flows

**Flow A — connect.** Sign in → connect Shopify/Woo/BigCommerce (or upload CSS / paste a URL) →
pdpd ingests styling → pdpd reads the sitemap and learns where PDPs live. `[02:10]`–`[04:13]`

**Flow B — edit one PDP (the core loop).** Pick a PDP → prompt in natural language → pdpd
generates option 1 → view before/after side-by-side or in a carousel, rendered in the site's CSS
→ iterate conversationally (overwrite the option, or fork option 2, option 3) → upload assets,
answer *"where should this go?"* → settle on a version → preservation judge compares it to the
original → approve → **the publish step forks by tier [R1]:**

- **Free / read-only:** pdpd puts the finished description (and SEO text) on the **clipboard**;
  the user pastes it into their platform's back end. pdpd writes nothing and still records the
  version. → [Q31](#the-free-read-only-tier--new-questions-from-the-r1-ruling)
- **Paid / connected:** pdpd reads the live page whole, pushes **only the designated field(s)**,
  reads it back, diffs, and files the paper trail.

→ offer SEO content → version saved. `[04:45]`–`[12:35]`

**Flow C — bulk.** Select the set (catalog / collection / URL pattern / title pattern) → pdpd
holds the action **pending evidence** → user runs Flow B on one representative PDP **all the way
to live** → user verifies the live listing by hand → user supplies the published page as evidence
and approves → agents read every target first, apply, and **skip anything that diverges wildly**
into a review bucket → push field-scoped changes → spot-check ~10% (≤25) against originals →
report, and route the user to the skipped bucket. `[16:15]`–`[20:23]`

**Flow D — prove it worked.** Metrics accrue per edited SKU against the pre-edit trailing
30/90/365 baseline → user pulls a percent-change report → optionally marks version A and version
B and hands the data to an external A/B tool. `[13:19]` `[20:24]`

## 6. Data, platforms & integrations

- **Platforms, v1:** Shopify, WooCommerce, BigCommerce. **[DECIDED]**, and already ratified in
  [ADR 0001](../../decisions/0001-v1-platform-support.md). `[01:36]`
- **Explicitly excluded:** Magento and custom sites — *"because they will do this kind of thing
  on their own."* **[DECIDED]** `[01:36]`
- **Ingested:** site CSS/theme styling; sitemap; the PDP's full page HTML (before and after every
  push); product fields and metafields; platform analytics (traffic, revenue, conversion, top
  KPIs per SKU); user-uploaded assets.
- **Written back:** the product description field, or a **user-designated metafield**; an SEO
  field; images into the merchant's media library (implied by *"make sure the images are loading
  into their media library on their site"* `[18:23]`). **Nothing else, ever.**
- **Access scope — resolved, and it turned out to be the pricing model.** **[RULED — R1]**
  There are **two tiers of connection, and they are two different products:**

  | | **Read-only (forever free)** | **Connected (paid)** |
  |---|---|---|
  | **Auth** | Read scopes only | A **second, explicit authorization** granting write to the designated field(s) |
  | **How changes reach the store** | **Copy to clipboard** — the user pastes the new description or SEO text into their platform's back end by hand | pdpd pushes via API |
  | **What the user gets** | The full editing loop: connect, style ingest, NL editing, before/after render, assets, preservation check, **and version control of what they copied out** | Everything, plus **post-to-site and bulk actions** |
  | **What pdpd risks** | Nothing. It cannot write. | Everything the hard constraints exist to protect |

  This is a very good shape and it does three things at once. It makes the **free tier genuinely
  useful** rather than crippled — the whole creative loop works, only the last inch is manual.
  It makes **write access a deliberate, separately-consented act**, which is exactly the story an
  app-store reviewer wants to hear and exactly the story a nervous merchant wants to hear. And it
  puts the **paid line precisely where pdpd takes on risk and cost** — post-to-site and bulk are
  the features that consume tokens and touch live stores. `[Q13, Q28 — partly resolved]`

- **Consequence for the architecture:** the write path is not a config flag bolted onto the read
  path. **Read-only must be a first-class, fully-supported mode**, not a degraded one — which
  means the publish step is a *plug-in destination* (clipboard | live store | preview store), and
  version control must work with **no store write access at all** (see [Q19/Q20](#version-control--ab):
  in free mode there is no "published version" event to hang history on — history has to hang on
  *"the version the user exported"*).

## 7. AI behavior & guardrails

**May act on its own:** draft PDP options from a prompt; learn a site's CSS and sitemap; suggest
asset placement; propose SEO content; read pages.

**Requires explicit human approval:** *any* write to a live store; the bulk action (twice over —
approval of the exemplar, then approval of the batch against it).

**Must never:** create a page on a merchant's site `[09:21]`; write outside the designated
field(s) `[10:01]`; disturb custom code, third-party app hooks, or advertising integrations
`[11:18]`; publish without a preservation-judge pass `[08:43]`; publish without a pre- and
post-read of the whole page and a diff on file `[12:13]`.

**Must refuse to act, and escalate to a human, when:** a bulk target *"looks wildly different
than the user's input"* — flag it, skip it, bucket it for review. `[19:21]`

**Cost is a guardrail, not just a bill:** model use and page reading must be optimized so token
spend on bulk *"doesn't go out of control."* `[19:58]`

## 8. Design & UX cues

- **Before/after is the primary view** — left panel / right panel, *or* a carousel. Both were
  named; the choice is open. `[06:35]` → [Q23](#design--ux)
- **The after must render in the merchant's own CSS.** A generic preview would defeat the
  purpose. `[06:35]`
- **Conversation with named options.** *"It becomes conversational and they can look at option
  one, option two, do option three as they iterate through."* `[07:13]`
- **The system asks questions back.** Uploading an asset triggers a prompt, not a silent save.
  `[07:40]`
- **The bulk queue is a first-class object with a state** — queued / pending evidence / approved
  / running / reported — plus a **review-before-apply bucket** the user works afterward. `[18:34]`
- **Reports are for showing your boss.** Percent change, trailing windows, top-10 lists; legible
  at a glance, *"without needing to do heavy statistics."* `[22:03]` `[22:33]`
- No visual references, no app comparisons, no brand direction given in this recording.
  → [Q24](#design--ux)

## 9. Scale & non-functional constraints

| Constraint | Value | Source |
|---|---|---|
| Bulk batch, worked example | 100 listings | `[17:35]` |
| Catalog scale, stated ambition | 10,000 SKUs edited per customer per year; catalog-wide reporting | `[22:33]` |
| Repo-level ambition | *"up to millions"* of PDPs | [`CLAUDE.md`](../../../CLAUDE.md) — **not said in this transcript**; reconcile → [Q26](#scale--constraints) |
| Bulk spot-check | ~10% of the batch, **max 25 listings** | `[19:34]` |
| Token/model cost | Must be actively optimized; named as a real risk | `[19:58]` |
| Metrics windows | Trailing 30 / 90 / 365 | `[21:06]` |
| Metrics fidelity | Must match the platform's own reports exactly | `[23:24]` |

**Cloud architecture & the certification.** The project is framed as *"a cloud architecture
project"* Ry will line up with studying for the **CCA-F** — *"but that is a secondary thing, the
primary thing is building the PDPD application."* `[00:00]`

> **[RULED — R1] CCA-F is Anthropic's *Claude Certified Architect – Foundations*** — not a cloud-
> vendor certification. pdpd is Ry's portfolio project for it. **It therefore constrains no part
> of the stack**, and my earlier worry that it quietly pre-decided AWS-vs-GCP-vs-Azure was
> misplaced. `[Q27 — resolved]`
>
> It does have one real consequence, and it is a happy one: the exam's domains — agentic
> architecture and orchestration, tool design and MCP, prompt engineering and structured output,
> context management and reliability — **are the same surfaces pdpd's hardest problems live on**
> (the style agent, the preservation judge, the bulk fan-out, the token budget). Building pdpd
> well *is* the study. Where the spec has a choice between an ad-hoc mechanism and a principled
> agentic one, that's a reason to take the principled one — but never a reason to add an agent
> where plain code is correct.
>
> **The cloud vendor remains an open decision, unconstrained by this.** It is a v1 architecture
> call and I'll bring a recommendation with the tech-stack work. → [Q30](#tech--stack)

## 10. Business model

**Not in the recording — established in editing round 1.** **[RULED — R1]**

**A forever-free read-only tier, and a paid tier defined by write access.**

- **Free, forever, read-only.** The user connects (or uploads CSS / pastes a URL), edits PDPs in
  the sandbox with the full natural-language loop, sees before/after in their own styling, and
  then **copies the finished description or SEO text to the clipboard** and pastes it into their
  platform's back end themselves. No write scope is requested. Version control still works on
  this path.
- **Paid.** **Post-to-site** and **bulk actions** — the two capabilities that require write
  authorization, touch live stores, and burn tokens at scale. Gated behind a further auth step.

**Why this is the right line** (and worth defending against future pressure to move it): the
free tier costs pdpd inference but takes on **zero risk to a merchant's store**, and it lets a
skeptical front-line user prove the tool's value *before* their boss is ever asked to grant a
write scope. The paid tier begins at precisely the point where pdpd's costs and liabilities
begin. Free-tier users also generate the thing pdpd needs most in year one: **evidence that the
edits are good**, produced by people who never had to trust us with write access.

**Still open** — the *shape* of the paid tier (per seat / per store / per edited SKU / per bulk
run / platform-app-store subscription), and how it prices against token cost `[19:58]`. Bulk is
where cost scales, which argues for at least a usage component. → [Q28](#business-model-1)

## 11. Competitive positioning

Not discussed in this recording, beyond the single claim that ROI tracking *"sets this apart
from other tools out there."* `[20:24]` The standing competitive work lives in
[`../../research/pdp-nl-editor-competitive-research.md`](../../research/pdp-nl-editor-competitive-research.md)
and should be reconciled against this summary rather than restated here. → [Q29](#business-model-1)

## 12. Scope calls

**Updated with round-1 rulings.**

| In v1 | Deliberately out (permanent) | v2 / later |
|---|---|---|
| Shopify, WooCommerce, BigCommerce `[01:36]` | **Creating any page on a merchant's site** `[09:21]` | **All A/B** — engine, version marking, and data hand-off alike **[R1]** |
| Style ingestion: URL, upload, platform API `[02:10]` | **Writing outside the designated field(s)** `[10:01]` | Catalog-wide reporting, top-10 lists, the data-science layer `[22:33]` — needs a year of data to say anything true |
| Single-PDP NL editing in a sandbox `[04:45]` | **Modifying theme or CSS assets** — *"just like a front-end employee couldn't"* **[R1]** | Magento / Adobe Commerce, custom sites `[01:36]` (see [ADR 0001](../../decisions/0001-v1-platform-support.md)) |
| Before/after render in the site's CSS `[06:35]` | Being the system of record for revenue data `[23:24]` | |
| Asset upload + placement `[07:40]` | | |
| Preservation judge `[08:43]` | | **Maybe, if cheap:** preview / test-store publishing `[15:03]` — still `[EXPLORING]`, nothing depends on it |
| Field-scoped publish w/ pre+post read, diff, revert `[12:13]` | | |
| Version control `[12:37]` — **works in the free tier too** **[R1]** | | |
| Metrics & ROI, *"in scope from the beginning"* `[20:24]` | | |
| **Bulk actions w/ evidence gate `[16:15]` — in v1** **[R1]** | | |
| **Free read-only tier w/ copy-to-clipboard** **[R1]** | | |
| SEO field generation `[10:44]` | | |

## 13. Open questions & contradictions

Ry asked for exactly this: *"enough of a transcript for Claude to build a big question list for
me."* `[23:49]` Each is answerable in a sentence. **Blocking** questions gate the planning docs;
the rest can be answered as we go.

### Round 1 — 2026-07-13 — what was ruled

| Q | Ruling |
|---|---|
| **Q1, Q2** | **Bulk is in the first shippable version.** The primary/secondary split stands as a dependency order, not a release boundary. A/B goes to v2. |
| **Q6** | The style agent **learns** the site's CSS well enough to render a faithful preview. **pdpd never writes the merchant's CSS** — *"just like a front-end employee couldn't."* A third hard constraint. |
| **Q13, Q28 (part)** | **Two connection tiers.** Forever-free **read-only** with copy-to-clipboard hand-off and working version control; **paid** unlocks post-to-site and bulk, behind a **further, explicit write authorization**. |
| **Q21** | **Deferred to v2** — all A/B, including the version-marking and data hand-off. The "who hosts version B" problem is retired for now, but v1 must not foreclose it. |
| **Q27** | **CCA-F is Anthropic's Claude Certified Architect – Foundations.** It constrains no part of the stack. The cloud-vendor decision is open on its own merits (→ Q30). |
| **Q17** | **Handed back to Claude as research** — *"think like a customer who is afraid of breaking 3rd party code on their PDP."* In flight; lands in [`../../research/`](../../research/). |
| **Q5, Q20** | **Handed back to Claude as a recommendation** — *"Is a repo per store a crazy idea? I don't have the experience to answer this."* Answer coming with a written options comparison, then an ADR. |

### Scope & sequencing

- ~~**Q1.** Does the primary/secondary split hold?~~ **[RESOLVED — R1]** Yes, as a dependency
  order.
- ~~**Q2.** Is bulk in the first shippable version?~~ **[RESOLVED — R1]** **Yes, v1.**
- **Q3.** Who is the design target — a solo founder-operator, a 3-person content team, or an
  agency running several stores? It changes the whole permissions model.
- **Q4.** Is there a "no store connected" mode — pdpd as a pure web tool where a user pastes CSS
  and a URL and never links a platform? You describe one at `[15:03]`. The free read-only tier
  makes this more likely to be real; is it a supported mode, or does free still require a
  read-scope connection?
- **Q5.** Are we editing anything besides the description body — title, bullets, images, SEO
  fields — or is the description field the whole beachhead?

### Site & style ingestion

- ~~**Q6.** Does pdpd write a stylesheet, or just learn the site's CSS?~~ **[RESOLVED — R1]**
  Learn only. **pdpd never edits the merchant's CSS.** Now a hard constraint — see [§4.1](#41-site--style-ingestion--three-paths).
- **Q7.** Shopify's theme assets are gated behind a separate scope and aren't reliably readable on
  every plan; Woo and BigCommerce differ again. If the API path can't get the CSS, is **upload**
  the fallback we design for, or do we crawl the live page? *(Sharpened by Q6's ruling: since we
  never write theme assets, we should never request a theme-**write** scope — but we may still
  need a theme-**read** scope, and a reviewer will ask why.)*
- **Q8.** If we're connected by API, the catalog comes from the API — so what is the **sitemap
  agent** `[03:43]` actually for? Is it only for the no-connection mode, or is there something
  the sitemap tells us the API doesn't?
- **Q9.** One CSS per store, or per template/theme? Merchants routinely run different templates
  across a catalog.

### The editing loop

- **Q10.** When the user iterates, is the default **overwrite the option** or **fork a new one**?
  You said either is possible `[07:13]` — which is the default?
- **Q11.** How many options can live at once, and do abandoned options persist across a session?
- **Q12.** Is the **asset library** account-wide and persistent (implied by *"store it for
  later"* `[07:40]`), or scoped to one PDP's session?

### The free (read-only) tier — new questions from the R1 ruling

- **Q31.** In free mode pdpd can't see whether the user actually pasted the description in. So
  what does version history record — *"exported"*? Does the user confirm *"yes, I pasted it"*?
  Or does pdpd re-read the public page and check? **The last option is the good one** (it's the
  only one that yields truth, it needs no write scope, and it makes the free tier's history
  trustworthy) — but it needs your ruling. **(blocking for the data model)**
- **Q32.** Does the free tier get **metrics**? Reading platform analytics needs a read scope, not
  a write scope — so it's *technically* free-tier-compatible. But ROI reporting may be the single
  most persuasive reason to upgrade, and giving it away weakens the paid case. Free, paid, or
  free-but-limited to the SKUs the user edited?
- **Q33.** Does copy-to-clipboard hand over **HTML** or rendered rich text? Pasting HTML into
  Shopify's rich-text editor vs. its HTML view produces very different results, and a merchant
  pasting into the wrong one gets a mangled page — which looks like *our* bug even though we
  never touched their store.
- **Q34.** Does the free tier still run the **preservation judge**? It should — it's the thing
  that tells a free user *"careful, your review widget is in that description"* before they paste
  over it. It costs us tokens and earns us trust. Confirm?

### Publishing & safety

- ~~**Q13.** Reconcile "read access only" with pushing changes.~~ **[RESOLVED — R1]** Two tiers:
  read-only free, write behind a second explicit authorization. See [§6](#6-data-platforms--integrations).
- **Q14.** For **WooCommerce** and **BigCommerce**, what is the equivalent of Shopify's
  description field / metafield? You flagged not knowing `[10:01]`. Is answering this a research
  task for me, or does it wait for the test-storefront build?
- **Q15.** Who decides which field we write — does the **user point us at it** every time, or do
  we detect a default and let them override?
- **Q16.** If the user's theme renders the description through a **page builder or custom
  block** rather than the raw field, do we refuse to publish, or write anyway and warn?
- **Q17.** What does the **preservation judge** actually protect? ***[ASSIGNED TO CLAUDE — R1]***
  — *"you research this question on your own, and think like a customer who is afraid of breaking
  3rd party code on their PDP."* Research in flight across all three platforms plus the
  engineering technique; the deliverable is a concrete, itemized checklist (with a detection
  method per item) landing in [`../../research/`](../../research/), not an adjective. This is the
  R&D flagged at `[09:06]`.
- **Q18.** What is **revert**, operationally? Re-push the stored prior version to the field — or
  something stronger? And what happens if the merchant edited the page in their platform *after*
  our push, so our stored "before" is stale?

### Version control & A/B

- **Q19.** You lean toward not saving NL iterations `[12:37]`. Storage is cheap and a "how did we
  get here" trail is often the thing that saves an investigation — do you want to revisit?
- **Q20.** Git literally (a repo per account? per store? per PDP?), or *"GitHub-like"* semantics
  on top of a normal database? `[24:30]` ***[ASSIGNED TO CLAUDE — R1]*** — *"Is a repo per store a
  crazy idea? I don't have the experience to answer this."* Options comparison and a
  recommendation coming; then it becomes an ADR, because it is the one call here that is
  genuinely expensive to reverse. **(blocking for the data model)**
- ~~**Q21.** Who hosts version B for an external A/B tool?~~ **[RESOLVED — R1]** Moot for now —
  **all A/B is v2**. v1 must simply not foreclose it: immutable, addressable, dated versions.
- **Q22.** Is version history **per PDP**, or is there a store-wide concept of a release?

### Design & UX

- **Q23.** Side-by-side panels or a carousel `[06:35]` — pick one as the default, or build both?
- **Q24.** Any app whose feel you want (an IDE diff view? a chat-first canvas? Shopify's own
  admin)? There were no visual references in the recording, and design needs a starting point.
- **Q25.** Does the front-line user see the metrics/ROI reporting, or is that a founder/manager
  surface? It changes the information architecture.

### Scale & constraints

- **Q26.** [`CLAUDE.md`](../../../CLAUDE.md) says *"catalogs of up to millions"*; this recording's
  numbers are 100-listing batches and 10,000 SKUs/year. Which is the design target for v1?
- ~~**Q27.** Which certification, and which cloud?~~ **[RESOLVED — R1]** Anthropic's CCA-F. No
  cloud implication. See [§9](#9-scale--non-functional-constraints).

### Tech & stack

- **Q30.** **Which cloud?** Now an open, unconstrained v1 architecture decision (it was never the
  cert's to make). I'll bring a recommendation rather than ask you cold — but tell me if you have
  a preference or an existing account/credit situation that should weigh in.

### Business model

- **Q28.** The paid tier's **shape** — per seat, per store, per edited SKU, per bulk run, or a
  platform-app-store subscription? Not a number; just the shape. R1 settled *where* the paid line
  sits (write access) but not *how it meters*. Bulk is where token cost scales `[19:58]`, which
  argues for at least a usage component. **(blocking for `planning/05-pricing-and-packaging.md`,
  and only that)**
- **Q29.** Should I reconcile this summary against the existing
  [competitive research](../../research/pdp-nl-editor-competitive-research.md) and report where
  the vision and the market map disagree? *(The free-read-only/paid-write split is a positioning
  move as much as a pricing one — it's worth knowing whether any competitor occupies it.)*

## 14. Notable verbatim

> *"The idea is to eliminate the tedious manual work of making excellent descriptions and bring
> more human creativity to the task instead of the tedious data entry involved."* `[01:03]`
> — the product's whole thesis in one line.

> *"I want the text on this page made more conversational. I want anything about the
> specification, I want and part numbers made into an easily readable table at the top of the
> description. And I don't want too much lingo or salesy lingo in it. I want it to be a…
> outdoorsy, mountain-like tone, which goes with my outdoor brand."* `[05:49]`
> — the canonical prompt. Every part of the editing engine should be evaluated against this
> example.

> *"We are never, ever going to create a new page."* `[09:21]`

> *"It's crucial that PDPD not interfere with that code or it is just brutal for the client and
> we will get terrible reviews and we will break sites."* `[11:18]`
> — the sentence the entire safety architecture exists to prevent.

> *"They're just completely in a safe sandbox seeing a before and after."* `[07:13]`

> *"It leverages my knowledge of how to operate an e-commerce company from the P&L all the way
> down to the front line."* `[22:03]`

## 15. Parked ideas

- **The trailing "D" in PDPD.** Deliberately unresolved — *"it will stand for many things and be
  part of the marketing."* `[00:30]` A branding exercise, not a product decision. Parked.
- **The CCAF/cloud-certification alignment.** Explicitly secondary to shipping the app `[00:00]`.
  Relevant only insofar as it biases the cloud vendor (Q27). Parked otherwise.
- **Data-science layer over a year of edit history** — cohort analysis, top-10 movers across a
  full catalog `[22:33]`. Real, valuable, and dependent on a year of data existing. Parked, but
  the **metrics schema should not make it impossible** — which is an argument for getting the
  event model right in v1 even though the reports come later.
- **Running our own A/B engine** `[14:07]`. Ruled out for now, on the reasoning that a cheap
  version would be *"not very good."* Worth revisiting only if the hosting question (Q21) turns
  out to have a clean answer.

## 16. Transcription notes

Speech-recognition errors in the transcript, interpreted here rather than there (transcripts are
immutable):

| Transcript reads | Almost certainly | Where |
|---|---|---|
| *"if I can use **GIMP** to do the version tracking"* | **Git** | `[24:30]` |
| *"any **post-traumatic post** actions"* | "any post actions" | `[09:21]` |
| *"**PEP**"*, *"PDP"*, *"PDPD"* used interchangeably | pdpd (the tool) vs. PDP (the page) — read from context | throughout |
| *"revenue over past **two thirty**"* | "trailing 30" | `[13:19]` |
| *"the connector will read the CSS **of the file**"* | "of the site" | `[03:12]` |
| *"maybe add it to the **column**"* | unclear — possibly "the collection" | `[18:23]` |
| Stray *"Peace."*, *"Bye."*, *"Thank you very"* | recognizer artifacts; no content | `[13:19]` `[14:07]` `[22:03]` |
| *"**CCAF**"* | a cloud certification; exact name unknown → [Q27](#scale--constraints) | `[00:00]` |

## 17. What Ry said comes next

> *"I'm going to sign off with this transcript and do another one, tailored to Claude's questions
> and about the test sites that we'll be using."* `[24:30]`

So: **transcript 02 answers [§13](#13-open-questions--contradictions) and covers the test
storefronts** — which connects to the standing
[`test-sites/`](../../test-sites/00-overview.md) work. He also noted this round carries **no tech
stack decisions**, *"although if what I've mentioned so far requires specific tech, that should be
mentioned in the planning documents."* `[23:49]`
