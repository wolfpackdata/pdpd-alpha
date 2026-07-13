# 01 — Vision & Core Concept

| | |
|---|---|
| **Source transcripts** | [`../transcripts/01-vision-and-core-concept.md`](../transcripts/01-vision-and-core-concept.md) |
| **Recorded** | 2026-07-13 |
| **Summarized** | 2026-07-13 |
| **Status** | **draft** → under review → settled |

> **Not settled.** Nothing in [`planning/`](../../planning/), [`spec/`](../../spec/), or
> [`design/`](../../design/) may be written from this document until its status reads
> `settled`. [§13](#13-open-questions--contradictions) is the agenda for getting it there.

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
| **A. URL** | User enters a site URL; an agent crawls it and *"is taught how to learn a CSS and write a new one."* | The most convenient, the least reliable. **[UNCLEAR]** — see [Q6](#site--style-ingestion). `[02:10]` |
| **B. File upload** | User uploads their own stylesheet from a local path — *"that way you know that PDPD is getting exactly your site."* | The escape hatch, and the fallback when A and C fail. **[DECIDED]** `[02:42]` |
| **C. Platform API** | User signs into Shopify / WooCommerce / BigCommerce from inside pdpd and grants access; the connector reads the styling directly. *"A very easy fail-safe way to get exactly the site's styling."* | Ry's preferred path. **[LEANING]** `[03:12]` |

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
> into primary and secondary because he'll do a better job than me."* `[01:36]` **This section is
> Claude's proposal, not Ry's word — it needs a ruling** ([Q1](#scope--sequencing)).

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

**The one I'd argue about:** S1 (bulk) is the reason a founder buys this, and calling it
"secondary" may read as "later." I'd rather the label mean *"second — as in, next"*. → [Q2](#scope--sequencing)

## 5. User flows

**Flow A — connect.** Sign in → connect Shopify/Woo/BigCommerce (or upload CSS / paste a URL) →
pdpd ingests styling → pdpd reads the sitemap and learns where PDPs live. `[02:10]`–`[04:13]`

**Flow B — edit one PDP (the core loop).** Pick a PDP → prompt in natural language → pdpd
generates option 1 → view before/after side-by-side or in a carousel, rendered in the site's CSS
→ iterate conversationally (overwrite the option, or fork option 2, option 3) → upload assets,
answer *"where should this go?"* → settle on a version → preservation judge compares it to the
original → approve → pdpd reads the live page whole, pushes **only the designated field(s)**,
reads it back, diffs, and files the paper trail → offer SEO content → version saved.
`[04:45]`–`[12:35]`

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
- **Access scope contradiction.** The connector is described as *"read access only"* at connect
  time `[03:12]`, but publishing obviously requires write. The reconciliation is almost certainly
  *read-only to browse, write granted at the publish step under the terms of use* `[11:18]` — but
  it is not stated, and it's the kind of thing that has to be right in an app-store review.
  **[UNCLEAR]** → [Q13](#publishing--safety)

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

**Cloud architecture.** The project is framed as *"a cloud architecture project"* that Ry will
line up with studying for the **"CCAF"** certification — *"but that is a secondary thing, the
primary thing is building the PDPD application."* The cert name is garbled and the intended
cloud vendor was never named; it plausibly biases the stack. **[UNCLEAR]** `[00:00]` → [Q27](#tech--stack)

## 10. Business model

**Nothing was said.** No pricing, no tiers, no packaging, no free trial, no per-seat vs
per-SKU vs per-store. The only economic signals in the recording are indirect: pdpd's own
token cost is a live concern `[19:58]`, and Ry wants internal visibility into *"how much revenue
is going through the pages that we've touched"* — which reads like the seed of a value-based or
usage-based pricing argument, but he did not make that argument. `[21:06]` → [Q28](#business-model-1)

## 11. Competitive positioning

Not discussed in this recording, beyond the single claim that ROI tracking *"sets this apart
from other tools out there."* `[20:24]` The standing competitive work lives in
[`../../research/pdp-nl-editor-competitive-research.md`](../../research/pdp-nl-editor-competitive-research.md)
and should be reconciled against this summary rather than restated here. → [Q29](#business-model-1)

## 12. Scope calls

| In v1 | Deliberately out | Later / maybe |
|---|---|---|
| Shopify, WooCommerce, BigCommerce `[01:36]` | Magento / Adobe Commerce, custom sites `[01:36]` | Preview/test-store publishing `[15:03]` |
| Style ingestion: URL, upload, platform API `[02:10]` | **Creating any page on a merchant's site** — permanent, not v1-scoped `[09:21]` | SEO field generation `[10:44]` |
| Single-PDP NL editing in a sandbox `[04:45]` | Writing to anything but designated fields — also permanent `[10:01]` | A/B *data hand-off* to an external tool `[14:07]` |
| Before/after render in the site's CSS `[06:35]` | **Running the A/B test engine** `[14:07]` | Catalog-wide reporting, top-10 lists `[22:33]` |
| Asset upload + placement `[07:40]` | Being the system of record for revenue data `[23:24]` | Git-based version-control implementation `[24:30]` |
| Preservation judge `[08:43]` | | |
| Field-scoped publish w/ pre+post read, diff, revert `[12:13]` | | |
| Version control of published versions `[12:37]` | | |
| Metrics & ROI, *"in scope from the beginning"* `[20:24]` | | |
| Bulk actions w/ evidence gate `[16:15]` — **placement unruled**, see [Q2](#scope--sequencing) | | |

## 13. Open questions & contradictions

Ry asked for exactly this: *"enough of a transcript for Claude to build a big question list for
me."* `[23:49]` Each is answerable in a sentence. **Blocking** questions gate the planning docs;
the rest can be answered as we go.

### Scope & sequencing

- **Q1.** Does the primary/secondary split in [§4.13](#413-claudes-proposed-primary--secondary-split) hold? **(blocking)**
- **Q2.** Is **bulk** in the first shippable version, or the first thing after it? An alpha
  without bulk is demoable; a v1 without it may not be sellable. **(blocking)**
- **Q3.** Who is the design target — a solo founder-operator, a 3-person content team, or an
  agency running several stores? It changes the whole permissions model.
- **Q4.** Is there a "no store connected" mode — pdpd as a pure web tool where a user pastes CSS
  and a URL and never links a platform? You describe one at `[15:03]`; is it a real supported
  mode or an edge case?
- **Q5.** Are we editing anything besides the description body — title, bullets, images, SEO
  fields — or is the description field the whole beachhead?

### Site & style ingestion

- **Q6.** *"An agent that is taught how to learn a CSS and write a new one"* `[02:10]` — does pdpd
  **write a stylesheet**, or just learn enough of the site's CSS to render a faithful preview?
  Those are very different products. **(blocking)**
- **Q7.** Shopify's theme assets are gated behind a separate scope and aren't reliably readable on
  every plan; Woo and BigCommerce differ again. If the API path can't get the CSS, is **upload**
  the fallback we design for, or do we crawl the live page?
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

### Publishing & safety

- **Q13.** Reconcile *"read access only"* `[03:12]` with pushing changes `[10:01]`. Is the model
  **read-only at connect, write granted at first publish** — and is that one OAuth consent or two?
  **(blocking — it shapes the app-store submission)**
- **Q14.** For **WooCommerce** and **BigCommerce**, what is the equivalent of Shopify's
  description field / metafield? You flagged not knowing `[10:01]`. Is answering this a research
  task for me, or does it wait for the test-storefront build?
- **Q15.** Who decides which field we write — does the **user point us at it** every time, or do
  we detect a default and let them override?
- **Q16.** If the user's theme renders the description through a **page builder or custom
  block** rather than the raw field, do we refuse to publish, or write anyway and warn?
- **Q17.** What does the **preservation judge** actually protect? Concretely: embedded scripts,
  tracking pixels, app shortcodes, structured data / schema.org markup, custom HTML attributes,
  anchor IDs other pages link to? A checklist here is worth more than an adjective. **(blocking —
  it's the R&D you flagged at `[09:06]`)**
- **Q18.** What is **revert**, operationally? Re-push the stored prior version to the field — or
  something stronger? And what happens if the merchant edited the page in their platform *after*
  our push, so our stored "before" is stale?

### Version control & A/B

- **Q19.** You lean toward not saving NL iterations `[12:37]`. Storage is cheap and a "how did we
  get here" trail is often the thing that saves an investigation — do you want to revisit?
- **Q20.** Git literally (a repo per account? per store? per PDP?), or *"GitHub-like"* semantics
  on top of a normal database? `[24:30]` **(blocking for the data model)**
- **Q21.** *"How to host the alternate versions"* `[15:03]` — for an external A/B tool to serve
  version B, **something has to host B**. But pdpd may never create a page. Does the merchant's
  A/B tool host it, do we hand over content via API and never a URL, or is B a metafield the
  theme swaps in? This may be the single hardest unresolved thing in the recording.
  **(blocking, if A/B data hand-off is in v1 at all)**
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
- **Q27.** *"CCAF"* `[00:00]` — which certification, and which cloud? If it's AWS vs GCP vs Azure,
  that quietly pre-decides a lot of the architecture, secondary goal or not.

### Business model

- **Q28.** Any instinct at all on pricing shape — per seat, per store, per edited SKU, or a
  platform-app-store subscription? Not a number; just the shape. Token cost is real `[19:58]`, so
  the pricing model and the cost model have to be designed together.
- **Q29.** Should I reconcile this summary against the existing
  [competitive research](../../research/pdp-nl-editor-competitive-research.md) and report where
  the vision and the market map disagree?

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
