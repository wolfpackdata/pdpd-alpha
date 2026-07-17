# Key Flows

> **Status:** **written** — v1.0.0 design batch, 2026-07-16. Carries the two deliverables
> the F1 ruling routed here: **the bulk-queue proposal** (§C — Shopify Plus bulk-actions as
> the mirror, per the §7 delegation in summary 05) and **the Version Manager design**
> (§D — from summary 05 §4). Proposals under delegations are marked.
> **Built from:** summaries [01](../pre-planning/summaries/01-vision-and-core-concept.md) /
> [02](../pre-planning/summaries/02-external-source-context.md) /
> [03](../pre-planning/summaries/03-mobile-build-1-scope.md) /
> [04](../pre-planning/summaries/04-store-context-memory.md) /
> [05](../pre-planning/summaries/05-design-direction-rulings.md) /
> [06](../pre-planning/summaries/06-build1-gating-rulings.md) · the
> [sketches](references/sketches/README.md) · behaviors per
> [spec 01](../spec/01-functional-specification.md).

## Purpose

The screens, in order, for the journeys that matter. A flow is not done until its failure
and empty states are drawn. Copy shown here is register-setting, not final.

---

## A — Connect a store & first ingest (the onboarding wizard)

**Ruled shape (summary 05 §6):** a **blocking wizard** — the app does nothing without an
authorized connection; very basic steps; navy-dark; leave nothing to assumption.

1. **Welcome / why connect.** Preemptively answers *"why do I need to connect my store?"* —
   the plagiarism gate ("we only work on stores you can prove are yours"), **read-only
   until your first publish**, and why reporting access ("SKU-level trends and the ROI of
   every change you publish — data is power!"). Recommends starting on free.
2. **Pick platform** (Shopify · BigCommerce). Shopify may require installing the app —
   framed as the normal, preferable path.
3. **Authorize (read).** Platform OAuth; the store-email identity check.
   *Failure:* denied → back with the reason; unaffiliated email → "that login isn't
   associated with this store" (no partial connection stored).
4. **Connection proof.** *"Here's a best seller PDP to show you we're connected"* — the
   90-day #1 by revenue; on thinner reporting, by units, else a catalog signal (F2), with
   copy honest about which it used.
5. **Learning your store.** The catalog-dimensions pass runs as a visible background job
   (progress + "you can start as soon as the first pages are in"). Includes the **Title
   mapping** step (which field is your title — it may be a metafield; no default).
6. **Invisible-code recommendation.** For merchants whose PDPs carry pixels/app blocks: the
   per-platform help doc suggesting they duplicate a product as a hidden test page to try
   pdpd on first (their act, never pdpd's), with the assurance about the layered checks.
7. **Land in the Editor** — empty state: an omnibox invitation (*"paste any product's URL
   from your site"*).

*Loading:* each step's wait states show what pdpd is reading, never a bare spinner.
*Empty:* a catalog with zero products lands in the Editor with honest copy and the wizard
re-entry point.

## B — Ask, review, publish (the core loop)

1. **Load:** URL paste → straight-to-load. Preview = the live page, exactly-as-live. If a
   non-blank store-user context exists, the **dismissible reminder hover** shows at session
   start (ruled 2026-07-17 — see §F3 for the exact copy).
2. **Prompt (Petey):** the user asks; the WIP PDP replaces the preview; the carousel offers
   WIP ↔ live published. Each turn overwrites (undo available); *save as draft PDP* forks.
3. **Compare:** carousel default; side-by-side toggle (fixed aspect, linked scroll). A
   typed *"show me a diff"* yields the text diff card in chat.
4. **Judge & approve:** on *publish*, the safety check runs; findings arrive as a chat
   card. Pass → the approval step states exactly which mapped fields will be written.
   Hard fail → the **Preservation Report** card (business consequence first, grouped by
   cause, Fix automatically / Edit / Skip).
5. **Publish forks by tier:**
   - **Paid:** first time → the second write authorization (its own OAuth moment, framed as
     the deliberate act it is). Then push → read-back → *"Published. Your page carries
     everything it did before, plus your changes."* → SEO offer.
   - **Free:** judge findings as a warning → copy-to-clipboard (platform-correct format +
     paste instructions) → the preview **greys out** with *keep working* / **"I pasted and
     launched, now check"** → check pass = version marked published, metrics begin; fail or
     never-checked = stays a draft PDP, said plainly.
6. **Failure states:** page-builder detection → the refusal naming the builder if known,
   with the clipboard path offered; headless → *"we can't verify this page"* (different
   words, ruled distinction); live-page-changed → the mismatch event (show both, reality
   default); model failure → two-register copy (*"Your live site is untouched — that
   request didn't complete."*).

## C — Bulk (with the bulk-queue proposal)

**[PROPOSED — the F1/§7 delegation.** Mirror: **Shopify Plus's native bulk-actions
interface**, from public docs — a full-width operational grid with a persistent progress/
status header, filter chips, and per-row state — carried onto pdpd's locked metrics-page
look: the same dense sortable table grammar, navy-dark, Δ-style state chips.**]**

**The Bulk page has two zones:**

- **Saved bulk actions** (top): the always-present *last bulk action setup* (autosave) plus
  named saved bulk actions — each row: label · selection rule summary · target count
  (re-resolved, so a stale count shows its re-check) · cost estimate (stale estimates
  visibly stale) · *Open* / *Run* / *Delete*.
- **Runs** (the queue): one row per run — state chip (**pending evidence → approved →
  running → paused between buckets → stopped at cap → done**) · progress (published /
  skipped / failed) · spend so far · *Open*.

**The run flow:**

1. **Set up:** pick the target (catalog / collection / URL pattern / title pattern); the
   setup autosaves as it's built. The grid previews the resolved set with identity columns
   (metrics-table grammar).
2. **Evidence gate:** the run sits *pending evidence* with instructions: publish one
   representative PDP live (flow B), check it by hand, then supply it (pick in pdpd or
   paste its URL) and approve — *"I approve this, it looks good."*
3. **Buckets:** pdpd presents its derived buckets (collections / tags / URL / type /
   template) as an **ordered list of cards** — name in the merchant's vocabulary, count,
   sample thumbnails; **drag to reorder; never editable** (define-vs-order is the ruled
   line). Default order: rising uncertainty, exemplar's bucket first. Fallback: *"we
   couldn't find a natural grouping, so we'll go in slices of 500"* — announced, ruled.
4. **Cost & caps:** the pre-run estimate (*"4,312 PDPs × $0.005 = $21.56"*); a forecast
   breach opens the **three-doors dialog**: **pre-buy at 25% off** (the CTA) · run to the
   cap (remainder returns as a saved bulk action) · save & go get approval.
5. **Running:** the run detail is the mirror-grid: a bucket rail (state per bucket) over a
   page table (per-page outcome chips: published / skipped→review / CSS-mismatch / safety-
   check). **Between buckets the run pauses for the user's look** at catalog scale —
   *"Published the 340 pages tagged climbing-gear — take a look, then continue."*
6. **The confidence sample:** ~25 stratified pages presented as *"a look inside a run whose
   every page was checked"* — never as the QA gate. Side-by-side original/new per sample.
7. **Report:** totals by bucket; the **review bucket** worked right from the report (each
   skipped page opens in the editor with the reason); *"this may show you issues you didn't
   know existed."*
8. **Failure/edge states:** cap hit mid-run → clean stop + remainder-as-saved-bulk-action,
   stated; platform throttling → the run slows with honest copy; evidence page changed
   since approval → re-verify ask; a bulk run's revert lives in the report **and** the
   Version Manager.

## D — Roll back (the Version Manager)

Ruled end-to-end (summary 05 §4); the design:

- **The list:** only products pdpd has changed since account inception — dense-table
  grammar: identity columns (SKU · title · live-link ↗ new tab) · current published
  version date · change count. Omnibox-adjacent search within the list.
- **The dropdown:** a row expands to that listing's versions — **the baseline (pre-pdpd)
  always exists, so there is always a dropdown**. Each version: date, provenance (published
  / verified paste / revert / draft PDP), bulk-run tag when applicable.
- **Per version:** **Preview** (new tab) · **Revert** (*are you sure* → judges run
  invisibly; an error surfaces only if one fails) · **3-dot menu:** *go to metrics for this
  SKU* · *edit this draft* (loads it into the editor as the WIP PDP; confirmation if an
  unsaved WIP exists **[PROPOSED — delegated edge case]**).
- **Revert lands as a new version at the top** (append-only history
  **[PROPOSED — delegated edge case]**), with the two-register success copy.
- **Bulk-run revert:** a run-tagged version offers *revert this entire run* — one
  confirmation, a job, progress in Activity.
- *Empty state:* *"pdpd hasn't changed anything on this store yet"* + the editor
  invitation. *Failure:* a judge failure on revert blocks with the Preservation Report.

## E — The mobile flows (summary 03's four stories)

1. **Check the catalog on the road:** open the installed app → returning login → Reporting:
   metric cards (revenue / units / visitors, Δ% coloring per the system) over the tracked
   population; tap-through to a SKU's numbers. *Empty:* "no tracked SKUs yet" with the
   desktop pointer.
2. **Browse a PDP's versions:** PDPs tab → file-browser list → a PDP → live version opens
   the site in a new tab; past versions open in-app, view-only.
3. **Fix a teammate's setting remotely (admin):** Team settings → the teammate → change →
   confirm. Non-admins never see the tab.
4. **Spot a bad batch and revert it from the phone:** Activity → the batch run (jobs +
   activity log) → *Revert this run* → confirmation (two-register: what will happen, what
   stays — media pdpd added stays) → job progress → done state.
   *This is the emergency flow: it must work one-handed, at speed, and its confirmation is
   the only friction in it.*

*Global mobile states:* offline → honest "pdpd's mobile view needs a connection"
(online-only by ruling); a phone hitting a desktop route → the mobile view, no desktop
option (ruled).

## F — Context-memory flows (summary 04)

1. **Admin sets the store context:** Settings → AI (admin-only) → the single free-text
   field, live 2,000-char counter, the worked example as placeholder copy. Save applies to
   every AI surface; copy says exactly that.
2. **A user sets their own:** in the chat drawer's *store instructions* slot → their own
   field (same cap), applying to their sessions only; copy states admin instructions win.
3. **The reminder — ruled (Ry, 2026-07-17):** at editing-session start with a non-blank
   user context, a **dismissible hover** appears with the exact copy *"Review your general
   instructions before beginning. Make sure they apply to this session and edit as needed."*
   and a dismiss button. It returns next session (the ruling's point: a weeks-old instruction
   never silently shapes today's output).

## G — External sources (summary 02's three flows, as screens)

1. **Connect & flesh out:** in the editor, *add a source* → type picker with the ruled
   guidance (spreadsheets/URLs preferred; complex PDFs may be imperfect) → the attestation
   (Terms language) → usability verdict (a rejected source says why and offers the
   upload/export workarounds — target-site blocks stated plainly as the site's security)
   → *which source is the manufacturer?* → field binding, one or two at a time (light,
   additive UI — not an importer) → prompt: *"flesh out my description with the
   manufacturer's details"* → normal loop.
2. **Schedule a watch:** from a connected source chip → preset (monthly / 3-mo / 6-mo, day
   + month-set) → confirmation of the two-notification story (*"the manufacturer announces;
   pdpd tells you it's detected and ready to push"*).
3. **A watch fires:** one **digest per run** (in-app; email if enabled) → the digest opens
   the per-page review list → bulk-approve for a supersession burst; each page shows the
   surgical edit (*previous part numbers* line + the swap) → publishes meter normally.
   The **needs-review queue** (judge-flagged pages) is its own list on the Sources page —
   a run completes rather than stalling.

## Open questions

- [ ] The §C bulk-queue proposal and §D's two delegated edge-case picks — for Ry's ruling
  or UI-test ratification (summary 05 §4/§7: *"we will need to test this with the built
  UI"*).
- [x] ~~The context-reminder placement (§F3)~~ — **ruled 2026-07-17** (dismissible hover, copy in §F3). Post-build-1 kill/keep per
  summary 05 §10.
