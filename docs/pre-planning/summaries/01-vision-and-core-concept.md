# 01 — Vision & Core Concept

| | |
|---|---|
| **Source transcripts** | [`../transcripts/01-vision-and-core-concept.md`](../transcripts/01-vision-and-core-concept.md) |
| **Recorded** | 2026-07-13 |
| **Summarized** | 2026-07-13 |
| **Status** | draft → under review → **settled** (2026-07-16) |
| **Editing rounds** | **Round 1 — 2026-07-13** (7 rulings) · **Round 2 — 2026-07-13** (the business model, end to end) · **Round 3 — 2026-07-13** (media safety, draft versions, store-email auth, spend controls) · **Round 4 — 2026-07-14** (the ICP, the editable field list, scale, volume rebates, the judge's economics) · **Round 5 — 2026-07-14** (page-builder detection, the ROI case, spot-check honesty, credits never expire) · **Round 6 — 2026-07-14** (the burst vs. the annuity, natural-break rollout; see [§13](#13-open-questions--contradictions)) |

> ✅ **Settled (2026-07-16).** Every [§13](#13-open-questions--contradictions) question is ruled
> or explicitly deferred (rounds 1–8), and Ry ruled the flip on the
> [Build1 imminent questions before spec docs](https://app.notion.com/p/3a0c70e5c7b4817799cae9badb5ac12e)
> Notion task (A1, 2026-07-16). [`planning/`](../../planning/), [`spec/`](../../spec/), and
> [`design/`](../../design/) **may now be written from this document.** Re-open by adding a dated
> round below if new transcript material lands.
>
> **Round 1 rulings are folded in below** and marked **[RULED — R1]**. Six of the seven
> blocking questions were answered; the seventh (Q17, the preservation judge) was handed back
> to Claude as a research task, and Q5/Q20 (version-control storage) as a recommendation to
> bring back.
>
> **Round 2 rulings** are marked **[RULED — R2]** and close the business model: the tier
> structure and its meter, the free tier's exact boundaries, and — the one with real
> architectural teeth — **a verified store connection is now mandatory on every tier**, which
> overrides the transcript at `[15:03]`.
>
> **Round 3 rulings** are marked **[RULED — R3]** and add the **fourth hard constraint —
> pdpd may add media but may never remove or displace media it did not add** ([§4.4a](#44a-media-safety--the-fourth-hard-constraint)) —
> plus **draft versions** ([§4.7](#47-version-control)), **store-email authentication**
> ([§4.1](#41-site--style-ingestion--three-paths)), and **user-set spend caps with a usage
> dashboard** ([§10.7](#107-spend-controls--usage-visibility)) whose breaches are **forecast before
> a bulk run, not hit during one** — backed by **auto-saved, draftable bulk setups**
> ([§4.10](#410-bulk-actions--gated-on-published-evidence)). R3 also **kills the re-offerable
> trial**: the 30-day tier-3 trial is once per account, forever.
>
> **Round 4 rulings** are marked **[RULED — R4]** and answer the five questions that were
> blocking the planning documents. The **ICP is defined by tech-stack autonomy, not company
> size** ([§3](#3-users--personas)). The **v1 editable field list is fixed** — description,
> bullets, images, SEO, tags — and **the product title is deliberately excluded**
> ([§4.6](#46-publishing--the-hard-constraints)). **Both scale targets are supported**, with
> volume credit bundles and **usage rebates** carrying the large-catalog case
> ([§10.3](#103-paid--three-tiers-month-to-month)). **Page-builder-rendered descriptions are
> refused, not warned about** ([§4.6](#46-publishing--the-hard-constraints)).
> And the judge's skipped-page cost **stays absorbed** — answered with **engineering, not a
> fee**: a **heuristics-first judge that spends no tokens until cheap deterministic checks say
> it must** ([§10.4](#104-the-meter--one-pdp-successfully-published)).
>
> **Round 5 rulings** are marked **[RULED — R5]** and close R4's own consequences. Page-builder
> detection resolves into **one cheap, builder-agnostic test** — *does the description field's text
> actually appear on the rendered page?* — which is the **same mechanism** already ruled for
> free-tier verification ([§4.6](#46-publishing--the-hard-constraints)). **Per-store pricing
> survives the 20-store merchant**, and the arithmetic that proves it becomes a **customer-facing
> ROI calculator** — a sales asset, and the sharpest statement of pdpd's value the project has yet
> produced ([§10.9](#109-the-roi-case--the-arithmetic-that-sells)). The **bulk spot-check is
> demoted from a QA gate to a confidence sample**, and redesigned to be worth a human's attention
> ([§4.10](#410-bulk-actions--gated-on-published-evidence)). And **rebate credits never expire**
> ([§10.3](#103-paid--three-tiers-month-to-month)).
>
> **Round 6 rulings** are marked **[RULED — R6]** and contain the most consequential thing said about
> the business model since the meter itself: **a big catalog pays in a burst, not an annuity**
> ([§10.10](#1010-the-burst-and-the-annuity--how-a-big-catalog-actually-pays)). A million-SKU merchant
> spends **$8,000 once** to make their whole catalog correct — *"it's not like they'll need to spend
> that again month after month"* — after which metered revenue falls ~98% and **the subscription is
> the entire relationship.** The sales consequence is enormous (the alternative to pdpd isn't a
> cheaper vendor, it's *the work never happening*); the modeling consequence is that **flat recurring
> bulk usage is a blended average** — but **the simulator deliberately does not model the burst**, and
> a cohort model is out of scope for a directional tool. R6 also rules that the **staged rollout
> follows the catalog's own natural breaks** — tags, collections, URLs, metafields, template — **not
> arbitrary percentages**, and that **pdpd defines the buckets while the user only orders them**
> ([§4.10](#410-bulk-actions--gated-on-published-evidence)). Everything still tagged `[UNCLEAR]` or
> `[EXPLORING]` remains open.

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

> **[RULED — R4] The ICP is defined by tech-stack autonomy, not by company size.** `[Q3 — resolved]`
>
> **In:** any e-commerce team whose stack is **bespoke and built as-needed** — assembled from
> whatever tools the job required, with no central authority deciding what an employee may
> install. These teams still edit PDPs by hand, *"and definitely without AI."*
>
> **Out:** enterprises with **bureaucratic restrictions on tools outside a prescribed corporate
> stack**, and anyone already on **Salesforce or a comparable suite with heavy AI built in**.
> Not because they're too big — because they cannot say yes.
>
> **The size intuition is explicitly wrong, and this is the load-bearing part of the ruling:**
> *"there are $4B/year e-comm companies running 20 different stores and still doing PDP updates
> manually."* A $4B merchant with an ad-hoc stack is a **better** fit than a $20M one that
> standardized on Salesforce. So **nothing in this product may be sized, priced, or positioned by
> company revenue, headcount, or catalog size** — the qualifying question is *"can this person
> connect a new tool to their store without asking a committee?"*
>
> **The consequences worth naming now:**
>
> - **The buyer and the user can be the same person, and often are.** The stack is bespoke because
>   someone on the team keeps choosing tools. That person is who we sell to and who logs in.
> - **The purchase is bottom-up.** It survives a credit card, not a procurement review. This is why
>   the free tier, the no-card trial, and the *"save the bulk run as a draft while I go get
>   approval for the spend"* door ([§10.7](#107-spend-controls--usage-visibility)) all exist —
>   they are the ICP's buying process, expressed as product.
> - **The 20-store, $4B merchant is in scope**, which means **multi-store is an ICP case, not an
>   agency edge case.** Per-store pricing needs to survive twenty stores under one roof. → still
>   the open half of [§10.8](#108-still-open).
> - **Rejecting the enterprise segment is a real revenue choice**, and it should show up in the
>   go-to-market doc as one: we are not building SSO, SOC 2, procurement paperwork, or a security
>   questionnaire response for v1, and that is deliberate.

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

> **[RULED — R3] Authentication is by an email attached to the official store.** The connection
> in path **C** is not merely "an OAuth handshake happened" — the user must authenticate with an
> **email associated with the official store account**, which is what actually proves they have
> permission to read from (and, on a paid tier, write to) that store. A store connection made
> from an unaffiliated email is not a store connection; it is a stranger holding a token.
>
> This is the mechanism behind the mandatory-connection ruling in [§6](#6-data-platforms--integrations)
> — the plagiarism gate is only as strong as the identity behind it. All three platforms hand
> back the authenticating account's identity on OAuth, so this is a check pdpd can actually make
> rather than a promise it merely states. **The same identity gates both scopes:** the read
> connection proves *you may look at this store*, and the second, explicit write authorization
> proves *you may change it* — and both must come from the store's own account.

> **[RULED — R7] CSS is always obtainable, and exactly one CSS is *loaded* per editing session.**
> Because the connection is authenticated *as* the store (path **C**), pdpd can always read the
> theme CSS; **direct upload (path B) is the fallback**, and no crawl of the live site is needed
> for styling. For a single PDP session, **one CSS is loaded**. The complication is bulk: a catalog
> routinely runs **multiple CSS templates**, so pdpd must **detect the template variants across the
> catalog**, know **which CSS elements are relevant to the PDP**, and on a bulk action **verify each
> target's CSS is consistent with the loaded CSS — bucketing the mismatches** rather than applying
> one template's styling to a page built on another. `[Q7, Q9 — resolved R7]`
> → [§4.10](#410-bulk-actions--gated-on-published-evidence)

### 4.2 Site-map / catalog learning

A second agent (*"another agent. Or skill set"*) reads the site's **sitemap** to learn how to
navigate it — chiefly to learn *"where PDP files live in what subfolder of the domain. Because
that's where the work is going to occur."* **[EXPLORING]** — the intent is clear, the mechanism
is not (a platform-API connection already knows where products are; see
[Q8](#site--style-ingestion)). `[03:43]`

> **[RULED — R7] The sitemap agent is retired; a *catalog-dimensions agent* takes its place.** The
> plan evolved: with a platform-API connection, pdpd already knows where products live, so the
> sitemap agent has no job. What the catalog actually needs read is its **dimensions**, and the
> catalog-dimensions agent enumerates: the **template / CSS variants** (Q9); the **taxonomy** —
> **tags, collections, product types**, and **brand / vendor**; and then, **while it learns the
> user's store, it *guesses possible bulk-action buckets*** based on **URL, tags, and brand.**
> `[Q8 — resolved R7]` So it is not just a reader — it is the agent that **proposes the buckets a
> bulk run offers**, which the user then only **orders** (the user picks the run order, never the
> bucket definitions — [§4.10](#410-bulk-actions--gated-on-published-evidence), R6). Its output is
> the raw material for both CSS-consistency bucketing (Q9) and the staged-rollout tranches.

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

> **[RULED — R7] Iterating *overwrites*; forking is a deliberate "save as draft"; the before/after
> defaults to a carousel.** Each NL turn **overwrites the current option, with an easy undo** — the
> default is not a proliferation of options. To keep a promising direction, the user **explicitly
> saves it as a draft**, which forks it. `[Q10 — resolved R7]` The before/after view **defaults to a
> carousel, with side-by-side as an option.** `[Q23 — resolved R7]`
>
> **Draft economics.** A user may hold **up to 10 option drafts**; asking for an 11th prompts them to
> **discard one — the oldest is the one-click default** — and a discarded draft is not recoverable
> except (maybe) through undo. **A saved draft lives 30 days; an abandoned (unsaved) option lives 3
> days.** `[Q11 — resolved R7]` These lifetimes also govern how long the draft's media is kept
> ([§4.4](#44-asset-upload--placement)).

### 4.4 Asset upload & placement

*"Anything at all can be uploaded"* — another product view, a close-up, an infographic. Assets
land in the sandbox first, never the live site. On upload, pdpd **prompts back**: *"asset
saved, where would you like to put this on the PDP you're working on, or would you just like to
store it for later?"* The user answers in natural language — *"put it in the main image carousel,"*
*"put it in the description body where you think is necessary,"* or somewhere theme-specific.
**[DECIDED]** `[07:40]`

Note the implication: there is a **persistent asset library** per account, not just per edit.
**[LEANING]** — implied by *"store it for later,"* never stated outright. → [Q12](#the-editing-loop)

> **[RULED — R7] The asset library is store-specific and split by provenance; no video uploads.**
> `[Q12 — resolved R7]`
> - **Draft media** — assets used to build option drafts — is **kept as long as the draft is** (the
>   Q11 lifetimes: 30 days saved, 3 days abandoned). Media from an abandoned session is **dropped.**
> - **Published media** — anything pdpd actually put on the store — lives in a **"Published Assets
>   Library" that is store-specific, not account-wide, and contains *only* pdpd-published assets.**
>   (It never includes the merchant's own pre-existing media, per the additive-only rule in §4.4a.)
> - **Media type:** pdpd **does not accept video-file uploads**, but **does accept YouTube links** —
>   usable in the image carousel and/or the description body — and **YouTube video is encouraged**,
>   since it lifts conversion (this is part of the retention story, [§10.10](#1010-the-burst-and-the-annuity--how-a-big-catalog-actually-pays)).

### 4.4a Media safety — the fourth hard constraint

**[RULED — R3]** pdpd's power over media is **additive only**. This sits beside the other three
hard constraints (never create a page, never write outside the designated field, never modify
theme or CSS assets) and is not negotiable:

- **pdpd may ADD media to a page. pdpd may never remove media it did not add.** Any image, video,
  or other media present at the **baseline read** is beyond pdpd's reach — it cannot be deleted,
  and it cannot be replaced.
- **Media pdpd added is media pdpd may remove.** If a user placed additional media on a page
  *through the pdpd interface*, that specific media can be removed later if they want it gone.
  Provenance is what confers the right to delete, so **every media item must carry an
  added-by-pdpd flag** in the data model from day one.
- **The primary image is untouchable and unsortable.** The image that was primary at the moment of
  the baseline read stays primary and stays in position, permanently. pdpd may **re-order the rest
  of the carousel**, but the primary slot is frozen.
- **Anything pdpd adds is appended after all existing media.** New media never interleaves with
  the merchant's own and never lands ahead of it.

> **Why this is a hard constraint and not a setting:** the primary product image is the single
> highest-stakes asset on a PDP — it is what shows in search results, in collection grids, in ad
> units, and in every marketplace feed the merchant syndicates to. A tool that could silently
> swap it is a tool that can destroy a merchant's advertising overnight, and that is *"just brutal
> for the client"* `[11:18]` in exactly the way the whole safety architecture exists to prevent.
> The additive-only rule means the worst thing a bad pdpd run can do to a merchant's media is
> **add something they have to delete** — never take something away they cannot get back.
>
> It also means media deletion is a **capability pdpd simply does not have**, not a permission it
> withholds. Removing the ability from the code is stronger than gating it, and it is the cheapest
> possible answer to an app-store reviewer asking what this app can do to a store's images.

> **[RULED — R3] Media only ever leaves a page because the user asked it to.** Ry, closing Q39:
> *"we're not going to remove media from the user's site unless they prompt us to, that would be
> rude!"* So the removal right pdpd holds over its own media is **exercised on request, never
> automatically** — and in particular, **a revert does not strip media pdpd added.** Reverting the
> description text reverts the description text; the images stay until someone says otherwise.
>
> The general rule this is an instance of, and which should be applied wherever it fits: **pdpd
> never takes something off a merchant's store as a side effect of doing something else.** Removal
> is always its own act, always asked for. `[Q39 — resolved]`

> **[RULED — R3] When the merchant deletes pdpd's media by hand, pdpd reconciles on the next read
> — and doing nothing is always safe.** `[Q40 — resolved]`
>
> pdpd **detects on the next read** that media it added is no longer on the page. It does not act on
> that, argue with it, or re-add it. It simply **surfaces it the next time that page is opened in
> pdpd**: the removed media appears **greyed out**, in place, carrying two buttons —
>
> | | |
> |---|---|
> | **↩ green — "restore to page"** | Put it back. pdpd added it, so pdpd may re-add it. |
> | **✕ red — "confirm removed"** | Accept the merchant's deletion. The item leaves our record of the page. |
>
> **Doing nothing is a complete and safe answer.** Greyed-out media is treated by every downstream
> mechanism as **invisible** — it is not in the page, not in the render, not in the diff, not in what
> the preservation judge is protecting. The user is never blocked, never nagged, and never has to
> resolve it to keep working.
>
> **And posting is what settles it.** If the user publishes changes to that page without pressing
> either button, **the post confirms the removal** for that page, and the version committed to
> history on-post records the media as gone. The rule in a sentence: **the version we commit is the
> page as it actually is** — and a user who publishes a page while its greyed-out media sits there
> untouched has, by publishing, told us that page no longer has it.
>
> **Why this shape is right.** The state pdpd is in here is *"my record disagrees with reality"* —
> and the only honest thing to do with that is show the user both and let reality win by default.
> The greyed-out item is not an error to be cleared; it is **information offered once**, at the
> moment it is relevant, with the undo still available. Note which button is the *destructive* one:
> **"confirm removed" is the one that throws away our ability to restore**, and it is also the one
> the user gets for free by just carrying on — which is correct, because it is the one that agrees
> with what they already did on their own store. **We never resurrect something the merchant deleted
> just because we happen to remember it.**

### 4.5 The preservation judge (pre-publish integrity check)

When the user settles on a layout, **a separate agent judges the final version against the
original input** and *"makes sure that it contains everything that the input had as far as
technical backend that wouldn't be lost on the update."* Ry flags this as the piece that
*"still requires R&D and a lot of testing"* before a push can be called safe. **[DECIDED] that
it exists; [EXPLORING] how.** `[08:43]`

This is the technical crux of the product. Everything about pdpd being trustworthy runs through
this agent. → [Q17](#publishing--safety)

> **[RULED — R2] The judge runs on every tier, including free.** It costs tokens on users who
> may never pay, and it runs anyway. The reasoning is the same sentence the whole safety
> architecture exists to prevent: a free user pasting over their own review widget, app block,
> or affiliate pixel breaks their store just as thoroughly as a paid one, and blames pdpd just
> as publicly. Handing someone the loaded gun and withholding the safety is not a pricing
> strategy. `[Q34 — resolved]`
>
> In free mode the judge's output is a **warning, not a gate** — pdpd cannot refuse a publish it
> isn't performing. It tells the user what their current description carries that the new one
> would drop, *before* they copy. That warning is also the best free-tier advertisement pdpd has:
> it demonstrates the thing merchants are actually afraid of, on their own store, for nothing.

> **[RULED — R4] The judge is a cheap comparison, not a smart QA agent — and it spends no tokens
> until it has to.** `[Q37 — resolved, in part]`
>
> Ry: *"the pre-flight judge is not a super-smart QA agent, they are a very basic comparison judge
> that doesn't analyze content."* It is taught **major, obvious failures**, and it finds them with
> **deterministic checks before any model call**:
>
> | Heuristic | The failure it catches | Model call? |
> |---|---|---|
> | Count `<table>` in the baseline vs. the proposal; a large drop fails | A spec table silently deleted. *"It's a rare action to remove a table completely versus add to or format a table."* | **No** |
> | Destination description is **blank** | We are about to publish over nothing, or read nothing | **No** |
> | Destination is **2× longer** than the proposal | The live page has content the user never saw — likely edited by hand since our read | **No** |
> | **More hyperlinks** in the destination than the proposal | Affiliate, cross-sell, or manual links about to be dropped | **No** |
>
> Ry, correctly hedged: *"I don't think any of these examples would require a model call, but I
> could be wrong."* **He's right, and it generalizes into an architecture:**
>
> **The judge is an escalation ladder, not an agent.** Tier 1 is deterministic — counts, presence,
> ratios, and structural diffing of the things a PDP can lose (script tags, app blocks, liquid,
> shortcodes, iframes, `data-` hooks, links, tables, media). It is nearly free, it runs on every
> page of every batch, and **it can fail a page outright without ever calling a model.** Tier 2 —
> a model call — is reached **only** when tier 1 finds something it cannot classify. Most pages in
> a bulk run should never reach tier 2.
>
> This is why [§10.4](#104-the-meter--one-pdp-successfully-published)'s skipped-page exposure is
> tolerable: **the cost of a page we refuse is dominated by the cost of deciding to refuse it**, and
> that decision is now mostly free. The exposure gets engineered down, not priced in.
>
> **What tier 1 cannot do, and must not pretend to:** judge whether the new copy is *good*, or
> whether a change in meaning matters. It only answers *"is the destination page carrying something
> the proposal would destroy?"* That is a **preservation** question, not a quality one — which is
> exactly the judge's name, and exactly its remit. The itemized checklist of what "something"
> means, per platform, is the standing research task
> ([Q17](#publishing--safety) → [`research/`](../../research/)); **R4 fixes the judge's *economics
> and shape*, not its contents.**

> **[RULED — R7] The judge compares text, hyperlinks, and media links — not rendered pixels — so it
> needs no canary, and pdpd creates no page to run it.** `[Q17, Canary — resolved R7]` The
> [preservation-judge technique research](../../research/preservation-judge-technique.md) raised
> whether a **hidden "canary" product** was needed to render a candidate before publishing. Ry ruled
> it out: the judge's remit is **inconsistency in text, hyperlinks, and media links, not a
> pixel-perfect rendered comparison**, so no rendered canary is required — and the **never-create-a-page
> constraint holds absolutely.** Instead, **onboarding *recommends*** (through a per-platform help
> doc) that a merchant whose PDP carries **invisible custom code — pixels, trackers, app blocks —
> manually duplicate that product as a hidden test page** and try pdpd on it first, while assuring
> them pdpd's **layered AI checks are built not to break those invisible things.** The duplication is
> the *merchant's* optional-but-recommended act; pdpd never performs it. **The judge runs on the free
> tier** (already ruled in R2, above).

### 4.6 Publishing — the hard constraints

Stated with more force than anything else in the recording. **[DECIDED]**, all of it.

- **Never create a new page. Ever. On any platform.** *"That is a hard constraint… We are never,
  ever going to create a new page."* Rationale: loose, unlinked pages are *"bad for SEO and bad
  for their advertising connections"* — page creation stays entirely in the merchant's hands.
  `[09:21]`
- **Write to individual fields only.** The push is *"API calls to individual properties or
  variables on the platform"* — in Shopify, the description field or a **metafield the user
  points us at** — *"and not touch anything else."* `[10:01]`

  > **[RULED — R7] The user maps every write target explicitly; pdpd never assumes a default field.**
  > `[Q15 — resolved R7; Q14 — research now]` There is a **field-mapping interface** where the user
  > binds each pdpd field to a store field — e.g. pdpd `description` → Shopify
  > `metafield product:pdp_description`, pdpd `SEO description` → Shopify `seo_description`. **pdpd
  > detects and offers the store's fields, but reads/writes only the ones the user designates, and
  > never guesses a default.** This is the same no-defaults principle that governs metafield *reading*
  > (summary 02, R7 refinement) and it makes [Q14](#publishing--safety) — "what is Woo/BigCommerce's
  > equivalent of the Shopify description field?" — mostly moot: the user points at the field, and the
  > platform-capability detail is in the [field-access research](../../research/external-source-group-rules-and-field-access.md).
  > The write-target capability research is to be done **now** (Ry), not deferred to the storefront build.
- **Read the whole page before and after the push.** The merchant grants this in the terms of
  use at the moment they ask to publish. Purpose: hold a **source of truth** before any change,
  because the PDP may carry custom code wired into third-party apps and advertising, and
  *"it's crucial that PDPD not interfere with that code."* `[11:18]`
- **Diff and paper trail.** Compare before/after against what the user provided, keep the trail,
  *"so we can always revert."* `[12:13]`
- **Media is additive only.** **[RULED — R3]** No media present at the baseline read is ever
  removed, replaced, or displaced from the primary slot — see
  [§4.4a](#44a-media-safety--the-fourth-hard-constraint).

**[UNCLEAR]** BigCommerce and WooCommerce field mechanics — *"I don't know how BigCommerce and
WooCommerce would be different, but it's probably very similar."* `[10:01]` → [Q14](#publishing--safety)

> **[RULED — R4] The fields pdpd may write in v1 — the second hard constraint, made concrete.**
> `[Q5 — resolved]`
>
> The constraint *"never write outside the designated field(s)"* has been load-bearing since R1
> while nobody had ever said what the designated fields **are**. They are:
>
> | ✅ **v1 — pdpd may write** | ❌ **v1 — pdpd may not** |
> |---|---|
> | **Description** (the beachhead) | **Product title** — see below |
> | **Bullets** / feature lists | Price, SKU, inventory, variants |
> | **Images / media** — additive only, per [§4.4a](#44a-media-safety--the-fourth-hard-constraint) | Anything not on the left |
> | **SEO fields** — its own field, per [§4.12](#412-seo-description-generation) | |
> | **Tags** | |
>
> **The title is excluded on purpose, and the reason is the same fear the whole product is built
> around.** Ry: *"too risky, it can break advertising and other site elements that point to
> product title."* A title is not a content field — it is a **join key**. Product feeds, Google
> Shopping and Meta catalogs, review widgets, recommendation engines, analytics reports, and the
> merchant's own spreadsheets all match on it, and many of them match on the *string*, not the
> ID. Rewriting a title is a one-line edit that can silently detach a product from its ad spend.
> **We do not do it in v1.**
>
> **→ v2: the "Title Optimizer."** It is a real feature and a valuable one — it just needs its own
> safety story (what points at this title, and what breaks if it changes?) before it can exist.
> Filed in [§12](#12-scope-calls) as v2, not as a permanent exclusion.
>
> **Note this ruling has already been half-made elsewhere:** SEO generation is v1 (S2), and R3 put
> media in scope. R4 is the first time the *whole list* is stated in one place — and it is the
> list the spec must enforce, per platform, as the concrete meaning of hard constraint #2.

> **[RULED — R4] If the theme renders the description through a page builder, pdpd refuses to
> publish.** `[Q16 — resolved]`
>
> Not "write anyway and warn." **Refuse.** Ry: *"if a client is using those page builders they
> probably don't need pdpd's full functionality. They can copy-to-clipboard and prompt their own
> AI to use it. If a client uses a page builder but still needs pdpd, the page builder sucks."*
>
> **Why refusing is the only coherent answer:** when PageFly, Shogun, GemPages, Elementor, or Divi
> owns the rendering, the raw description field **is not what the shopper sees**. Writing to it
> would *succeed* — the API returns 200, the diff is clean, the paper trail is perfect — and the
> live page would not change. That is the worst possible failure this product can have: a publish
> that reports success and does nothing, on a tool whose entire promise is *"we will not break your
> page, and you can always see what we did."* A warning doesn't fix it; it just makes the user
> responsible for a distinction they don't have the information to make.
>
> **They are not turned away, they are handed the free tier.** The copy-to-clipboard path works
> perfectly for them — the builder is where they paste. So detection routes them to the free flow
> rather than to an error, and pdpd says what it found and why it won't push.
>
> **This is a market-size decision and belongs in the planning docs as one.** Page builders are
> common on Shopify and Woo, and refusing them removes a real slice of the addressable market from
> the paid tiers. That's a scope fact, a go-to-market fact, and a named risk — not a detail.
> **[RULED — R5] How we detect it — the containment check, plus a signature list for good manners.**
> `[Q41 — resolved]` Ry: *"read the site header, I bet it's there."* He's right that it usually is —
> and the more important answer is that **we don't have to know which builder it is to know a builder
> is there.** No screenshots, no vision model, no model call at all.
>
> **The decisive test — containment.** We already read the description field via the API, and we
> already fetch the rendered public product page. So:
>
> ```
> normalize(description_field)  ⊄  normalize(rendered_page_html)   →  something else is rendering it
> ```
>
> Strip tags, decode entities, collapse whitespace, and ask whether the field's text actually
> **appears on the page a shopper sees**. If the field's content isn't there — or the page carries a
> large body of product copy that isn't in the field — then the field is **not what renders**, and
> publishing to it would be a no-op that reports success. **That is the exact failure Q16 refuses**,
> caught directly, at the source, in one string comparison.
>
> **Why this is the right test and a signature list is not:** signatures catch the builders we
> thought of. Containment catches **PageFly, Shogun, GemPages, Elementor, Divi, WPBakery, a bespoke
> theme section, a metafield-driven template, and the builder that ships next year** — because it
> tests the *property we actually care about* rather than a proxy for it. It cannot be out-of-date.
>
> **The signature list is still worth building — as a *fast path and a better error message*, not as
> the gate:**
>
> | Signal | Where | Cost |
> |---|---|---|
> | `<meta name="generator" content="Elementor …">`; WordPress/Divi generator tags | Page head — *Ry's instinct, and it is often there* | free |
> | Asset URLs: `/apps/pagefly/`, `pagefly.js`, `gempages`, `shogun`, `elementor/assets/`, `et-core` | `<script>` / `<link>` tags | free (regex) |
> | Class prefixes: `elementor-`, `et_pb_` (Divi), `pf-` (PageFly), `shg-` (Shogun), `gem-` (GemPages), `wpb_` (WPBakery) | Rendered DOM | free (regex) |
> | **Shopify:** builder apps write to their own **metafield namespaces** and set `template_suffix` (e.g. `"pagefly"`) | **Platform API — no crawl needed** | free, and the **strongest** signal |
> | **WooCommerce:** `_elementor_edit_mode` / `_elementor_data`, `_et_pb_use_builder` post meta | WP REST / post meta | free |
>
> Named builder → *"Your descriptions are rendered by PageFly. pdpd won't publish to a page it
> can't be sure it's changing — here's the clipboard path instead."* Unnamed but containment fails →
> the same refusal, worded honestly: *"something other than the description field is rendering this
> page."* **Detection never blocks on naming the builder.**
>
> **The unification worth noticing:** this is the *same* check as [Q31](#the-free-read-only-tier--closed-in-r2)'s
> free-tier verification (*re-read the public page and confirm our text landed*) and the same shape
> as the tier-1 judge's heuristics ([§4.5](#45-the-preservation-judge-pre-publish-integrity-check)).
> **One mechanism — "does the field's content match what the page renders?" — does three jobs:**
> detects page builders, verifies a free-tier paste, and catches a publish that silently didn't take.
> It should be built once, as a first-class primitive, and named.
>
> **Two honest limits, for the spec:**
>
> - **JS-rendered storefronts.** A plain `GET` sees the server-rendered HTML. Shopify's Liquid and
>   Woo's PHP both render the description server-side, and so do most builders — but a **headless
>   storefront (Hydrogen, a custom React front end) would inject it client-side and fail containment
>   for the wrong reason.** Headless is arguably outside the ICP, but the failure must be *"we can't
>   verify this page"*, not *"you have a page builder."* **They are different refusals and must say
>   different things.**
> - **Thresholds, not equality.** Themes wrap, truncate, and re-encode. The comparison is normalized
>   and fuzzy, and the threshold needs tuning against real stores → a first-class job for the
>   [test storefronts](../../test-sites/00-overview.md).

> **[RULED — R7] In the free tier this verification is *user-triggered*, not a background poll.**
> `[Q31 refined; Q35, Q36 — resolved R7]` The earlier plan had pdpd **poll the public page** after a
> free user copied, watching for the paste to land ([Q36](#the-free-read-only-tier--closed-in-r2)).
> That is dropped. Instead, on copy pdpd **greys out the copied option's preview pane** with the
> message *"Description copied to clipboard, ready to paste into your admin. Upgrade to a paid
> subscription to enable publishing from pdpd,"* and two buttons:
>
> | Button | What it does |
> |---|---|
> | **"Keep working on this option"** | Un-greys and returns to the editing loop. |
> | **"I pasted and launched, now check"** | Runs the containment check against the public page — the *only* way a free user's version reaches version history and ROI metrics. |
>
> A free user is told **why** to run the check (it's what loads their history and metrics), and an
> option that is **never checked, or whose check fails** ([Q35](#the-free-read-only-tier--closed-in-r2)'s
> mismatch case), **simply stays a draft** under the Q11 draft rules — **no tracking, no ROI, no
> guessing.** The mismatch behavior beyond that is **deferred to testing** — *"impossible to guess"*
> up front. This removes an unbounded background-polling cost and puts the confirmation where the
> value is: the user who wants their metrics is the user who clicks the button.

### 4.7 Version control

*"GitHub-like version control on every piece of PDP that the customer uses the tool to edit."*
**[DECIDED]** `[12:37]`

- Keep the **pristine original** — *"the version that they sent us that has never been touched
  by PDP"* — forever.
- Keep **every version they publish**.
- **The user can save an iteration as a *draft* — into version history, without publishing it.**
  **[RULED — R3]** This is an explicit, deliberate act ("keep this one"), not an autosave, and it
  is what lets a user return to a promising iteration they never put on their site.
- **Drafts are deletable; published versions are not.** **[RULED — R3]** A user may prune any
  unpublished draft out of their version history at will. **Anything that was published is
  permanent** — it is the paper trail that revert, the diff, and every metrics baseline hang on,
  and a user who could delete it could delete the evidence of what pdpd did to their store.
- **Do not** keep every conversational iteration *automatically*: *"We don't necessarily need to
  save every iteration that they do interfacing with the natural language. But I do want to save
  any version that they post to their site."* **[LEANING]** — the draft ruling above is the
  middle path (the user picks what's worth keeping), but the question of whether we should *also*
  retain the full trail is still live → [Q19](#version-control--ab).
- Implementation preference: **actual Git**, if it fits — *"if I can use [Git] to do the version
  tracking per account… that would be great because I know GitHub and love it. Uhm, but if
  there's some other version control front end that's better, I will adopt that instead."*
  **[LEANING]** `[24:30]` (transcript reads "GIMP" — see [§16](#16-transcription-notes))

> **[RULED — R7] GitHub-like semantics over Postgres — not a literal repo per store; per-PDP
> history; NL iterations discarded; bulk fully revertable for free.** `[Q19, Q20, Q22 — resolved R7]`
> - **Storage (Q20):** the *"other version control front end that's better"* is the one the
>   [options doc](../../research/version-control-architecture-options.md) recommends — **GitHub-like
>   semantics (history, diff, revert, tag) implemented on Postgres**, **not** a Git repo per store.
>   This is the one call here expensive to reverse, so it **graduates to an ADR.**
> - **Granularity (Q22):** history is **per-PDP.** A **bulk run must be revertable in full**, and a
>   **revert costs no credits** — reverting is a safety act, never a billable one.
> - **What's kept (Q19):** **only the pristine original PDP and the published changes.** NL
>   iterations are **discarded** — the draft mechanism ([§4.3](#43-single-pdp-editing-in-the-sandbox--the-core-loop))
>   is how a user deliberately keeps an unpublished direction; everything else is ephemeral.
> - **Revert mechanics (Q18):** a revert **re-pushes the chosen stored prior version**; pdpd
>   **reads the public page first to capture the diff**, but does **not** need to analyze that diff
>   before the user re-pushes.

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

> **[RULED — R2] The "no store connection" half of this is superseded.** The transcript's
> *"users running pdpd with no store connection… can paste a test-site URL instead"* no longer
> holds: **a verified store connection is mandatory on every tier** (see [§6](#6-data-platforms--integrations)).
> The reason is one Ry named and no one had raised — **plagiarism**. With no ownership check, a
> user pastes a *competitor's* PDP URL and pdpd rewrites it for them. There is no low-friction
> way to prevent that except requiring a login to the store being read.
>
> The rest of §4.9 stands: publishing to a **preview/test store you are connected to** remains
> `[EXPLORING]`, still "maybe, if it's cheap." What died is the anonymous, paste-any-URL entry
> path — a store connection is the front door, not a convenience. `[Q4 — resolved]`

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

> **[RULED — R5] The spot-check is a confidence sample, not a QA gate — and it should stop
> pretending otherwise.** `[Q43 — resolved]` Ry handed this to my judgment with the key insight
> attached: *"we have a judgment safety round, so spot checks are more for optics."*
>
> **He's right, and naming it changes the design.** The *safety* guarantee is the preservation judge,
> and the judge runs on **100% of pages** — every single one, deterministically
> ([§4.5](#45-the-preservation-judge-pre-publish-integrity-check)). The spot-check was never what
> made a bulk run safe. It is the **human's window into a machine that already checked everything**,
> and "optics" here is not a slur — *earned confidence is a real product requirement*, and it is
> most of what a merchant is buying.
>
> **So the sample does not scale with the batch. It scales with human attention — which is fixed.**
> Ten percent of a million pages is 100,000 spot-checks reviewed by nobody, which is strictly worse
> than 25 reviewed by someone. The cap stays roughly human-sized (**~25, never past ~50**), and the
> effort goes into making those 25 *the right 25*:
>
> **Stratified, never random.** A random 25 out of 100,000 tells you almost nothing. A stratified 25
> tells you a great deal — sample deliberately across:
>
> - the pages the judge **flagged but passed** (the near-misses — the most informative pages in the run)
> - the **largest diffs** by magnitude of change
> - the **highest-revenue / highest-traffic** SKUs (where a mistake costs the most)
> - **one per distinct template, category, or content shape** present in the batch
> - a couple of genuinely random pages, as a control
>
> **And at catalog scale, the real instrument is a staged rollout, not a bigger sample.** For a run
> in the tens of thousands, publish a **first tranche (say 1%), stop, and let the user look** before
> continuing. That spends the user's attention where it can still change the outcome — *before* the
> other 99,000 pages are written — instead of after, which is the one thing a post-hoc sample of any
> size can never do. **A run you can stop after 1% is worth more than a sample you can inspect after
> 100%.**
>
> **The naming matters and belongs in the design docs:** call it a **confidence sample**. Calling it
> a "QA check" invites the user to believe the *sample* is the safety net, which would be the most
> dangerous misunderstanding this product could create — because the day it misses something, they'd
> conclude the sample was too small, when the truth is the sample was never the thing keeping them
> safe.

> **[RULED — R6] The staged rollout finds *natural* breaks — it does not slice by percentage.**
> Ry: *"I love the staged rollout, and this should try to be smart and look for tags or URL structure
> for natural breaks."*
>
> **A 1% tranche is an arbitrary line drawn through a catalog. A cohort is a group the merchant
> already believes in** — and that difference is the whole value of stopping. *"We published the 340
> pages tagged `climbing-gear`; take a look"* is a sentence a merchant can act on. *"We published
> 1,000 random pages"* is not: they don't know what they're looking at, so they can't tell you whether
> it's right.
>
> **Where the breaks come from — all free, all already in the catalog read:**
>
> | Source | Example |
> |---|---|
> | **Collections / categories** | Shopify collections, Woo product categories |
> | **Tags** | the merchant's own taxonomy — *"they tagged it, so they think about it that way"* |
> | **URL path structure** | `/collections/climbing/…`, `/product-category/hardware/…` |
> | **Product type / vendor / brand** | often the truest grouping in a messy catalog |
> | **Template / `template_suffix`** | pages that *render* alike will *break* alike — the most predictive break for our purposes |
>
> **[RULED — R6] pdpd defines the buckets. The user only chooses the order they run in.** Ry:
> *"our own logic is going to choose the natural breaks using tags, URL, collections, or metafields,
> and the user can only choose which order the buckets are run in, not how a bucket is defined,
> because that will get messy."*
>
> **This is the right line, and it is worth being precise about why.** A user-defined bucket is a
> user-defined *query* — arbitrary, overlapping, possibly empty, possibly covering the same page
> twice. Every one of those cases has to be answered *by the safety machinery*: which bucket's
> spot-check covers a page in two buckets? What does a staged rollout mean when tranche 2 contains
> half of tranche 1? **A bulk run is the most dangerous thing pdpd does, and letting the user define
> its units means the guarantees stop being ours to make.** pdpd derives buckets from structure the
> merchant *already committed to* — their tags, their collections, their URLs, their metafields — so
> every bucket is disjoint, non-empty, and explicable in the merchant's own vocabulary.
>
> **What the user gets is ordering, and ordering is enough.** They know which collection is highest
> stakes, which one they want to eyeball first, and which one they don't care about. That's the
> judgment they actually have and we don't.
>
> **pdpd's default order — by rising uncertainty:** start with **the exemplar's own bucket** (the
> group containing the page they already published and approved, where the evidence the
> transformation applies is strongest), then adjacent buckets, then the heterogeneous remainder
> **last** — by which point they have seen the pattern work several times and know what "right" looks
> like. **The user can reorder freely; this is just where the list starts.**
>
> **→ v2: user-definable bulk buckets.** A real feature for a mature user who has outgrown the
> automatic breaks — and one that needs its own answer to overlap, coverage, and empty sets before it
> can exist. Filed in [§12](#12-scope-calls), not lost.
>
> **Two unifications fall out of this, and they are why it's cheap to build:**
>
> - **A cohort is the stratification key** for the confidence sample above. One spot-check per cohort,
>   and the sample stops being a statistics problem and becomes an obvious one.
> - **A cohort is a selection rule**, which the bulk draft already stores
>   (see the draft-field table above). **The mechanism that resumes a run is the mechanism that
>   stages one.** Same object.
>
> **Fallback:** a catalog with no usable structure (no tags, flat URLs, one template) falls back to a
> size-based tranche. **Say so out loud when it happens** — *"we couldn't find a natural grouping, so
> we're publishing the first 500"* — because a user who thinks we found structure that we didn't will
> read a clean tranche as evidence about pages it says nothing about.

**Cost is an explicit constraint:** *"we're going to have to optimize model use and content
reading, so token use doesn't go out of control for these actions."* `[19:58]`

Worked example Ry gave: 100 listings for the same water gun in different models and sizes — a
spec table at the top, feature bullets, two paragraphs of brand voice at the bottom, and the
same branding image in the carousel across all 100. `[17:35]`

> **[RULED — R3] A bulk setup is never lost, and it can be saved as a draft.** Assembling a bulk
> run is real work — picking the exemplar, selecting the targets — and a browser tab closing must
> not destroy it.
>
> - **Auto-save, always.** The setup in progress is persisted as the user builds it. There is a
>   **"last bulk action setup"** they can always return to, with no explicit save.
> - **Named drafts.** The user can also deliberately **save a bulk action as a draft** — the
>   mechanism that lets them walk away and come back, including to go get approval for the spend
>   (see [§10.7](#107-spend-controls--usage-visibility)).
>
> **A bulk draft is deliberately minimal — it stores *references*, not content:**
>
> | Field | Why |
> |---|---|
> | **Exemplar** | The one PDP being used as the source-of-truth example for the run — stored as the **published version's id**, not a copy of it |
> | **Target set** | The collection of PDPs the action applies to |
> | **Selection rule** | *How* the set was chosen (whole catalog / collection / URL pattern / title pattern), kept **alongside** the resolved set — see the drift note below |
> | **Saved-at timestamp** | |
> | **`draftID`** | Unique, for matching |
> | **Label + status** | A user-given name, and whether this is the rolling auto-save or a named draft |
> | **Cost estimate at save time** | So a stale estimate is visibly stale rather than silently wrong |
>
> **The drift problem, which is why the selection *rule* is stored and not just the resolved list:**
> a catalog is a live thing. Between saving a draft and running it, products get added, renamed,
> and deleted — so the set a rule resolved to last week is not the set it resolves to today, and a
> stored list of ids may contain products that no longer exist. **Re-resolve the rule at run time,
> re-count, and re-estimate the cost before the user commits.** A draft is a saved *intention*, not
> a frozen work order.
>
> **Naming collision, flag for the spec:** "draft" now means two different things — an unpublished
> **PDP version** ([§4.7](#47-version-control)) and a saved **bulk setup** here. They are unrelated
> objects. Pick distinct user-facing words before this reaches the UI.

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

> **[RULED — R2] Metrics are in the free tier, deliberately partial.** Reading platform
> analytics needs a *read* scope, not a write scope, so metrics are free-tier-compatible — and
> giving away a slice of them is the whole upgrade motion. The free user must **see the tool
> working** before they will ever ask their boss for a write scope. `[Q32 — resolved]`
>
> | | **Free** | **Paid** |
> |---|---|---|
> | **KPIs** | Revenue, unit sales, traffic | + **conversion** (where the platform provides it), + the remaining top-5 platform KPIs |
> | **Windows** | Trailing **30** only | + trailing **90** and **365** |
> | **SKU coverage** | SKUs **sold in the last 30 days**, plus **every SKU published through pdpd** | ~~Full-catalog tracking~~ SKUs **sold in the last 2 years**, plus **every SKU published through pdpd** **[AMENDED — R8]** |
> | **% change vs. pre-edit baseline** | **Yes** — on edited SKUs. This is the point. | Yes, everywhere |
>
> The free tier is not a teaser that withholds the punchline: the **pre-edit baseline vs. now
> comparison is free**, on the pages they actually worked. What's paid is *depth* — longer
> windows, more KPIs, the whole catalog. A free user can prove pdpd earned money; a paid user
> can prove it at the scale and confidence a P&L conversation demands.
>
> **The full KPI list is a post-build-1 question.** Ry: *"I won't know until I experiment."*
> Fix the shape now (three KPIs free, conversion + top-5 paid), settle the exact list against a
> real platform later. The metrics event model must not make that list expensive to change.
>
> **Unchanged by tiering:** baselines must start collecting **at first edit**, on every tier,
> or they are gone forever. A free user's baseline is exactly as irreplaceable as a paid one.

> **[RULED — R8] "Full catalog" has a floor: a sale in the trailing two years.** The tracked-SKU
> population is now explicit on both tiers:
>
> - **Free:** every SKU with **at least one sale in the trailing 30 days**.
> - **Paid (all tiers):** every SKU with **at least one sale in the trailing 2 years**. A SKU
>   with no sale in two years is **not brought into metrics tracking at all** — the paid tier
>   tracks the *living* catalog, not the graveyard.
> - **The exception, on every tier: any SKU published through pdpd is always tracked**, sold or
>   not. Editing a never-sold SKU will be *common* — Ry expects a user to pick one obscure SKU as
>   their **standing test SKU** and iterate on it over and over rather than risk a top seller.
>   Those pages are exactly the ones whose metrics and pre-edit baselines must exist.
>
> This amends R2's "full-catalog tracking" above. It also sharpens the free-tier clause from
> "every SKU the user has *edited*" to "every SKU **published through pdpd**" — consistent with
> Q36 (R7): on free, a copied option that never passes the *"I pasted and launched, now check"*
> verification stays a draft and **earns no tracking or ROI**, so publish-verification is already
> the free tier's tracking gate.

> **[RULED — R7] Metrics/ROI is an admin surface by default.** `[Q25 — resolved R7]` The metrics and
> ROI reporting is **on for admins and off by default for regular (front-line) users**; an **admin
> can enable it per-user.** So the information architecture has two audiences: the manager/founder
> who sees the money by default, and the editor who sees it only when an admin turns it on for them.
> This keeps ROI a deliberate, permissioned view rather than something every seat sees automatically.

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

**Flow A — connect.** Sign in → **connect Shopify/Woo/BigCommerce with a read scope — mandatory,
every tier, no anonymous path [R2]** → pdpd ingests styling (via the API, or a CSS upload, or a
URL crawl — these are *style* paths layered on the connection, never a substitute for it) → pdpd
reads the sitemap and learns where PDPs live. `[02:10]`–`[04:13]`

**Flow B — edit one PDP (the core loop).** Pick a PDP → prompt in natural language → pdpd
generates option 1 → view before/after side-by-side or in a carousel, rendered in the site's CSS
→ iterate conversationally (overwrite the option, or fork option 2, option 3; **save any iteration
as a draft to come back to [R3]**) → upload assets, answer *"where should this go?"* — **appended
after the existing media, which is never removed or displaced [R3]** → settle on a version →
preservation judge compares it to the original → approve → **the publish step forks by tier [R1]:**

- **Free / read-only:** the judge's findings are shown as a **warning** → pdpd puts the finished
  description (and SEO text) on the **clipboard**, in the format the *connected platform's*
  editor actually accepts, with paste instructions to match **[R2]** → the user pastes it into
  their back end → pdpd **re-reads the public product page** and verifies its own text landed,
  marking the version `published` on evidence rather than on the user's word **[R2]**. pdpd
  writes nothing at any point. **One page at a time — no bulk, no CSV, no file export. [R2]**
- **Paid / connected:** pdpd reads the live page whole, pushes **only the designated field(s)**,
  reads it back, diffs, and files the paper trail.

→ offer SEO content → version saved. `[04:45]`–`[12:35]`

**Flow C — bulk.** Select the set (catalog / collection / URL pattern / title pattern) — **the setup
auto-saves as you build it and can be saved as a draft [R3]** → pdpd holds the action **pending
evidence** → user runs Flow B on one representative PDP **all the way to live** → user verifies the
live listing by hand → user supplies the published page as evidence and approves → **pdpd estimates
the cost and checks it against the spend cap; if it would breach, it offers pre-buy / run-anyway /
save-as-draft [R3]** → agents read every target first, apply, and **skip anything that diverges
wildly** into a review bucket → push field-scoped changes → spot-check ~10% (≤25) against originals
→ report, and route the user to the skipped bucket. `[16:15]`–`[20:23]`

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
- **A verified store connection is mandatory — every tier, no exceptions.** **[RULED — R2]**
  Free does not mean unauthenticated. Before pdpd will read a PDP, the user must connect the
  store with a platform read scope, which **proves they have access to the store they are asking
  us to work on**.

  > **The reason is plagiarism, and it is the argument that settles it.** Ry: *"I don't see how
  > we could prevent or high-friction site plagiarism without requiring a login to the store."*
  > With no ownership check, pdpd is a machine for pasting a **competitor's** product URL and
  > getting a rewritten version back. Nothing else about the product survives that — not the
  > app-store listing, not the merchant trust story, not the version history (whose account
  > would a stolen page's history even hang on?).
  >
  > **This overrides the transcript at `[15:03]`** (the paste-a-URL, no-connection path) and
  > demotes the URL-crawl and CSS-upload routes of [§4.1](#41-site--style-ingestion--three-paths)
  > to what they always really were: **style-ingestion fallbacks layered on a connected store**,
  > never a way in. `[Q4 — resolved]`

- **Access scope — resolved, and it turned out to be the pricing model.** **[RULED — R1]**
  There are **two tiers of connection, and they are two different products:**

  | | **Read-only (forever free)** | **Connected (paid)** |
  |---|---|---|
  | **Auth** | Read scopes only — **but a real, verified store connection [R2]** | A **second, explicit authorization** granting write to the designated field(s) |
  | **How changes reach the store** | **Copy to clipboard**, one page at a time — the user pastes the new description or SEO text into their platform's back end by hand | pdpd pushes via API |
  | **What the user gets** | The full editing loop: connect, style ingest, NL editing, before/after render, assets, **the preservation judge [R2]**, and **version control verified by re-reading the public page [R2]** | Everything, plus **post-to-site and bulk actions** |
  | **What pdpd risks** | Nothing. It cannot write. | Everything the hard constraints exist to protect |

  This is a very good shape and it does three things at once. It makes the **free tier genuinely
  useful** rather than crippled — the whole creative loop works, only the last inch is manual.
  It makes **write access a deliberate, separately-consented act**, which is exactly the story an
  app-store reviewer wants to hear and exactly the story a nervous merchant wants to hear. And it
  puts the **paid line precisely where pdpd takes on risk and cost** — post-to-site and bulk are
  the features that consume tokens and touch live stores. `[Q13, Q28 — partly resolved]`

- **No bulk hand-off in free, in any form.** **[RULED — R2]** All three platforms accept bulk
  product import by **CSV**, so a "generate 100 descriptions, download a spreadsheet, import it
  yourself" feature would be *the paid tier, given away* — writing at catalog scale with no write
  scope and no meter. Free hands over **exactly one description at a time, to the clipboard**. No
  CSV, no file export, no multi-page output. The paid line is **anything at scale**, whether pdpd
  pushes it or the user does. `[Q33 — resolved in part]`

- **The clipboard hands over the format the connected platform's editor accepts.** **[RULED — R2]**
  Shopify's description field has both a rich-text editor and an HTML view, and they behave
  completely differently; Woo and BigCommerce differ again. pdpd **knows which platform it is
  connected to** (see the mandatory-connection ruling above — this is a direct dividend of it), so
  it copies the right thing and shows the matching instruction at the moment of copy. The user is
  never asked to understand the distinction. `[Q33 — resolved]`

  > Rich text alone would have been *disqualifying*: it cannot carry a `<script>`, an app block,
  > or a liquid tag — so a rich-text clipboard would **silently undo the preservation judge's
  > entire job** at the last inch. Whatever we copy must be able to carry everything the judge
  > just promised to preserve.

- **Free-tier version history hangs on a *verified* publish, not a claim.** **[RULED — R2]** After
  an export, pdpd **re-reads the public product page** and looks for its own text. Found → the
  version is marked `published`, with a real timestamp. Not found → it stays `exported`. This
  needs no write scope and no special read scope (it is a public page), and it is the only option
  that yields **truth**: a self-reported *"yes, I pasted it"* would poison every metrics baseline
  built on top of it, and the pre-edit-vs-now comparison is precisely what the free tier exists to
  show. `[Q31 — resolved]`
  >
  > **Worth designing for now, cheap now and expensive later:** the case where the public page
  > changed but **does not match** what we exported — the user edited further, or their theme
  > mangled the paste. That is a first-class event (*"your live page doesn't match the version you
  > exported"*), not an error, and catching it is what stops a mangled paste from looking like
  > **our** bug on a store we never touched.

- **Consequence for the architecture:** the write path is not a config flag bolted onto the read
  path. **Read-only must be a first-class, fully-supported mode**, not a degraded one — which
  means the publish step is a *plug-in destination* (clipboard | live store | preview store), and
  version control must work with **no store write access at all**. In free mode there is no
  "published version" event to hang history on, so history hangs on **exported → verified-live**,
  which the public-page re-read supplies (see [Q19/Q20](#version-control--ab)).

## 7. AI behavior & guardrails

**May act on its own:** draft PDP options from a prompt; learn a site's CSS and sitemap; suggest
asset placement; propose SEO content; read pages.

**Requires explicit human approval:** *any* write to a live store; the bulk action (twice over —
approval of the exemplar, then approval of the batch against it).

**Must never:** create a page on a merchant's site `[09:21]`; write outside the designated
field(s) `[10:01]`; modify theme or CSS assets **[R1]**; **remove, replace, or reorder media it
did not add — and never, under any circumstance, touch the primary image [R3]** (see
[§4.4a](#44a-media-safety--the-fourth-hard-constraint)); disturb custom code, third-party app
hooks, or advertising integrations `[11:18]`; publish without a preservation-judge pass `[08:43]`;
publish without a pre- and post-read of the whole page and a diff on file `[12:13]`; **delete a
published version from a user's history [R3]**.

**Must refuse to act, and escalate to a human, when:** a bulk target *"looks wildly different
than the user's input"* — flag it, skip it, bucket it for review. `[19:21]`

**Must stop, mid-flight, when:** a run would carry the user past their **daily or monthly spend
cap** **[R3]** — see [§10.7](#107-spend-controls--usage-visibility).

**Cost is a guardrail twice over, not just a bill:** model use and page reading must be optimized
so *our* token spend on bulk *"doesn't go out of control"* `[19:58]` — and the *user's* spend is
bounded by their own caps, visible to them in real time. **[R3]**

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
- **Today's spend is on-screen, not on the invoice.** **[R3]** Plus a `Usage` section in settings
  carrying real usage and spend reporting, and caps the user sets themselves. A metered product
  that hides its meter is a product people are afraid to press the button on. →
  [§10.7](#107-spend-controls--usage-visibility)
- **Media is add-only, and the UI must say so before the user asks.** **[R3]** The primary image
  should *read* as locked — not silently refuse to move. → [§4.4a](#44a-media-safety--the-fourth-hard-constraint)
- **Disagreement with reality is shown, not resolved behind the user's back.** **[R3]** When the
  merchant deleted pdpd's media by hand, it comes back **greyed out with ↩ / ✕** — information
  offered once, at the moment it's relevant, where **doing nothing is a valid answer**. The same
  posture the *"your live page doesn't match what you exported"* event takes
  ([§6](#6-data-platforms--integrations)). Two instances of one pattern: **surface the mismatch,
  default to reality, keep the undo.**
- No visual references, no app comparisons, no brand direction given in this recording.
  → [Q24](#design--ux)

## 9. Scale & non-functional constraints

| Constraint | Value | Source |
|---|---|---|
| Bulk batch, worked example | 100 listings | `[17:35]` |
| Catalog scale, stated ambition | 10,000 SKUs edited per customer per year; catalog-wide reporting | `[22:33]` |
| Repo-level ambition | *"up to millions"* of PDPs | [`CLAUDE.md`](../../../CLAUDE.md) — **not said in this transcript**; **reconciled in R4: both targets are supported** (below) |
| Bulk spot-check | ~10% of the batch, **max 25 listings** — **[R5]** re-cast as a **stratified confidence sample** that does *not* grow with the batch; staged rollout is the scale instrument | `[19:34]` |
| Token/model cost | Must be actively optimized; named as a real risk | `[19:58]` |
| Metrics windows | Trailing 30 / 90 / 365 | `[21:06]` |
| Metrics fidelity | Must match the platform's own reports exactly | `[23:24]` |

> **[RULED — R4] pdpd supports both scale targets. There is no "which one."** `[Q26 — resolved]`
>
> The 100-listing batch and the million-SKU catalog are **both** design targets. The apparent
> contradiction between the transcript's numbers and [`CLAUDE.md`](../../../CLAUDE.md)'s
> *"up to millions"* was never a contradiction — it was **the same product serving the two ends of
> one ICP**, and R4's ICP ruling ([§3](#3-users--personas)) is why: the 20-store, $4B merchant with
> a bespoke stack is squarely in scope, and so is the operator with 400 SKUs.
>
> **The commercial half of the ruling — the large catalog must not be punished for being large.**
> Per-PDP metering means a million-SKU run bills a million times, and a naïve meter would make pdpd
> absurd at exactly the scale where it is most valuable. So: **credits sell in large increments at
> deep discounts**, and **usage earns a rebate** — see
> [§10.3](#103-paid--three-tiers-month-to-month).
>
> **The engineering half — what "millions" actually costs us, stated so the spec can't dodge it:**
>
> - **Bulk fan-out is the whole architecture at this scale.** A million-page run is not a bigger
>   version of a hundred-page run; it is a queue, a rate-limit budget against the platform's API,
>   partial-failure semantics, resumability, and **staged rollout** — publish a tranche, stop, let
>   the user look. **[R5]** *(The spot-check does **not** scale up with the batch; it was never the
>   safety net. See [§4.10](#410-bulk-actions--gated-on-published-evidence).)*
> - **The judge runs on every page.** At a million pages, the R4 heuristics-first ladder
>   ([§4.5](#45-the-preservation-judge-pre-publish-integrity-check)) stops being an optimization
>   and becomes the only reason the run is affordable at all.
> - **Version control stores every published version of every page.** At catalog scale this is the
>   single largest thing pdpd owns, and it is the open storage question — [Q20](#version-control--ab).
>   *"Millions"* is now a **requirement** on that answer, not a hypothetical.
>
> **The one thing this ruling does *not* license:** building the million-SKU machinery first.
> Scale is a v1 *requirement on the design*, not a v1 *deliverable* — the seam must exist, the
> assumptions must not preclude it, and nothing in the data model may be O(catalog) in a way that
> only shows up at a million. → [`planning/04-roadmap.md`](../../planning/04-roadmap.md).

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

**Not in the recording — established across editing rounds 1 and 2.** R1 set *where the paid
line sits* (write access). **R2 set how it meters, and closed the tier structure end to end.**
**[RULED — R1, R2]**

### 10.1 The line

**A forever-free read-only tier, and paid tiers defined by write access.** The free tier costs
pdpd inference but takes on **zero risk to a merchant's store**; the paid tier begins at
precisely the point where pdpd's costs and liabilities begin. It lets a skeptical front-line user
prove the tool's value *before* their boss is ever asked to grant a write scope — and it generates
the thing pdpd needs most in year one: **evidence that the edits are good**, produced by people who
never had to trust us with write access.

**This line is worth defending against future pressure to move it.**

### 10.2 Free — forever

**[RULED — R2]**

| | |
|---|---|
| **Store connection** | **Required** (read scope). No anonymous mode — see [§6](#6-data-platforms--integrations). |
| **Seats** | **Up to 5**, on **1 store** |
| **Edits** | **Truly unlimited.** No monthly quota, no rate limit. |
| **Hand-off** | **Clipboard, one page at a time.** No bulk. No CSV. No file export. |
| **Preservation judge** | **Yes** — every edit, every tier |
| **Version history** | **Yes**, verified by re-reading the public page |
| **Metrics** | Revenue / units / traffic · trailing 30 · SKUs sold in the last 30 days + every pdpd-published SKU `[R8]` · **% change vs. pre-edit baseline** |

Free is **five seats, not one** — deliberately mirroring tier 1's seat count, so that the free and
paid products differ by **exactly one thing: the ability to touch your store.** That is the
cleanest sentence we can possibly put in front of a nervous merchant or an app-store reviewer, and
it is worth the extra inference to be able to say it.

Free is **unlimited**, and that is a real cost with no revenue against it. It is accepted on
purpose: a metered free tier would tell a front-line editor *"you have used up your creativity this
month,"* which is the precise opposite of the product's thesis `[01:03]`. The bound on free is
**seats and store count**, not effort.

### 10.3 Paid — three tiers, month-to-month

**[RULED — R2]** All three unlock write access (behind a second, explicit authorization),
**post-to-site**, and **bulk actions**. **No annual option** — every tier is month-to-month.

| | **Subscription** (per store / mo) | **Seats** (per store) | **Bulk** | **Credits** |
|---|---|---|---|---|
| **Tier 1** | **$10** | up to **5** | **$0.01** / PDP published | pre-buy at **25% off** |
| **Tier 2** | **$25** | up to **20** | **$0.01** / PDP published | pre-buy at **25% off** |
| **Tier 3** | **$150** | **unlimited** | **$0.005** / PDP published | **monthly allotment included**, plus pre-buy at 25% off |

> **The subscription figures are [RULED — R3] *placeholders*, and Ry said so when he set them.**
> They exist so that every downstream document — the financial simulator, the P&L model, the
> packaging doc — has a concrete number to compute against instead of a blank. **They are not a
> pricing decision** and nothing may cite them as one. The real numbers are
> [`planning/05-pricing-and-packaging.md`](../../planning/05-pricing-and-packaging.md)'s job, and
> anything built on these must survive them changing.
>
> What is *not* a placeholder is the **structure** R2 ruled: flat per store, seat-banded, plus a
> usage meter on bulk — and the **shape** of the ladder these numbers sketch, where tier 3 is a
> step-change rather than an increment (a 6× jump from tier 2, for unlimited seats, cheaper bulk,
> and an included credit allotment).

> **[RULED — R4] Volume is rewarded twice: bundles going in, rebates coming out.** This is the
> commercial answer to [Q26](#9-scale--non-functional-constraints) — *"so the million-SKU catalogs
> aren't penalized."*
>
> **1. Credits sell in larger increments for bigger discounts.** The 25%-off pre-buy is the floor,
> not the ceiling; larger bundles discount further. (Bundle sizes and their rates: **not yet set** —
> the simulator's job.)
>
> **2. A monthly usage rebate, paid in credits.** Cross a threshold in a calendar month and pdpd
> **credits a percentage of that usage back to the account**:
>
> | Credits used in a month | Rebate | Credits returned |
> |---|---|---|
> | **10,000** | **10%** | 1,000 |
> | **100,000** | **15%** | 15,000 |
> | **500,000** | **25%** | 125,000 |
> | **1,000,000+** | **75%** | 750,000+ |
>
> **These are Ry's placeholders, like the subscription prices — set to be modeled, not to be
> quoted.** They go into the financial simulator as given.
>
> **Two things to flag before the simulator runs, because they will decide whether these numbers
> survive:**
>
> - **The 75% tier is a discontinuity, not a slope.** The curve runs 10 → 15 → 25 and then jumps to
>   **75**. At a million credits, a tier-3 user pays $0.005/PDP, pre-buys at 25% off ($0.00375), and
>   is then handed 75% of their usage back — an **effective ~$0.0009 per published PDP**, before we
>   pay for the read, the judge, the generation, and the verify. **That is very likely below what
>   the page costs us to produce**, which would mean the biggest catalogs are the least profitable —
>   the exact opposite of the ruling's intent. If 75% is deliberate (a land-grab price for
>   lighthouse accounts), it should be named as one; if it was meant to be 35%, the simulator will
>   say so loudly either way. **I've entered it as written.**
> - **A rebate paid in credits is not a discount — it's a retention device**, and that is probably
>   why it's the right instrument. Cash back reduces revenue; credits back **reduce revenue only if
>   they get used**, and using them requires coming back next month.

> **[RULED — R5] Credits never expire.** `[Q44 — resolved]` Ry: *"c'mon, you know me by now."*
> Fair — it is the only answer consistent with everything else in this document. **A user who
> downgrades keeps every version, every original, and every paper trail
> ([§10.6](#106-downgrade)); a user who earned credits keeps those too.** An expiring credit is a
> penalty for not spending fast enough, and pdpd does not punish people for going slowly.
>
> **What it costs us, stated plainly:** the credit balance is a **permanent liability** — unbilled
> future work, sitting on the books with no clock on it. **Breakage is therefore ~zero by policy**,
> and the financial model must assume so (`breakage_rate = 0`, and *not* as a placeholder — as a
> ruling). Credits only ever evaporate when an account does.
>
> **And it is a marketing asset, so it should be said out loud:** *"your credits never expire"* is a
> trust promise in a category built on the opposite, and it costs us nothing we weren't already
> going to owe. It belongs on the pricing page.

### 10.4 The meter — one PDP successfully published

**[RULED — R2]** The unit is **a product page pdpd actually wrote to a live store in a bulk run.**
Nothing else ticks: not the pre-flight read, not a page the batch **flagged and skipped** into the
review bucket, not the end-of-run spot-check. A 100-listing run that buckets 12 bills **88¢**.

The invoice line reads *"88 PDPs published"* — a merchant can predict it, verify it against their
own store, and never has to ask what counts as one. **That is the whole requirement.** The
competitive research is unambiguous that Salesforce's `$2/conversation` died precisely because
nobody could answer that question (see
[`research/pdp-nl-editor-competitive-research.md`](../../research/pdp-nl-editor-competitive-research.md) §10),
and *"per-PDP-published"* is the most legible unit the product can offer.

> **The exposure this creates, stated plainly so the pricing doc doesn't discover it later:** we
> pay tokens to read, judge, and skip every bucketed page, and **bill nothing for them**. A batch
> we mostly refuse to touch is cheap for the merchant and expensive for us.
>
> This is the **correct** incentive — it pays us to pre-flight accurately, and it means the safety
> machinery can never be accused of padding a bill.

> **[RULED — R4] We eat the cost, and there is no floor, no minimum, and no skipped-page fee.**
> `[Q37 — resolved]`
>
> I asked for a pricing answer and Ry gave an engineering one, which was the right move: **the
> exposure isn't a billing problem, it's an efficiency problem.** *"Yes we eat this cost, and the
> efficiency of the judge agent needs to be excellent."*
>
> The mechanism is the **heuristics-first judge** ruled in
> [§4.5](#45-the-preservation-judge-pre-publish-integrity-check): deterministic checks — table
> counts, blank descriptions, length ratios, link counts — fail the obvious cases **without ever
> calling a model**. A page we refuse should cost us a regex, not a completion. Once that holds,
> a user re-running a catalog we keep declining is running the **cheapest** thing pdpd does, and
> the "floor" I was worried about protects against nothing worth protecting against.
>
> **Why this is better than the fee I was going to propose:** any skipped-page charge would have
> billed the user *for the safety feature*, at the exact moment it protected them. It would have
> put a price on caution and taught them to turn it off. **The judge is the product's whole
> promise; charging for it would have been charging for the promise.**
>
> **What it does create is an engineering obligation with a number attached.** "Excellent
> efficiency" is now a **requirement**, not an aspiration: the tier-1 pass must be cheap enough
> that a fully-refused batch is a rounding error — which is also the only thing that makes a
> million-page run affordable ([§9](#9-scale--non-functional-constraints)). That belongs in
> [`planning/01-product-requirements.md`](../../planning/01-product-requirements.md) as a
> non-functional requirement, with a target cost-per-page-judged, and it belongs in
> [`spec/05-ai-agent-and-guardrails.md`](../../spec/05-ai-agent-and-guardrails.md) as the judge's
> architecture. **The one thing that would break it is a tier-1 that escalates too often** — a
> judge that calls a model on every page is the exposure, restored.

### 10.5 The ladder — free → trial → paid

**[RULED — R2]** This is the shape of the whole funnel, and it is unusually good.

1. **Every account starts free.** No write authorization is requested at signup. **Onboarding
   actively recommends staying on free** to get acquainted with the tool.
2. **The user pulls the trial themselves, whenever they want** — a **30-day tier-3 trial**, from
   any free account that hasn't used it. **The offer never expires.** It is not a countdown that
   starts the moment they sign up; it is a lever sitting there for whenever they are ready.
3. **The trial waives the subscription, not the meter.** Tier-3 features are free for 30 days —
   write access, unlimited seats, post-to-site, the full data-science view — but **bulk actions
   still bill at $0.005 per PDP published.**
4. **No card to start the trial. A card is required to run bulk.** The payment wall appears at
   the moment they click *run bulk*, with the cost **estimated before they commit**
   (*"4,312 PDPs × $0.005 = $21.56"*). Single-page publishing during the trial is free and
   uncarded — **the trust-building act is never behind a payment form.**
5. **Downgrade keeps everything** (see [§10.6](#106-downgrade)).
6. **The trial is once. It is never re-offered.** **[RULED — R3]** A user who takes the 30-day
   tier-3 trial and downgrades to free does **not** get another one — not after 6 months, not
   ever. This **reverses R2's re-offerable trial**, which is retired.

> **Why this is right, and why it should survive contact with a growth consultant:** nobody is
> ever asked to grant write access to their store before they have watched pdpd work on it. The
> two scary asks — *let us write to your store* and *give us your card* — are **separated**, and
> each lands at the moment its value is most obvious. And "free" is never a lesser thing a user
> got stuck with when a clock ran out; it is where they chose to start.
>
> **And the trial keeps its weight because it only comes around once.** A recurring free tier-3
> window is not a trial, it is a discount schedule — it teaches a patient user to bulk-publish in
> 30-day bursts twice a year and never subscribe, and it makes the single most valuable thing
> pdpd gives away feel routine. The offer never expiring (item 2) is what makes once-only fair:
> the user is never rushed into spending it, so they have no grievance when it's gone. **Never
> expiring and never repeating are the same ruling seen from two sides.**

### 10.6 Downgrade

**[RULED — R2]** A user who trials tier 3, bulk-edits 5,000 PDPs, and drops to free on day 31
**keeps all of it**: every published version, every pristine original, every paper trail, and the
metrics on all 5,000 SKUs. The free metrics view simply now applies to a much larger set of edited
SKUs.

**They lose the abilities, not the record.** Write access and bulk are revoked; the store stays
connected on its read scope; the editing loop keeps working; new edits go to the clipboard.

> This is not generosity, it is the strongest upgrade argument the product can build: **every day
> a downgraded user does not pay, the evidence that they should gets stronger** — their ROI charts
> keep accruing on 5,000 pages pdpd edited, in a tool that will no longer publish for them.

### 10.7 Spend controls & usage visibility

**[RULED — R3]** A metered product owes the user a brake and a speedometer. Both are **in v1**,
and they are a **product surface, not a billing afterthought.**

**The brake — user-set guardrails.**

- The user can set a **daily spend cap** and a **monthly spend cap** on their account.
- **Every paid account has a monthly cap by default** — it is never zero, never unset, and a user
  who never opens settings is still protected:

  | | **Default monthly cap** |
  |---|---|
  | **Tier 1** | **$50** |
  | **Tier 2** | **$50** |
  | **Tier 3** | **$100** |

- Caps are the user's to raise, lower, or (with a deliberate act) remove. The default is a floor
  of safety, not a ceiling on the business.

**The speedometer — usage always visible.**

- **Today's spend is shown clearly, in the product**, not buried in an invoice at month's end.
- **Settings carries a `Usage` section** with legible usage and spend reporting: what has been
  spent today, month-to-date, against which caps, and on what — bulk runs, PDPs published, credits
  drawn.
- The bulk pre-flight estimate already promised in [§10.5](#105-the-ladder--free--trial--paid)
  (*"4,312 PDPs × $0.005 = $21.56"*) is the same surface seen from the other end: **the cost is
  known before the spend and visible after it.**

**The forecast — the cap is predicted, never discovered.** **[RULED — R3, closing Q38]**

pdpd already knows what a bulk run will cost before it runs. It must therefore also know whether
that cost **fits inside the user's remaining cap** — and say so *before* the user commits, not by
stopping a job halfway through and leaving them to work out why.

So when a queued run would breach a daily or monthly cap, pdpd computes the **deficit** and the
**credits needed to cover it**, and offers three doors:

| Door | What happens |
|---|---|
| **Pre-buy credits** | The CTA, and the recommended path: *"this run needs 1,800 more credits than your cap allows — buy them now at **25% off**."* The discount makes the door that unblocks the user **also the best-value door**, which is exactly the alignment you want at a payment wall. |
| **Run it anyway** | The run proceeds and **does as many bulk actions as the account allows**, stopping cleanly at the cap. Nothing is broken; the run is simply partial, and reported as such — and **the unpublished remainder is handed back as a bulk draft [RULED — R3]**, so a partial run is a resumable one. |
| **Save as a draft** | The run is parked as a **bulk action draft** ([§4.10](#410-bulk-actions--gated-on-published-evidence)) so the user can go **get permission for the additional spend** and come back to it intact. This is the door for the front-line editor who does not control the budget — which, per [§3](#3-users--personas), is *the primary persona*. |

> **This is what makes the spend cap a feature rather than an obstacle.** A cap that silently
> kills a job at PDP 1,900 of 4,000 is a bug the user experiences as our failure. A cap that says
> *"this run is 1,800 credits past your limit — here are your three options"* is the tool doing its
> job. The **prediction is the product**; the enforcement is just the backstop behind it.
>
> **The third door is the one that reveals the real user.** Front-line editors don't have spending
> authority — the whole free tier exists because *"the boss"* is a separate person who must be
> convinced (`[22:03]`, [§3](#3-users--personas)). "Save this run, go get approval, come back and
> press go" is the same insight applied to money instead of write scopes, and it means **a spend
> cap turns into a purchase conversation instead of an abandoned session.**
>
> **Architecturally:** the meter that bills ([§10.4](#104-the-meter--one-pdp-successfully-published))
> and the meter that enforces the cap are **the same meter**, it must run **in real time during a
> bulk run** (a cap discovered at invoice time is not a cap), and it must be able to **halt a run
> cleanly mid-flight** — the "run it anyway" door requires exactly that. The forecast is a cheap
> pre-flight query against the same numbers.
>
> **The remainder comes back as a draft. [RULED — R3]** When "run it anyway" stops at the cap, the
> **unpublished remainder is handed back as a bulk action draft** rather than discarded. It costs
> nothing — the draft object already exists ([§4.10](#410-bulk-actions--gated-on-published-evidence))
> and the selection rule re-resolves at run time — and it means **a partial run is a resumable one
> without inventing a "paused run" state.** The user tops up their cap or buys credits, opens the
> draft, and finishes the job.

> **What a spend cap is, and what it is not. [RULED — R3]** The cap is the **user's own device for
> not overspending by accident.** It is a **transparency and safety control**, not a pdpd-imposed
> spend limit and not a commercial lever — we are not rationing anyone's usage, we are making sure
> nobody wakes up to a bill they didn't mean to run up.
>
> This has one immediate consequence, and it is the reason Ry ruled it explicitly: **caps must not
> be modeled as revenue ceilings.** A user who hits a cap and wants the volume raises the cap or
> buys the credits — that is the whole point of the forecast and the three doors. Treating the
> default cap as a bound on what a subscriber will ever spend would be modeling *our own guardrail*
> as *their demand*, and it would understate the business. The
> [financial simulator](../../../tools/financial-simulator/PLAN.md) therefore **does not model caps
> at all**, deliberately, and says so.

> **Why this belongs in the summary and not only in the pricing doc:** *"we're going to have to
> optimize model use and content reading, so token use doesn't go out of control"* `[19:58]` is a
> constraint Ry stated about **our** costs. This is the same sentence pointed at the **user's**
> costs — and a merchant who cannot see, predict, and bound what a bulk run will cost them will
> not run one. A cap that stops a runaway job is worth more to adoption than a discount.

### 10.8 Still open

- **The subscription prices themselves.** R3 set **$10 / $25 / $150 per store** as explicit
  **placeholders** so downstream models have something to compute against
  ([§10.3](#103-paid--three-tiers-month-to-month)). The real numbers are the pricing doc's.
- **The exact paid KPI list** — a **post-build-1 question**, by Ry's explicit call: *"I won't know
  until I experiment."* The *shape* is fixed (see [§4.11](#411-metrics--roi--in-scope-from-day-one)):
  three KPIs free, conversion + the full top-5 paid, plus the longer windows and catalog-wide
  tracking (bounded by R8's two-year sale window). The metrics **event model must not make that
  list expensive to change.**
- ~~**A floor for the skipped-page exposure.**~~ **[RULED — R4]** There isn't one. We absorb it,
  and the answer is an efficient judge — see [§10.4](#104-the-meter--one-pdp-successfully-published).
- **The rebate rates**, and whether the **75% tier** survives contact with our own cost per page —
  see [§10.3](#103-paid--three-tiers-month-to-month). Simulator's job.
- **Do rebate credits expire?** An unredeemed credit is a liability that never ages. **Open.**
- **Multi-store, priced per store.** R4 put the **20-store, $4B merchant inside the ICP**
  ([§3](#3-users--personas)), which retires the "is an agency a target?" framing and replaces it
  with a sharper question: **does flat per-store pricing survive twenty stores under one roof?**
  Twenty × tier 3 is $3,000/mo in subscription before a single PDP is published. Nobody has ruled
  on it. → **[Q42](#business-model)**

### 10.9 The ROI case — the arithmetic that sells

**[RULED — R5]** `[Q42 — resolved]` I asked whether flat per-store pricing survives a 20-store
merchant paying **$3,000/mo** in subscription before a single PDP publishes. Ry's answer was to do
the arithmetic, and the arithmetic ends the question:

> *"A 20-store merchant pays 6 or 7 figures to their tech stack and has a huge payroll, so $3,000/mo
> is arguably insignificant if they free up tens or hundreds of hours of human capital per month."*

**His worked example, with the meter added back in:**

| | Manual today | With pdpd |
|---|---|---|
| 10 front-line staff × 30 hrs/wk × $30/hr × 4.3 wks | **$38,700 / mo** in PDP wages | — |
| Same PDP volume at **3× throughput** | — | $12,900 / mo in wages |
| pdpd subscription — 20 stores × $150 | — | $3,000 / mo |
| pdpd meter — ~15,000 PDPs published × $0.005 | — | **$77 / mo** |
| **Total** | **$38,700** | **$15,977** |
| | | **↓ $22,723 / mo — $272,676 / yr** |

**$3,000 is not the number a CFO looks at. $22,700 is.** The subscription is 13% of the value
released, and it is being compared against a payroll line, not against another SaaS bill. That is the
whole answer to Q42: **per-store pricing survives because it is not the denominator in any decision
the buyer is actually making.**

> **The finding hiding inside Ry's math, which he may not have gone looking for: at this customer,
> the meter is a rounding error.** $77 against a $3,000 subscription — **97% of what we charge a
> labor-displacement customer is the flat fee.** But at true catalog scale, a million published PDPs
> is **$5,000/mo of meter** against the same $3,000 of subscription, and the ratio inverts.
>
> **So the ICP contains two entirely different revenue physics**, and R4's *"both scale targets"*
> ruling committed us to serving both. The pricing doc has to be built knowing that — a change that
> optimizes the meter barely moves the 10-person content team, and a change to the subscription
> barely moves the million-SKU catalog. **They are not the same customer with different volumes.
> They are two businesses sharing a product.**

**The deliverable: an ROI calculator, as a webpage, for the sales process.** Ry: *"this math should
turn into an ROI calculator webpage for my sales process."* → planned in
[`tools/roi-calculator/PLAN.md`](../../../tools/roi-calculator/PLAN.md); it is a **go-to-market
asset** and belongs to [`planning/06-go-to-market.md`](../../planning/06-go-to-market.md).

**Two things it has to get right, or it will backfire:**

1. **Do not lead with "fire six of your ten people."** The cost-avoidance framing computes the
   headline number, but the buyer is very often the *manager of those ten people*, and no manager
   buys the tool that makes their team redundant. It also **contradicts pdpd's own thesis** —
   *"eliminate the tedious manual work… and bring more human creativity to the task"* `[01:03]`. The
   calculator must offer **both framings**, and default to the second:
   - **Cost avoidance** — same PDP output, fewer hours. → *"$272k/yr."*
   - **Capacity gain** — same team, same cost, **3× the PDPs**. → *"the 10,000 pages you were never
     going to get to."*
2. **The multiplier is the only input that matters, and we currently made it up.** Everything above
   rests on **3×** — Ry's own estimate, and he thinks it's conservative (*"I think it will be even
   more"*). It should be the calculator's prominent slider, not a buried constant. **And it is
   measurable:** pdpd already plans to track *"hours of users spent in the tool"* against pages
   published ([§4.11](#411-metrics--roi--in-scope-from-day-one)) — which means **our own telemetry
   can replace the guess with an observed number.** The sales tool's central claim gets validated by
   the product it sells. That loop should be built on purpose.

### 10.10 The burst and the annuity — how a big catalog actually pays

**[RULED — R6]** Ry, on the million-SKU merchant:

> *"$8,000 is easily justifiable for that month's PDP processing budget, and have 1,000,000
> absolutely perfect, error-free, typo-free, SEO-optimized listings live on the site, with tens or
> hundreds of hours of human capital freed up in parallel for revenue-driving activities. **It's not
> like they'll need to spend that again month after month.**"*

**The $8,000 month:**

| | |
|---|---|
| Subscription — 20 stores × $150 | $3,000 |
| Meter — 1,000,000 PDPs × $0.005 | $5,000 |
| **Total, for a catalog that is now clean end to end** | **$8,000** |

**And then it stops.** Next month the catalog is already correct; usage collapses to new products and
revisions — call it 20,000 pages — which is **$100 of meter against a $3,000 subscription.**

> **This is the most consequential thing said about the business model since the meter itself, and it
> cuts two ways.**
>
> **The good half — the sales argument is unanswerable.** A million listings, hand-edited at fifteen
> minutes each, is **250,000 hours — about $7.5M of loaded labor.** No one is ever going to authorize
> that, which means **the alternative to pdpd is not "pay someone else." It is "it never happens."**
> The catalog stays broken forever, quietly leaking conversion on a million pages. Against that,
> $8,000 is not a cost to be justified; it is the price of an outcome that was previously *unavailable
> at any price.* **The whale has no cost to avoid — which is exactly why the ROI calculator leads with
> capacity gain, not cost avoidance ([§10.9](#109-the-roi-case--the-arithmetic-that-sells)).**
>
> **The dangerous half — metered revenue from a big catalog is a burst, not an annuity.** Month 1:
> $8,000. Month 2 onward: $3,100. **The meter drops ~98% and never recovers**, because we *fixed the
> thing they were paying us to fix.** That is the honest shape of a remediation business.
>
> **[RULED — R6] The financial simulator will *not* model this, and that is deliberate.** My instinct
> was to build a cohort usage model — catalog size, remediation months, maintenance rate, churn by
> tenure. Ry cut it: *"a cohort model is way too complicated for this financial model/simulator — that
> will be saved for the full operations/CFO financial model tied to the big 3, which is out of scope
> for pdpd."* The burst is absorbed into the simulator's **flat usage rate**, set by the person who
> knows what it contains, and the question of how to represent it properly waits until he is actually
> modeling. **The insight lives here, in the summary, where it is a fact about the business. It does
> not have to live in the tool to be true.**
>
> **So pdpd is two businesses, and R6 names them:**
>
> | | **The burst** | **The annuity** |
> |---|---|---|
> | What it is | Full-catalog remediation | Ongoing maintenance |
> | Paid via | **The meter** | **The subscription** |
> | Shape | One large month, then gone | Flat, forever |
> | It buys | A clean catalog | New SKUs, revisions, metrics, version history, and (v2) A/B |
> | Risk | **It ends** | **It has to be worth $3,000 after the burst is over** |
>
> **The retention question this creates is the one to worry about**, and it is new: *the month after a
> merchant's catalog is perfect, why do they keep paying?* The answer had better be **the annuity
> half of the product** — the ROI metrics that keep proving the edit worked, version control as the
> system of record for every page, the new SKUs that arrive every week, and the iteration the metrics
> point at. **If the merchant experiences pdpd as a one-time cleanup service, they will churn the
> month after the burst, and the burst will have been the whole relationship.** → **[Q47](#business-model)**
>
> That is not a reason to fear the burst. **The burst is the best acquisition event this product
> has** — nothing else gets a merchant to feel a million pages get better in a week. It is a reason to
> make sure something is waiting on the other side of it.
>
> **[RULED — R7] What is waiting on the other side of the burst: the scheduled external-source
> auto-update, and never-ending human-operated media enrichment.** `[Q47 — resolved R7]` The
> annuity is not a vaguer version of the burst — it is **two concrete, recurring jobs.** First, the
> **scheduled external-source watch** (summary 02's flagship: sources re-checked on a cadence,
> part-number supersessions and spec changes detected and re-published) is **inherently recurring
> work** — a catalog that stays correct because pdpd keeps re-checking its sources is a subscription
> a merchant keeps paying for. Second, pdpd **encourages ongoing media enrichment** — adding and
> updating photos and video (incl. YouTube, [§4.4](#44-asset-upload--placement)) — which **raises
> conversion and never finishes**, and is **human-operated** by design, so it is a reason to stay in
> the tool month after month. The burst cleans the catalog once; **these keep it alive**, which is
> exactly the churn answer Q47 asked for.

**And the hats are real. [R6]** *"Obviously they'll get some free pdpd.ai hats for all that spend!"*
A spend-triggered swag gesture is a genuinely good instinct at exactly this moment — the moment a
merchant has just written the biggest cheque of the relationship and is about to find out whether
anyone noticed. **The burst is precisely where a company feels either celebrated or invoiced.**
Parked as a go-to-market item, not a product one → [`planning/06-go-to-market.md`](../../planning/06-go-to-market.md).

## 11. Competitive positioning

Not discussed in this recording, beyond the single claim that ROI tracking *"sets this apart
from other tools out there."* `[20:24]` The standing competitive work lives in
[`../../research/pdp-nl-editor-competitive-research.md`](../../research/pdp-nl-editor-competitive-research.md)
and should be reconciled against this summary rather than restated here. → [Q29](#business-model)

## 12. Scope calls

**Updated with round-1, round-2, and round-3 rulings.**

**Updated with round-4 and round-5 rulings.**

| In v1 | Deliberately out (permanent) | v2 / later |
|---|---|---|
| **The containment check** — one primitive doing three jobs: page-builder detection, free-tier paste verification, silent-publish-failure detection **[R5]** | **Any vision model / screenshot reader for page-builder detection** — unnecessary and expensive **[R5]** | |
| **Staged rollout on large batches** — publish a tranche, stop, let the user look **[R5]**; **buckets derived from the catalog's own structure, ordered by the user [R6]** | **A spot-check that grows with the batch** — it was never the safety net **[R5]** | **User-definable bulk buckets** — needs answers for overlap, coverage, and empty sets first **[R6]** |
| **Credits that never expire** **[R5]** | | |
| **Editable fields: description, bullets, images, SEO, tags** **[R4]** | **The product title — a join key, not a content field** **[R4]** | **"Title Optimizer"** — real feature, needs its own safety story first **[R4]** |
| **Both scale targets — the 100-listing batch and the million-SKU catalog** **[R4]** | **Publishing to a page-builder-rendered description** — refused, routed to the free clipboard path **[R4]** | |
| **Volume credit bundles + a monthly usage rebate paid in credits** **[R4]** | **Enterprises on a locked-down corporate stack, and Salesforce-class suites** — out of the ICP by definition **[R4]** | |
| Shopify, WooCommerce, BigCommerce `[01:36]` | **Creating any page on a merchant's site** `[09:21]` | **All A/B** — engine, version marking, and data hand-off alike **[R1]** |
| Style ingestion: URL, upload, platform API `[02:10]` — **all layered on a required store connection [R2]**, authenticated by a **store-associated email [R3]** | **Writing outside the designated field(s)** `[10:01]` | Catalog-wide reporting, top-10 lists, the data-science layer `[22:33]` — needs a year of data to say anything true |
| Single-PDP NL editing in a sandbox `[04:45]` | **Modifying theme or CSS assets** — *"just like a front-end employee couldn't"* **[R1]** | Magento / Adobe Commerce, custom sites `[01:36]` (see [ADR 0001](../../decisions/0001-v1-platform-support.md)) |
| Before/after render in the site's CSS `[06:35]` | **Removing or replacing any media pdpd didn't add — and touching the primary image at all** **[R3]** | **The exact paid KPI list** — post-build-1, by Ry's call: *"I won't know until I experiment"* **[R2]** |
| Asset upload + placement `[07:40]` — **additive only, appended after existing media [R3]** | **Deleting a published version from history** **[R3]** | |
| **Media re-ordering in the carousel — but never the primary slot** **[R3]** | Being the system of record for revenue data `[23:24]` | |
| Preservation judge `[08:43]` — **on every tier, free included [R2]** | **Any anonymous / no-store-connection mode** — the plagiarism gate **[R2]** | |
| Field-scoped publish w/ pre+post read, diff, revert `[12:13]` | **Bulk hand-off in free, in any form** — no CSV, no file export **[R2]** | **Maybe, if cheap:** preview / test-store publishing `[15:03]` — still `[EXPLORING]`, nothing depends on it |
| Version control `[12:37]` — **works in the free tier too** **[R1]**, **verified by public-page re-read [R2]**, **with deletable drafts [R3]** | **A re-offerable trial** — once per account, forever **[R3]** | |
| Metrics & ROI, *"in scope from the beginning"* `[20:24]` — **partial in free, deep in paid [R2]** | | |
| **Bulk actions w/ evidence gate `[16:15]` — in v1** **[R1]**, metered per **PDP published** **[R2]** | | |
| **Free read-only tier w/ copy-to-clipboard** **[R1]** — 5 seats, 1 store, unlimited edits **[R2]** | | |
| **Three paid tiers + a once-only, never-expiring 30-day tier-3 trial** **[R2, R3]** | | |
| **User-set daily/monthly spend caps + a usage & spend dashboard** **[R3]** | | |
| **Cap-breach forecast before a bulk run + credit pre-buy CTA** **[R3]** | | |
| **Auto-saved bulk setups + saveable bulk drafts** **[R3]** | | |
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
| **Q20** | **Handed back to Claude as a recommendation** — *"Is a repo per store a crazy idea? I don't have the experience to answer this."* Answer coming with a written options comparison, then an ADR. |

> **Numbering correction (R4).** This table previously read **"Q5, Q20"** on the row above. That
> was a typo: **Q5 is the editable-field-list question**, not a version-control one, and it had
> never been answered — the miscitation made it *look* resolved for three rounds. It is fixed here,
> and **Q5 is genuinely resolved in R4** (see below). Flagged rather than silently corrected,
> because a question that reads as answered when it isn't is the most expensive kind of error a
> document like this can carry.

### Round 2 — 2026-07-13 — the business model, closed

| Q | Ruling |
|---|---|
| **Q28** | **The paid tier's shape.** Three tiers, month-to-month, no annual: **T1** 5 seats / $0.01 per PDP · **T2** 20 seats / $0.01 · **T3** unlimited seats / **$0.005** + an included monthly credit allotment. Any paid tier pre-buys credits at **25% off**. See [§10](#10-business-model). |
| **Q28 (meter)** | **The unit is one PDP successfully published.** Pre-flight reads, flagged/skipped pages, and spot-checks do not bill. |
| **new** | **The trial is a lever, not a countdown.** Every account starts free; the user pulls a **30-day tier-3 trial** whenever they like, offer never expires, **no card to start**. It waives the *subscription only* — bulk still bills — so **the card is asked for at the moment they run bulk**, with the cost estimated first. ~~Re-offerable free after 6 months.~~ **[REVERSED — R3: the trial is once per account, forever.]** |
| **new** | **Downgrade keeps everything** — versions, originals, paper trails, metrics. They lose the abilities, not the record. |
| **Q4** | **No anonymous mode. A verified store connection is mandatory on every tier** — *"I don't see how we could prevent or high-friction site plagiarism without requiring a login to the store."* **Overrides the transcript at `[15:03]`.** |
| **Q31** | **Free-tier history is verified, not claimed** — pdpd **re-reads the public product page** and confirms its own text landed. |
| **Q32** | **Metrics are free, deliberately partial** — revenue/units/traffic, trailing 30, recently-sold + edited SKUs, **with the % change vs. pre-edit baseline**. Paid adds trailing **90/365**, **conversion**, and ~~full-catalog~~ tracking. **[AMENDED — R8: paid tracks SKUs sold in the trailing 2 years, plus every pdpd-published SKU on any tier — a SKU with no sale in two years and no pdpd publish is not tracked.]** |
| **Q33** | **The clipboard carries what the connected platform's editor accepts**, detected automatically, with matching paste instructions. **And free gets no bulk hand-off of any kind** — no CSV, no file export. |
| **Q34** | **The preservation judge runs on every tier, free included.** A free user breaks their store just as thoroughly, and blames us just as publicly. |
| **deferred** | **The exact paid KPI list** is a **post-build-1** question — *"I won't know until I experiment."* Shape fixed, list open. |

### Round 3 — 2026-07-13 — media safety, drafts, identity, spend

| Q | Ruling |
|---|---|
| **new** | **Media is additive only — the fourth hard constraint.** pdpd may **add** media; it may **never remove or replace media it did not add**. Media pdpd added, pdpd may remove. The **primary image at baseline read is untouchable and unsortable**; the rest of the carousel may be re-ordered. Anything pdpd adds is **appended after all existing media**. → [§4.4a](#44a-media-safety--the-fourth-hard-constraint) |
| **new** | **Drafts.** A user may save an iteration into version history **without publishing it**, and return to it later. **Unpublished drafts are deletable; published versions are permanent.** → [§4.7](#47-version-control) |
| **new** | **Store-email authentication.** The store connection must be made with an **email associated with the official store** — that is what proves permission to read (and, on paid, write). The plagiarism gate is only as strong as the identity behind it. → [§4.1](#41-site--style-ingestion--three-paths) |
| **Q28 (numbers)** | **Placeholder subscription prices, per store per month: T1 $10 · T2 $25 · T3 $150.** Explicitly arbitrary — set so downstream models have something to compute against. **Not a pricing decision.** → [§10.3](#103-paid--three-tiers-month-to-month) |
| **new** | **Spend caps and a usage dashboard, in v1.** User-set **daily and monthly** caps; **today's spend always visible**; a **`Usage` section in settings** with real usage and spend reporting. **Default monthly cap: $50 (T1, T2) · $100 (T3).** → [§10.7](#107-spend-controls--usage-visibility) |
| **reversed** | **The trial is once, never re-offered** — R2's "re-offerable after 6 months" is retired. A recurring free tier-3 window is a discount schedule, not a trial. → [§10.5](#105-the-ladder--free--trial--paid) |
| **Q38** | **A cap breach is predicted, not hit.** pdpd forecasts that a bulk run will exceed the cap, computes the deficit in **credits**, and offers three doors: **pre-buy at 25% off** (the CTA), **run it anyway** (as much as the account allows), or **save as a bulk draft** and go get spend approval. |
| **new** | **Bulk setups auto-save and can be saved as drafts.** A closed browser never destroys one; there is always a **"last bulk action setup."** A draft = exemplar PDP + selected target set + selection rule + timestamp + `draftID` + label/status + cost estimate. → [§4.10](#410-bulk-actions--gated-on-published-evidence) |
| **Q39** | **Media pdpd added stays unless the user asks for it to go** — *"that would be rude!"* A revert does not strip media. **Removal is always its own act, never a side effect.** |
| **Q40** | **Media the merchant deleted by hand is reconciled on the next read.** It shows **greyed out** with **↩ restore** / **✕ confirm removed**. **Doing nothing is safe** — greyed-out media is invisible to every downstream mechanism. **Publishing the page confirms the removal**, and the version committed on-post records it as gone. → [§4.4a](#44a-media-safety--the-fourth-hard-constraint) |
| **new** | **A cap-stopped run hands its remainder back as a bulk draft** — a partial run is a resumable one, with no "paused run" state to invent. |
| **new** | **A spend cap is the user's accident-prevention device, not a pdpd spend limit** — and therefore **must not be modeled as a revenue ceiling.** The financial simulator does not model caps at all, on purpose. |

### Round 4 — 2026-07-14 — the ICP, the fields, scale, rebates, the judge's economics

**The five questions that were blocking the planning docs, all answered.**

| Q | Ruling |
|---|---|
| **Q3** | **The ICP is tech-stack autonomy, not company size.** In: any e-commerce team on a **bespoke, built-as-needed stack**. Out: enterprises with **bureaucratic tool restrictions**, and anyone on **Salesforce or a comparable AI-heavy suite**. *"There are $4B/year e-comm companies running 20 different stores and still doing PDP updates manually"* — **so the qualifying question is whether they can say yes, not how big they are.** → [§3](#3-users--personas) |
| **Q5** | **The v1 editable field list: description, bullets, images, SEO, tags.** **The product title is excluded** — *"too risky, it can break advertising and other site elements that point to product title."* A **"Title Optimizer" is filed for v2.** → [§4.6](#46-publishing--the-hard-constraints) |
| **Q16** | **A page-builder-rendered description is refused, not warned about.** *"If a client uses a page builder but still needs pdpd, the page builder sucks."* Writing the raw field would return success and change nothing on the live page — the worst failure the product can have. They get the **free clipboard path** instead. → [§4.6](#46-publishing--the-hard-constraints) |
| **Q26** | **Both scale targets. No "which one."** The 100-listing batch and the million-SKU catalog are the two ends of one ICP. Commercially, **large catalogs must not be penalized**: bigger credit bundles at deeper discounts, plus a **monthly usage rebate**. → [§9](#9-scale--non-functional-constraints), [§10.3](#103-paid--three-tiers-month-to-month) |
| **new** | **Usage rebates, paid in credits** — 10k credits/mo → **10%** back · 100k → **15%** · 500k → **25%** · 1M+ → **75%**. **Placeholders, to be modeled.** The **75% step is flagged**: it plausibly prices the biggest catalogs below our cost. → [§10.3](#103-paid--three-tiers-month-to-month) |
| **Q37** | **We eat the skipped-page cost. No floor, no minimum, no fee.** *"Yes we eat this cost, and the efficiency of the judge agent needs to be excellent."* **The answer is engineering, not billing** — any skipped-page charge would have billed the user for the safety feature at the moment it protected them. → [§10.4](#104-the-meter--one-pdp-successfully-published) |
| **new** | **The preservation judge is an escalation ladder, not an agent.** **Tier 1 is deterministic and spends no tokens** — table counts, blank destination, length ratios, link counts. *"They are a very basic comparison judge that doesn't analyze content."* A model call happens **only** when tier 1 finds something it can't classify. This is what makes both the skipped-page exposure **and** the million-page run affordable. → [§4.5](#45-the-preservation-judge-pre-publish-integrity-check) |
| **fixed** | **Numbering bug.** R1's table cited *"Q5, Q20"* for the version-control research assignment. **Q5 is the field-list question** and had never been answered — the miscitation made it read as resolved for three rounds. Corrected above. |

### Round 5 — 2026-07-14 — detection, the ROI case, spot-check honesty, credits

**R4's own consequences, closed.**

| Q | Ruling |
|---|---|
| **Q41** | **Page-builder detection is a containment check, and it needs no model.** *"Read the site header, I bet it's there"* — it usually is, and a **signature list** (generator meta tags, builder asset URLs, class prefixes, Shopify `template_suffix` + metafield namespaces, Woo post meta) is the fast path. But the **gate** is builder-agnostic: **does the description field's text actually appear in the rendered page?** If not, something else renders it, and we refuse. **Catches builders we've never heard of, and cannot go out of date.** → [§4.6](#46-publishing--the-hard-constraints) |
| **new** | **One primitive, three jobs.** That containment check *is* the free-tier verification ([Q31](#the-free-read-only-tier--closed-in-r2)) and *is* the tier-1 judge's shape. Build it once, name it, use it for page-builder detection, free-tier paste verification, and silent-publish-failure detection. |
| **Q42** | **Per-store pricing survives the 20-store merchant, and the proof is a payroll comparison.** $3,000/mo of subscription sits against **$38,700/mo of PDP wages**; at 3× throughput the merchant saves **~$22,700/mo**. *"$3,000/month is arguably insignificant if they free up tens or hundreds of hours of human capital."* **We are not competing with another SaaS bill — we are competing with a payroll line.** → [§10.9](#109-the-roi-case--the-arithmetic-that-sells) |
| **new** | **An ROI calculator webpage, for the sales process.** Ry's math becomes a customer-facing GTM asset. → [`tools/roi-calculator/PLAN.md`](../../../tools/roi-calculator/PLAN.md) |
| **Q43** | **The spot-check is a confidence sample, not a QA gate — and does not scale with the batch.** *"We have a judgment safety round, so spot checks are more for optics."* The judge already runs on **100%** of pages; the sample is the **human's window**, and human attention is fixed. Keep it **~25, stratified** (judge near-misses, biggest diffs, highest-revenue SKUs, one per template). **At scale the real instrument is a staged rollout** — publish 1%, stop, let them look. → [§4.10](#410-bulk-actions--gated-on-published-evidence) |
| **Q44** | **Credits never expire.** *"C'mon, you know me by now."* Consistent with downgrade keeping everything. The balance is a **permanent liability**, **breakage is ~zero by policy** (not by assumption), and *"your credits never expire"* goes on the pricing page. → [§10.3](#103-paid--three-tiers-month-to-month) |
| **noted** | **The 75% rebate tier was a deliberate stress test**, not a pricing proposal — Ry breaking his own model on purpose. It stays in the simulator as a **named adversarial scenario**, and the simulator grows a **stress-scenario library** so breaking the model is a feature rather than a favor. |

### Round 6 — 2026-07-14 — the burst and the annuity

| Q | Ruling |
|---|---|
| **Q45** | **The two revenue physics have a name, and it isn't "big vs. small customer" — it's *burst vs. annuity*.** A million-SKU merchant pays **$8,000 in one month** ($3,000 subscription + $5,000 meter) and gets a clean catalog. *"It's not like they'll need to spend that again month after month."* The meter is **remediation** revenue and it **ends**; the subscription is **maintenance** revenue and it persists. → [§10.10](#1010-the-burst-and-the-annuity--how-a-big-catalog-actually-pays) |
| **new** | **The sales argument for a big catalog is not cost avoidance — there is no cost to avoid.** A million listings hand-edited at 15 min each is **250,000 hours, ~$7.5M of labor**. Nobody authorizes that, so **the alternative to pdpd is that it never happens.** $8,000 buys an outcome that was previously unavailable at any price. Confirms the ROI calculator's capacity-gain default. |
| **new** | **The simulator does *not* model the burst, deliberately.** I proposed a cohort usage model; Ry cut it — *"way too complicated for this financial model/simulator… saved for the full operations/CFO financial model tied to the big 3, which is out of scope for pdpd."* The burst is absorbed into a **flat, blended usage rate**. **Simplicity is a feature of that tool and has now been defended twice** (spend caps in R3, cohorts in R6). → [`financial-simulator/PLAN.md`](../../../tools/financial-simulator/PLAN.md#13-round-6-rulings--2026-07-14) |
| **Q43 (extended)** | **Staged-rollout tranches follow the catalog's natural breaks** — tags, collections, URL structure, product type, metafields, **template**. **pdpd defines the buckets; the user only chooses the order they run in** — *"not how a bucket is defined, because that will get messy."* A user-defined bucket is an arbitrary query, and overlapping or empty buckets would make the safety guarantees undefinable. Default order is **rising uncertainty** (the exemplar's own bucket first, the heterogeneous remainder last). **A bucket is also the stratification key for the confidence sample, and it *is* a selection rule** — the same object the bulk draft already stores. **→ v2: user-definable buckets.** → [§4.10](#410-bulk-actions--gated-on-published-evidence) |
| **new** | **Hats.** *"Obviously they'll get some free pdpd.ai hats for all that spend!"* A spend-triggered swag gesture, landing at the exact moment a merchant has written their biggest cheque and is waiting to see if anyone noticed. Go-to-market, not product. |

### Round 7 — 2026-07-15 — the editing loop, the free-tier hand-off, explicit field-mapping, version control, and the retention answer

Ry's inline answers on the [Open-Questions Backlog](https://app.notion.com/p/39ec70e5c7b48110a326eb2c5122021c) Notion task cleared the whole remaining agenda below.

| Q | Ruling |
|---|---|
| **Q7** | **CSS is always obtainable, because the connection is authenticated *as* the store.** A site-authorized account can always read the theme CSS; the **fallback is a direct upload.** No crawl is needed for CSS. → [§4.1](#41-site--style-ingestion--three-paths) |
| **Q8** | **The sitemap agent is retired; a *catalog-dimensions agent* replaces it.** It enumerates the CSS-template variants (Q9) and the taxonomy (**tags, collections, product types, brand/vendor**), and **guesses possible bulk-action buckets** from **URL, tags, and brand** while learning the store — i.e. it *proposes* the buckets a bulk run offers, which the user then only orders. → [§4.2](#42-site-map--catalog-learning) |
| **Q9** | **One CSS is LOADED per PDP-editing session.** Bulk actions must **verify the target's CSS is consistent with the loaded CSS and bucket the mismatches**; pdpd must **detect multiple CSS templates across a catalog** and which CSS elements are relevant to the PDP. → [§4.1](#41-site--style-ingestion--three-paths), [§4.10](#410-bulk-actions--gated-on-published-evidence) |
| **Q10** | **Iterate = overwrite, with an easy undo.** Forking is an explicit user act: **"save this version as a draft."** → [§4.3](#43-single-pdp-editing-in-the-sandbox--the-core-loop) |
| **Q11** | **Up to 10 option drafts.** An 11th prompts the user to discard one (**oldest is the one-click default**); a discarded draft is unrecoverable except (maybe) through undo. **Draft lifetime 30 days; abandoned (unsaved) options 3 days.** → [§4.3](#43-single-pdp-editing-in-the-sandbox--the-core-loop) |
| **Q12** | **Draft media persists as long as its draft (Q11 lifetimes).** Media pdpd **published** to the store lives in a **"Published Assets Library" — store-specific, not account-wide, holding only pdpd-published assets.** Abandoned-session media is dropped. **No video-file uploads; YouTube links are accepted (carousel and/or body) and encouraged.** → [§4.4](#44-asset-upload--placement) |
| **Q35** | **Deferred to testing** — the export-mismatch behavior is *"impossible to guess"* up front, and Q36 replaces the whole free-tier mechanic anyway. |
| **Q36** | **The free tier no longer polls.** On copy, pdpd **greys out the copied option's preview pane** with *"Description copied to clipboard, ready to paste into your admin. Upgrade to a paid subscription to enable publishing from pdpd,"* plus buttons **"Keep working on this option"** and **"I pasted and launched, now check."** The check is what loads version history + ROI metrics; an **un-checked or failed** option **stays a draft** under Q11 logic and **earns no tracking or ROI.** → [§4.9](#49-preview--sandbox-site-publishing), [§10.2](#102-free--forever) |
| **Q14** | **Research the Woo/BigCommerce write-target now** (not at the storefront build). Largely dissolved by Q15 — the user maps the field explicitly, so this is a capability question the [Q3 research doc](../../research/external-source-group-rules-and-field-access.md) already answers. |
| **Q15** | **Never assume a default field.** The user maps each pdpd field to a store field in a **mapping interface** — e.g. pdpd `description` → Shopify `metafield product:pdp_description`, pdpd `SEO description` → Shopify `seo_description`. **No defaults, ever.** → [§4.6](#46-publishing--the-hard-constraints) |
| **Q17 / Canary** | **No canary, no page creation — period.** The judge checks **text, hyperlinks, and media links for inconsistency, not pixel-perfect rendering**, so it needs no rendered canary product. During onboarding pdpd **recommends** (via per-platform help docs) that a user with invisible custom code (e.g. pixels) **duplicate a PDP as a hidden test product** to try pdpd on first — while assuring them pdpd's layered AI checks won't break those invisible things. **The judge runs on the free tier** (already R2). → [§4.5](#45-the-preservation-judge-pre-publish-integrity-check) |
| **Q18** | **Revert re-pushes the chosen stored prior version.** Before the re-push pdpd **reads the public page to capture the diff**, but **does not need to analyze that diff before** the user re-pushes. → [§4.7](#47-version-control) |
| **Q19** | **Discard NL iterations.** Keep only the **pristine original PDP** and **published changes.** → [§4.7](#47-version-control) |
| **Q20** | **GitHub-like semantics over Postgres — *not* a repo per store.** Ratifies the [options doc](../../research/version-control-architecture-options.md)'s recommendation. → **ADR.** |
| **Q22** | **Per-PDP history.** **Bulk runs must be revertable in full**, and **a revert costs no credits.** → [§4.7](#47-version-control) |
| **Q23** | **Carousel is the default** before/after view; side-by-side is an option. → [§4.3](#43-single-pdp-editing-in-the-sandbox--the-core-loop) |
| **Q24** | **Deferred** — reference apps to be discussed in an upcoming transcript, with screenshots. |
| **Q25** | **Metrics/ROI: on for admins, off by default for regular users; an admin can enable it per-user.** → [§4.11](#411-metrics--roi--in-scope-from-day-one) |
| **Q29** | **Deprioritized** — *"not important now."* |
| **Q30** | **Cloud: Azure — DECIDED.** Ry confirmed **Azure** (AWS ruled out; Google carried red tape). Claude runs on **Azure AI Foundry**, with the **Anthropic API from Azure-hosted compute** as the fallback where a model version lags Foundry. → ADR + technical-architecture spec. |
| **Q46** | **Deferred** — measure the 3× multiplier once a working prototype exists. |
| **Q47** | **The retention answer.** The **scheduled external-source auto-update feature is the annuity**, plus pdpd **encouraging never-ending, human-operated media enrichment** — more and updated photos/videos, which raise conversion and never finish. → [§10.10](#1010-the-burst-and-the-annuity--how-a-big-catalog-actually-pays) |

> **R7 (2026-07-15) resolved or deferred every remaining open question in the sub-sections below.**
> Those bullets predate R7 and are kept for the audit trail; where one still reads as "open," its
> ruling is in the Round 7 table above. Resolved or deferred in R7: **Q7, Q8, Q9, Q10, Q11, Q12,
> Q14, Q15, Q17, Q18, Q19, Q20, Q22, Q23, Q24, Q25, Q29, Q30, Q35, Q36, Q46, Q47.** Two small
> follow-ups R7 opened are now **also answered (Ry, 2026-07-15):**
>
> - **Q8-a — the catalog-dimensions agent's scope: resolved.** It enumerates the CSS-template
>   variants (Q9) and the taxonomy (**tags, collections, product types, brand/vendor**), and
>   **guesses possible bulk-action buckets** from **URL, tags, and brand** while learning the store
>   — it *proposes* the bulk buckets the user then orders. → [§4.2](#42-site-map--catalog-learning)
> - **Q30 — cloud: DECIDED — Azure.** Claude runs on **Azure AI Foundry** (and, where a model
>   version lags there, via the **Anthropic API** from Azure-hosted compute). Ry confirmed Azure;
>   AWS is out and Google carried red tape. This graduates into an ADR alongside the
>   technical-architecture spec. → [`spec/02-technical-architecture.md`](../../spec/02-technical-architecture.md)

### Round 8 — 2026-07-16 — the tracked-SKU population

| Q | Ruling |
|---|---|
| **new** | **Which SKUs metrics tracking ingests, exactly — R2's "full catalog" gets a floor.** Free: every SKU with **≥1 sale in the trailing 30 days**. Paid (all tiers): every SKU with **≥1 sale in the trailing 2 years** — a SKU with no sale in two years is **not brought in at all**. **Exception, every tier: any SKU published through pdpd is always tracked**, sold or not — Ry expects a user to iterate on one never-sold **standing test SKU** repeatedly rather than risk a top seller, and those pages are exactly the ones whose baselines must exist. Sharpen the free clause from "edited" to **"published through pdpd"**, consistent with Q36's no-check-no-tracking rule. → [§4.11](#411-metrics--roi--in-scope-from-day-one) |

### Scope & sequencing

- ~~**Q1.** Does the primary/secondary split hold?~~ **[RESOLVED — R1]** Yes, as a dependency
  order.
- ~~**Q2.** Is bulk in the first shippable version?~~ **[RESOLVED — R1]** **Yes, v1.**
- ~~**Q3.** Who is the design target — a solo founder-operator, a 3-person content team, or an
  agency running several stores?~~ **[RESOLVED — R4]** **None of the three — the segment is not a
  size.** The ICP is any e-commerce team running a **bespoke, built-as-needed stack**, from a
  400-SKU operator to a $4B, 20-store merchant. Excluded: enterprises whose corporate stack is
  prescribed, and Salesforce-class suites with heavy AI already inside.
  → [§3](#3-users--personas)
- ~~**Q4.** Is there a "no store connected" mode?~~ **[RESOLVED — R2]** **No.** A verified store
  connection is **mandatory on every tier** — the plagiarism gate. This **overrides `[15:03]`**;
  URL-crawl and CSS-upload survive only as *style* paths on top of a connection. See
  [§4.9](#49-preview--sandbox-site-publishing) and [§6](#6-data-platforms--integrations).
- ~~**Q5.** Are we editing anything besides the description body — title, bullets, images, SEO
  fields — or is the description field the whole beachhead?~~ **[RESOLVED — R4]** **Description,
  bullets, images, SEO, and tags in v1. Not the title** — it is a join key that ad platforms,
  feeds, and widgets match on, and rewriting it can silently detach a product from its ad spend.
  A **"Title Optimizer" is v2.** This is the concrete content of hard constraint #2, and the spec
  must enforce it per platform. → [§4.6](#46-publishing--the-hard-constraints)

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

### The free (read-only) tier — closed in R2

- ~~**Q31.** What does free-mode version history record, when pdpd can't see whether the user
  pasted?~~ **[RESOLVED — R2]** pdpd **re-reads the public product page** and verifies its own
  text landed. Truth, not a self-report — and it gives the free tier's ROI baseline a real `t₀`.
- ~~**Q32.** Does the free tier get metrics?~~ **[RESOLVED — R2]** **Yes, deliberately partial.**
  Revenue / units / traffic, trailing 30, recently-sold + edited SKUs, **including the % change
  vs. pre-edit baseline**. Paid adds trailing 90/365, conversion, and full-catalog tracking.
  **[AMENDED — R8: the tracked population is now explicit — free tracks SKUs sold in the trailing
  30 days, paid tracks SKUs sold in the trailing 2 years, and every pdpd-published SKU is tracked
  on every tier regardless of sales.]**
- ~~**Q33.** HTML or rich text on the clipboard?~~ **[RESOLVED — R2]** **Whatever the connected
  platform's editor accepts** — detected, not asked. Rich text alone would have been
  disqualifying: it cannot carry a script, app block, or liquid tag, and would silently undo the
  preservation judge at the last inch. **Also: no bulk hand-off in free at all** — no CSV, no
  file export.
- ~~**Q34.** Does free run the preservation judge?~~ **[RESOLVED — R2]** **Yes — every tier.** In
  free it warns rather than gates, since there is no publish to block.

**Still open on the free tier:**

- **Q35.** The public-page re-read can find that the page changed but **doesn't match** what we
  exported (they edited further; the theme mangled the paste). Ruled as a first-class event, not
  an error — but **what does pdpd do with it?** Surface it, and offer what? *(Cheap to design now;
  expensive to retrofit into the version model later.)*
- **Q36.** How long does pdpd keep polling a public page for an export that never appears, before
  the version simply stays `exported` forever? A free user who copies and walks away should not
  cost us a poll a day for a year.

### Publishing & safety

- ~~**Q13.** Reconcile "read access only" with pushing changes.~~ **[RESOLVED — R1]** Two tiers:
  read-only free, write behind a second explicit authorization. See [§6](#6-data-platforms--integrations).
- **Q14.** For **WooCommerce** and **BigCommerce**, what is the equivalent of Shopify's
  description field / metafield? You flagged not knowing `[10:01]`. Is answering this a research
  task for me, or does it wait for the test-storefront build?
- **Q15.** Who decides which field we write — does the **user point us at it** every time, or do
  we detect a default and let them override?
- ~~**Q16.** If the user's theme renders the description through a **page builder or custom
  block** rather than the raw field, do we refuse to publish, or write anyway and warn?~~
  **[RESOLVED — R4]** **Refuse.** Writing the raw field would succeed and change nothing the
  shopper sees — a publish that reports success and does nothing, which is the one failure this
  product cannot survive. Page-builder stores get the **free copy-to-clipboard path**, where the
  builder is the paste target. *"If a client uses a page builder but still needs pdpd, the page
  builder sucks."* → [§4.6](#46-publishing--the-hard-constraints)
- ~~**Q41.** **How do we detect a page-builder-rendered description reliably?**~~ **[RESOLVED — R5]**
  **A containment check, with a signature list as the fast path.** Ask whether the description
  field's text actually appears in the rendered page; if it doesn't, something else is rendering it.
  **Builder-agnostic, no model call, cannot go stale.** Signatures (generator tags, asset URLs, class
  prefixes, Shopify `template_suffix`, Woo post meta) exist to *name* the builder for a better error
  message, never to gate. **Still needs real stores** to tune the match threshold, and to keep
  *"we can't verify this page"* (headless) distinct from *"you have a page builder."*
  → [§4.6](#46-publishing--the-hard-constraints)
- **Q17.** What does the **preservation judge** actually protect? ***[ASSIGNED TO CLAUDE — R1]***
  — *"you research this question on your own, and think like a customer who is afraid of breaking
  3rd party code on their PDP."* Research in flight across all three platforms plus the
  engineering technique; the deliverable is a concrete, itemized checklist (with a detection
  method per item) landing in [`../../research/`](../../research/), not an adjective. This is the
  R&D flagged at `[09:06]`.
- **Q18.** What is **revert**, operationally? Re-push the stored prior version to the field — or
  something stronger? And what happens if the merchant edited the page in their platform *after*
  our push, so our stored "before" is stale?
- ~~**Q39.** On a revert, does media pdpd added come out or stay?~~ **[RESOLVED — R3]** **It
  stays.** *"We're not going to remove media from the user's site unless they prompt us to, that
  would be rude!"* Removal is always its own act, never a side effect of another one — a revert of
  the description reverts the description. → [§4.4a](#44a-media-safety--the-fourth-hard-constraint)
- ~~**Q40.** What happens when the merchant deletes pdpd-added media by hand?~~ **[RESOLVED — R3]**
  **Detected on the next read, and reconciled in the UI, never in the background.** The missing
  media appears **greyed out** with **↩ restore to page** and **✕ confirm removed**; **doing nothing
  is safe** (greyed-out media is invisible to the render, the diff, and the judge); and **publishing
  the page confirms the removal** for that page, which is what the on-post version commit records.
  → [§4.4a](#44a-media-safety--the-fourth-hard-constraint)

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

- ~~**Q26.** [`CLAUDE.md`](../../../CLAUDE.md) says *"catalogs of up to millions"*; this recording's
  numbers are 100-listing batches and 10,000 SKUs/year. Which is the design target for v1?~~
  **[RESOLVED — R4]** **Both — they are the two ends of one ICP, not a contradiction.** The large
  catalog is protected commercially by **volume credit bundles and usage rebates**, and technically
  by the **heuristics-first judge**. Scale is a **requirement on the v1 design, not a v1
  deliverable**: the seams must exist and nothing may be O(catalog) in a way that only surfaces at
  a million. → [§9](#9-scale--non-functional-constraints)
- ~~**Q43.** **The spot-check rule does not survive scale.**~~ **[RESOLVED — R5]** **It was never the
  safety net, so it doesn't need to scale.** The judge runs on 100% of pages; the spot-check is the
  human's window, and human attention doesn't grow with the batch. Keep it **~25 and stratified**,
  and use **staged rollout** (publish 1%, stop, let them look) as the scale instrument — attention
  spent *before* the remaining pages are written is worth more than any post-hoc sample.
  → [§4.10](#410-bulk-actions--gated-on-published-evidence)
- ~~**Q27.** Which certification, and which cloud?~~ **[RESOLVED — R1]** Anthropic's CCA-F. No
  cloud implication. See [§9](#9-scale--non-functional-constraints).

### Tech & stack

- **Q30.** **Which cloud?** Now an open, unconstrained v1 architecture decision (it was never the
  cert's to make). I'll bring a recommendation rather than ask you cold — but tell me if you have
  a preference or an existing account/credit situation that should weigh in.

### Business model

- ~~**Q28.** The paid tier's **shape**?~~ **[RESOLVED — R2]** **Flat per store, seat-banded, plus
  a usage meter on bulk.** Three tiers; the unit is **one PDP successfully published**. Full
  structure in [§10](#10-business-model). *(The **numbers** are now
  [`planning/05-pricing-and-packaging.md`](../../planning/05-pricing-and-packaging.md)'s job, not
  this document's.)*
- ~~**Q37.** **A floor for the skipped-page exposure.**~~ **[RESOLVED — R4]** **There is no floor.
  We absorb it.** The exposure is an **efficiency problem, not a billing problem**: the judge's
  tier-1 pass is deterministic and token-free, so a page we refuse costs a regex, not a completion.
  A skipped-page fee would have billed the user for the safety feature at the exact moment it
  protected them. **"Excellent judge efficiency" is now a non-functional requirement with a number
  attached.** → [§10.4](#104-the-meter--one-pdp-successfully-published)
- ~~**Q42.** **Does flat per-store pricing survive twenty stores under one roof?**~~
  **[RESOLVED — R5]** **Yes — because the comparison isn't to another SaaS bill, it's to a payroll
  line.** $3,000/mo of subscription against **$38,700/mo of PDP wages**, saving ~**$22,700/mo** at
  3× throughput. **pdpd's price is 13% of the value it releases.** The arithmetic becomes an **ROI
  calculator** for sales. → [§10.9](#109-the-roi-case--the-arithmetic-that-sells)
- ~~**Q44.** **Do rebate credits expire?**~~ **[RESOLVED — R5]** **Never.** Consistent with downgrade
  keeping everything. Breakage is **~zero by policy**, and the model must say so.
- ~~**Q45.** **The ICP contains two different revenue physics.**~~ **[RESOLVED — R6]** They are
  **burst** (remediation, paid by the meter, and it *ends*) and **annuity** (maintenance, paid by the
  subscription, and it persists). The whale's $5,000 meter month is **not recurring** — the month
  after, their catalog is already correct. → [§10.10](#1010-the-burst-and-the-annuity--how-a-big-catalog-actually-pays)
- **Q47.** **The month after a merchant's catalog is perfect, why do they keep paying?** `[NEW — R6]`
  The burst is the best acquisition event pdpd has, and it is also the moment the metered revenue
  ends. The answer has to be the **annuity half of the product** — ROI metrics that keep proving the
  edit worked, version control as the system of record, the new SKUs that arrive every week, and
  (v2) A/B. **If pdpd is experienced as a one-time cleanup service, they churn the month after the
  burst.** This is now the single biggest retention question in the business, and it is a
  **product** question, not a pricing one.
- **Q46.** **The 3× productivity multiplier is invented, and the entire ROI case rests on it.**
  `[NEW — R5]` It is the calculator's headline slider and our central sales claim. pdpd's own
  telemetry (hours-in-tool vs. pages published, [§4.11](#411-metrics--roi--in-scope-from-day-one))
  **can measure it** — build that loop deliberately, and the guess becomes an observation.
- ~~**Q38.** What happens to a bulk run that hits its own spend cap mid-flight?~~ **[RESOLVED —
  R3]** **The question was wrong: it never gets there.** pdpd **predicts** the breach before the
  run and offers three doors — **pre-buy the deficit in credits at 25% off** (the CTA), **run it
  anyway** (does as much as the account allows), or **save it as a bulk draft** and go get
  permission for the spend. → [§10.7](#107-spend-controls--usage-visibility)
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
