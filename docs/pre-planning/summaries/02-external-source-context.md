# 02 — External Source Context

| | |
|---|---|
| **Source transcripts** | [`../transcripts/02-external-source-context.md`](../transcripts/02-external-source-context.md) |
| **Recorded** | 2026-07-14 |
| **Summarized** | 2026-07-14 |
| **Status** | **draft** → under review → settled |

> **Not settled.** Nothing in [`planning/`](../../planning/), [`spec/`](../../spec/), or
> [`design/`](../../design/) may be written from this document until its status reads
> `settled`. This is a **first-pass draft of a brand-new feature** — Ry's own framing at
> `[00:00]` is *"a feature that's not yet in the planning document."* [§13](#13-open-questions--contradictions)
> is the agenda for the editing conversation that turns it into an authoritative input.
>
> One thing in here Ry **explicitly handed to Claude as research**, in his own words —
> *"somehow, which I don't know, and I need Claude's help researching"* `[08:01]`: **how a
> source linked on one PDP gets applied across a whole group of pages.** That is [Q3](#13-open-questions--contradictions),
> the central unresolved design question of the feature.
>
> This feature layers on top of the core product described in
> [`01-vision-and-core-concept.md`](01-vision-and-core-concept.md); cross-references to that
> document use its section numbers (e.g. [§4.10 there](01-vision-and-core-concept.md#410-bulk-actions--gated-on-published-evidence)).

## Conviction key

- **[DECIDED]** — Ry stated it as a settled call.
- **[LEANING]** — a clear preference, but still open to argument.
- **[EXPLORING]** — thinking out loud; no commitment.
- **[UNCLEAR]** — said, but ambiguous or contradicted elsewhere. Needs a ruling.

Citations are timestamps into the transcript, e.g. `[04:31]`.

---

## 1. The idea in one paragraph

**External source context** lets a user, while working a single PDP, connect **one or two
internet URLs that carry authoritative catalog data for that product** — typically a
manufacturer's website and/or a manufacturer-hosted (or self-hosted) catalog PDF. pdpd's AI
then asks **what data from those sources the user wants related to the PDP** — part numbers,
inclusions/exclusions and fit ("this fits / this doesn't fit"), and metadata present in the
manufacturer catalog but missing from the PDP (specs, dimensions, bullet/table data). With the
sources connected, the user can simply prompt *"flesh out my description with all of the
manufacturer's details."* `[00:00]` `[02:01]` `[02:34]` `[04:31]` That is the **live, real-time**
half of the feature. The **other half — where Ry says it "gets really tasty"** — is turning that
link into a **scheduled watch**: pdpd's agent re-checks the source on a cadence (monthly,
quarterly, whatever), and when it detects a change it **drafts the updated page and notifies the
account**, leaving the human to approve the diff and publish (singly or in bulk). `[04:31]`
`[05:04]` `[06:00]` The headline use case is **part-number supersession** in technical
e-commerce — automotive, electronics, music/audio — where a manufacturer discontinues a part
and pdpd swaps in the new number while preserving the old one under a *"previous part numbers"*
line. `[06:31]` `[07:00]`

This is a **paid-only, subscription add-on feature** — **$10 per seat**, bundled into tier 3.
`[00:00]` `[10:30]`

## 2. Problem & who has it

- **Product data drifts, and merchants find out late.** Manufacturers supersede and discontinue
  parts constantly — *"superseding and discontinuation is a huge part… of the game"* — and a
  merchant's PDPs silently fall out of date until someone notices. **[DECIDED]** `[07:00]`
- **The busywork is copying the manufacturer's own data onto your page.** Specs, dimensions,
  fit/compatibility, part numbers already exist authoritatively on the manufacturer's site or
  catalog PDF; today a human re-keys them onto each PDP by hand. **[DECIDED]** `[03:01]` `[03:30]`
- **A new store standing up whole brands has this at maximum volume.** A store launching new
  brands has to fill out every PDP to its own spec, and the source of truth is the brand's own
  site — doing it *"flat file"* or *"Gen AI one by one"* is the status quo pain. **[DECIDED]**
  `[07:30]`

Who feels it: technical / catalog-heavy e-commerce operators — **automotive, electronics,
music-audio, and the outdoors/adventure market** (the last one for tested-product caveats, not
part numbers). `[03:30]` `[04:00]`

## 3. Users & personas

Same operators as the core product ([§3 there](01-vision-and-core-concept.md#3-users--personas)),
narrowed to those whose catalogs are **tied to an external manufacturer source**:

| Who | Why this feature is for them |
|---|---|
| **Technical-catalog merchants** (automotive, electronics, music/audio) | Live and die by **part numbers, fit, and supersession**; the manufacturer site is the authority. `[03:30]` `[07:00]` |
| **New stores launching brands** | Need to **populate many PDPs from a brand's site fast**, then keep them current. `[07:30]` |
| **Outdoors / adventure retailers** | Manufacturers add **tested-product caveats and special details** they want reflected in the description. `[04:00]` |
| **Stable-catalog merchants** (the upload-catalog segment) | Rarely change their catalog and treat **an uploaded file as their source of truth** — Ry doesn't want to exclude them, but is leaning away from serving them. **[UNCLEAR]** `[01:34]` `[02:01]` |

## 4. Capabilities & features

### 4.1 Connect external sources to a PDP — **[DECIDED]**
While working a given PDP, the user connects **one or two URLs** where catalog data for that
product lives. `[00:00]` `[00:31]` Named source types:
- A **manufacturer's website**. `[00:31]`
- A **catalog PDF** — hosted by the manufacturer, **or hosted by the user on their own back end**.
  `[01:04]`

The user also **tells pdpd which of the connected sources is the manufacturer** (the
authoritative one). `[04:31]`

### 4.2 Upload-catalog as a source — **[LEANING no, EXPLORING]**
Ry is *considering* letting users upload a catalog file, but leans against it — *"I kind of
want to keep it all on the internet… uploading some catalog is a thing of the past."* He
records it anyway because **upload is very user-friendly for the large segment whose catalogs
rarely change and who treat the file as a source of truth**, and he *"doesn't want to exclude
them."* `[01:34]` `[02:01]` **Unresolved — see [Q1](#13-open-questions--contradictions).**

### 4.3 AI-guided relationship mapping — **[DECIDED]**
Once sources are connected, **pdpd's AI asks what data from those sources the user wants related
to the PDP.** `[02:01]` `[02:34]` The **suggested relationships** are:
- **Part number** `[02:34]`
- **Inclusions / exclusions and fit** — *"this fits / this doesn't fit"*, called out as common
  in technical e-commerce. `[02:34]`
- **Metadata present on the manufacturer catalog but missing from the PDP** — specifications,
  dimensions, and other data that *"would be contained in bullets or a table."* `[03:01]`

Design intent: the user **adds one or two fields at a time**, not a wholesale re-import.
**[LEANING]** `[03:30]`

### 4.4 Live "flesh out from the manufacturer" prompt — **[DECIDED]**
With sources mapped, the user can prompt in plain language — *"flesh out my description with all
of the manufacturer's details"* — and pdpd pulls from the designated manufacturer source. This
is the **live, real-time** function of the feature. `[04:31]`

### 4.5 Scheduled source watch — **[DECIDED]** (the "really tasty" half)
The user can turn a source link into a **scheduled update**. `[04:31]` `[05:04]`
- **Cadence is user-chosen** — *"every month… or every three months, or whatever cadence they
  want."* `[05:04]` (Preset vs. free-form is [Q4](#13-open-questions--contradictions).)
- The agent **runs on schedule; if it detects an update**, it **creates a draft of the updated
  page** and **notifies the account**. `[05:36]` `[06:00]`
- The human then **reviews and approves the diff**, and **publishes it themselves — singly, or
  in bulk after bulk-approving.** `[06:00]` This reuses the core product's draft/approve/version
  machinery ([§4.7](01-vision-and-core-concept.md#47-version-control),
  [§4.10](01-vision-and-core-concept.md#410-bulk-actions--gated-on-published-evidence) there).

### 4.6 Part-number supersession — the flagship mechanic — **[DECIDED]**
The most relatable use case, and the one Ry specced concretely: `[06:31]` `[07:00]`
- A manufacturer **supersedes/updates dozens of part numbers in a single quarter**; pdpd's
  scheduled watch detects them, so **many pages surface at once.** `[06:00]` `[06:31]`
- The merchant sees **two notifications** — one from the manufacturer that things changed, then
  one **from pdpd** that the changes are *"detected and ready to push."* `[06:31]`
- **Usually only the part number changes; everything else stays.** `[06:31]` pdpd's edit is
  therefore surgical: **add a *"previous part numbers"* line in the description body listing the
  old number, and replace the part number wherever it appears with the newly detected one.**
  `[06:31]` `[07:00]`
- This is **add-not-destroy** by construction — it preserves the old value rather than erasing
  it, consistent with the core product's media/content-preservation stance
  ([§4.4a there](01-vision-and-core-concept.md#44a-media-safety--the-fourth-hard-constraint)).

### 4.7 Apply a source to a group of pages (bulk source-linking) — **[EXPLORING / research]**
After linking a source to **one** PDP, Ry wants it **easy to apply that link to a whole group of
pages it applies to.** Worked example: sell Yamaha, link one PDP to `Yamaha.com`, then *"I now
want the part number on all Yamaha traced."* `[08:01]` `[08:30]`
- He frames it as **a bulk action to apply a source to other listings**, with candidate
  selectors: **by brand, by URL contents, or by title contents.** `[08:30]`
- A **judge then runs to confirm the source is actually relevant to each page.** `[09:00]`
  (Same judge pattern as the core product's relevance/preservation judge.)
- **Ry does not know the mechanism and explicitly asked Claude to research it** — *"somehow,
  which I don't know, and I need Claude's help researching."* `[08:01]` This is
  [Q3](#13-open-questions--contradictions).

## 5. User flows

**Flow A — connect & flesh out (live).**
1. User is working a PDP. → 2. Connects one or two source URLs (manufacturer site, catalog PDF).
`[00:31]` `[01:04]` → 3. Tells pdpd which source is the manufacturer. `[04:31]` → 4. pdpd's AI
asks which relationships to pull (part number, fit, missing spec/dimension metadata). `[02:34]`
`[03:01]` → 5. User prompts *"flesh out my description with the manufacturer's details."* → 6.
pdpd drafts; user reviews/publishes through the normal loop. `[04:31]`

**Flow B — schedule a watch (supersession).**
1. From a linked source, user sets a cadence (e.g. quarterly). `[05:04]` → 2. Agent runs on
schedule. `[05:36]` → 3. On a detected change, pdpd **drafts** the update and **notifies** the
account. `[05:36]` `[06:00]` → 4. If a supersession, pdpd adds a *"previous part numbers"* line
and swaps the number. `[06:31]` → 5. User approves the diff and publishes — one page, or
**bulk-approve** across the batch the manufacturer changed. `[06:00]`

**Flow C — new-store brand rollout.**
1. Store adds a brand's site as a source on one PDP. `[07:30]` → 2. Teaches pdpd the
relationship on that one page. `[07:30]` → 3. **Applies the source to the rest of the brand's
listings** (by brand / URL / title), judge-verified. `[08:01]` `[08:30]` `[09:00]` *(Mechanism
unresolved — [Q3](#13-open-questions--contradictions).)*

## 6. Data, platforms & integrations

- **Inbound sources:** manufacturer websites (scraped/read) and catalog PDFs (manufacturer- or
  self-hosted). `[00:31]` `[01:04]` PDF ingestion and web reading are both required. Feasibility
  and terms-of-service for scraping manufacturer sites are unaddressed — [Q6](#13-open-questions--contradictions).
- **Write target:** the PDP **description body** (the *"previous part numbers"* line and the
  in-body part-number replacement), through the same field-scoped publishing the core product
  already constrains ([§4.6 there](01-vision-and-core-concept.md#46-publishing--the-hard-constraints)).
  `[06:31]` `[07:00]`
- **Notifications:** an account-level notification channel is required (*"notify that account"*)
  — in-app and/or email is unspecified ([Q5](#13-open-questions--contradictions)). `[05:36]`
  `[06:31]`

## 7. AI behavior & guardrails

- **The agent proposes; the human disposes.** A scheduled detection **never auto-publishes** —
  it **drafts and notifies**, and a human approves the diff before anything goes live. **[DECIDED]**
  `[06:00]`
- **Supersession edits are minimal and preservative** — add the old number under *"previous part
  numbers,"* swap the new one in place; *"everything else is staying the same."* **[DECIDED]**
  `[06:31]`
- **Relevance is judge-gated on bulk source application** — a judge confirms a source actually
  applies to each page before the link is accepted. **[DECIDED (as intent)]** `[09:00]`
- Open: what the judge does when it's **unsure** a source applies (skip / flag / ask) — not
  specified.

## 8. Design & UX cues

- **Two-notification story** the user should recognize: manufacturer says "we changed things,"
  then pdpd says "detected and ready to push." The UI should make pdpd's notification legible
  against the manufacturer's. `[06:31]`
- **Bulk-approve surface** for a quarter's worth of supersessions arriving together — a batch a
  human can clear efficiently, not dozens of one-off diffs. `[06:00]` `[06:31]`
- **"One or two fields at a time"** framing implies a **light, additive mapping UI**, not a
  full field-mapping importer. `[03:30]`

## 9. Scale & non-functional constraints

- **Bursty detection volume:** a single manufacturer can change **dozens of part numbers in one
  quarter**, so a scheduled run can surface many drafts at once — the review/approve path must
  absorb a burst. `[06:00]` `[06:31]`
- **Source count per PDP:** **one or two** URLs (not open-ended). `[00:31]`
- **Cadence range:** monthly to quarterly named; *"whatever cadence they want"* implies a
  configurable scheduler. `[05:04]`

## 10. Business model

- **Paid-only feature.** *"This is for paid subscriptions only."* **[DECIDED]** `[00:00]`
- **Priced as a subscription add-on, not usage-based.** Ry explicitly rejects per-use: it's
  *"hard to defend"* and *"messy bookkeeping,"* and the user **already pays per post** when they
  publish a detected change, so charging for the agent's checks would be **charging for something
  they might not use.** **[DECIDED]** `[09:00]` `[09:33]` `[10:01]`
- **Price: $10 per seat**, as an add-on for the *"internet context feature."* **[DECIDED]**
  `[10:30]`
- **Included free in tier 3** — *"which justifies that higher price for tier 3 even more."*
  **[DECIDED]** `[10:30]`
- **Do not charge for the agent checking** — only the resulting publish carries cost, via the
  existing per-PDP meter. **[DECIDED]** `[09:00]` `[10:01]`

> ⚠️ **Unit clash with the core pricing model.** Summary 01 prices the product **per store, with
> seats *banded* inside each store** (T1 ≤5 seats, T2 ≤20, T3 unlimited — seats are not charged
> individually; base is **$10 / $25 / $150 per store/mo**,
> [§10.3 there](01-vision-and-core-concept.md#103-paid--three-tiers-month-to-month)). This add-on
> is quoted **per *seat*** — a different unit. On T1 (up to 5 seats) a per-seat add-on is **up to
> $50/store, 5× the $10 base subscription.** This needs an explicit reconciliation —
> [Q2](#13-open-questions--contradictions).

## 11. Competitive positioning

- Ry positions this against the **status-quo alternatives for populating/maintaining catalog
  data**: **flat-file systems** and **"Gen AI one by one."** `[07:30]` The differentiator is a
  **connected, judge-verified, scheduled** relationship to the manufacturer's own source of
  truth rather than a one-shot generate or a manual import.
- No named competitor products in this transcript.

## 12. Scope calls

| In v1 (this feature) | Deliberately out / leaning out | Later / maybe |
|---|---|---|
| Connect 1–2 source URLs to a PDP (mfr site + catalog PDF) `[00:31]` `[01:04]` | **Upload-catalog file as a source** — leaning out, *"thing of the past"* `[01:34]` | Serving the stable-catalog / upload segment `[02:01]` |
| AI relationship mapping (part number, fit, missing metadata) `[02:34]` `[03:01]` | Charging per agent-check `[09:00]` | |
| Live "flesh out from manufacturer" prompt `[04:31]` | Usage-based pricing for the feature `[10:01]` | |
| Scheduled watch → draft + notify → human approve `[05:04]` `[06:00]` | | |
| Part-number supersession mechanic `[06:31]` `[07:00]` | | |
| $10/seat add-on, free in tier 3 `[10:30]` | | |
| **Bulk apply-a-source to a group** — intended, but **mechanism unresolved / research** `[08:01]` | | |

## 13. Open questions & contradictions

*The agenda for the editing conversation. Each should be answerable by Ry in roughly a sentence.*

- **Q1 — Upload-catalog: in or out?** Leaning out (*"thing of the past"*) but noted as valuable
  for the stable-catalog segment he *"doesn't want to exclude."* Ship it, punt it, or design the
  feature so a future upload path drops in? `[01:34]` `[02:01]`
- **Q2 — Per-seat add-on vs. per-store base.** The core model is per-store with banded seats;
  this add-on is per-seat. Is it truly **$10 × each seat** (up to $50 on a 5-seat T1 store), or
  did Ry mean **per store**? And since T3 has unlimited seats, per-seat is undefined there
  anyway — is that *why* it's bundled into T3? `[10:30]` (vs.
  [§10.3 in 01](01-vision-and-core-concept.md#103-paid--three-tiers-month-to-month))
- **Q3 — How does a source linked on one PDP get applied to a group?** *Ry's explicit research
  ask.* Candidate selectors named: **by brand / by URL contents / by title contents**, with a
  **judge** verifying per-page relevance. What actually stores the "source→group" relationship,
  how are the pages selected and re-selected as the catalog grows, and does bulk source-linking
  have to pass the core product's **published-evidence gate** before it can fan out? `[08:01]`
  `[08:30]` `[09:00]`
- **Q4 — Cadence: presets or free-form?** Monthly/quarterly were named, plus *"whatever cadence
  they want."* Fixed options (weekly/monthly/quarterly) or an arbitrary scheduler? `[05:04]`
- **Q5 — Notification channel.** *"Notify that account"* — in-app, email, both? And is there a
  digest for a burst of dozens of supersessions vs. one-per-change? `[05:36]` `[06:31]`
- **Q6 — Source ingestion feasibility & legality.** Reading manufacturer sites (scraping) and
  parsing catalog PDFs — reliability across arbitrary sites, and terms-of-service exposure for
  automated scraping. Likely a research task alongside Q3. `[00:31]` `[01:04]`
- **Q7 — Judge-uncertain behavior.** When the relevance judge can't confirm a source applies to
  a page, does pdpd skip, flag for the user, or ask? `[09:00]`
- **Q8 — Does the supersession draft still consume the per-PDP publish meter?** Ry says users
  *"pay per post anyway"* — so an approved supersession publish meters like any other publish.
  Confirm there's no double-charge and no charge on the detection itself. `[09:00]` `[10:01]`

## 14. Notable verbatim

> *"But where it gets really tasty is they can make that a scheduled update."* `[04:31]`

> *"Somewhere in the description body, previous part numbers, and list the old part number, and
> then fill the part number wherever it exists with the new one it detects."* `[06:31]` `[07:00]`
> — the whole supersession mechanic in one sentence.

> *"Somehow, which I don't know, and I need Claude's help researching."* `[08:01]` — the bulk
> source-application problem, handed off explicitly.

> *"I don't want them to pay for something they don't use… but per-use, it's hard to defend and
> it's messy bookkeeping."* `[10:01]` — the case against usage-based pricing, in his words.

## 15. Parked ideas

- **Self-hosted catalog PDFs as a source** — Ry allows a catalog PDF *"hosted by the user on
  their own back end in their company"* `[01:04]`, which is a soft on-ramp for the very
  upload-catalog segment he's otherwise leaning away from (Q1). Worth noting the two are related:
  a self-hosted PDF URL is functionally "upload" without the upload.
- **Outdoors/adventure "tested-product caveats"** `[04:00]` — a distinct use case from part
  numbers (qualitative field notes a manufacturer wants added), and a candidate for its own
  relationship type beyond part-number/fit/spec.
