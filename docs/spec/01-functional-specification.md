# Functional Specification

> **Status:** **written** — v1.0.0 spec batch, 2026-07-16. Assumptions are marked inline.
> **Built from:** the settled pre-planning-summary-docs
> ([01](../pre-planning/summaries/01-vision-and-core-concept.md) ·
> [02](../pre-planning/summaries/02-external-source-context.md) ·
> [03](../pre-planning/summaries/03-mobile-build-1-scope.md) ·
> [04](../pre-planning/summaries/04-store-context-memory.md) ·
> [05](../pre-planning/summaries/05-design-direction-rulings.md) ·
> [06](../pre-planning/summaries/06-build1-gating-rulings.md)) and ADRs 0001–0009.

## Purpose

Precisely what the application does, behavior by behavior — the contract a developer or an
agent builds against. A disagreement about intended behavior should be settled by reading
this file. Requirements-level statements live in
[`planning/01`](../planning/01-product-requirements.md); this document adds triggers,
inputs, system responses, and failure modes. UI copy rules (merchant-native vocabulary — no
"judge," "agent," "commit," or "deploy" in front of a user) are
[`design/01`](../design/01-design-principles.md)'s jurisdiction; this document uses the
internal names.

**Objects named throughout:** **WIP PDP** (the in-progress edited version, exactly one per
editing session), **draft PDP** (a saved unpublished version, max 10 per PDP), **saved bulk
action** (a saved bulk setup), **bulk run** (an executing/executed bulk action),
**version** (an immutable row in the version store).

Global invariants (the four hard constraints and their supporting rules) are stated in
planning 01 §3 and are **preconditions of every behavior below**; they are not restated per
section.

---

## 1. Connect a store

**Trigger:** first login (blocking wizard — the app does nothing without an authorized store
connection) or "add store" from the account's store switcher.

**Inputs:** platform choice (Shopify | BigCommerce in v1.0.0), then the platform's OAuth
flow.

**Behavior:**

1. OAuth with **read scopes only**. pdpd verifies the authenticating identity is an **email
   associated with the official store account**; a token from an unaffiliated identity is
   rejected — the connection fails, with the reason stated.
2. On success, the store is created as a tenant (store = tenant boundary, ADR 0002), the
   connecting user becomes its **admin**, and ingestion starts (§2).
3. **Connection proof:** query 90-day revenue by SKU and present the #1 best seller —
   *"here's a best seller PDP to show you we're connected."* On BigCommerce, where native
   reporting is thinner, degrade gracefully: best seller by units, else a catalog signal
   (summary 06 F2).
4. **Write authorization is a separate, later act** (§8): requested only when the user first
   attempts a publish on a paid tier, never at connect time.

**Failure modes:** OAuth denied → wizard remains, reason shown. Identity check fails →
connection refused (not stored). Proof query unavailable → fall through the F2 ladder; the
wizard proceeds (the proof is a trust moment, not a gate). Platform API down → retry with
backoff; the wizard is resumable.

## 2. Ingest: catalog, identifiers, CSS, dimensions

**Trigger:** successful connection; re-runs incrementally on platform webhooks and on
scheduled refresh. **[ASSUMPTION]** Refresh cadence: webhook-driven with a daily
reconciliation sweep.

**Behavior:**

1. **Catalog read:** store core identifiers per item — variant id, parent id, SKU, UPC,
   title, URL (summary 05 §5) — into pdpd's own index (the omnibox's data).
2. **Title mapping:** during onboarding the user maps which store field is *Title* (it may
   be a metafield). No default is assumed — the no-defaults principle governs every field
   mapping (§8).
3. **CSS:** read theme CSS via the authenticated connection; **direct upload is the
   fallback**. Never write theme assets. Detect **template/CSS variants across the catalog**
   and record which template each PDP renders with.
4. **Catalog-dimensions agent:** enumerate template variants, taxonomy (tags, collections,
   product types, brand/vendor), and **propose bulk-action buckets** from URL, tags, and
   brand. Output feeds §9's buckets and the CSS-consistency bucketing.
5. **Metafields are discovered, never read into use** until a user maps them (ADR 0003).

**Failure modes:** CSS unreadable → prompt for upload; the editor will not render a preview
without a stylesheet. Catalog too large for one pass → ingestion is a resumable background
job with progress shown; the omnibox works on what's indexed so far.

## 3. Find a PDP (omnibox)

**Trigger:** paste or type in the topbar omnibox.

**Behavior:** a pasted public URL is **no-click straight-to-load** — the PDP opens
immediately. Typed text searches the stored identifiers (variant id, parent id, SKU, UPC,
title, URL) and offers matches; selecting loads the PDP.

**Failure modes:** URL not in this store's index → *"that page isn't in this store"* (with
the store switcher offered if it matches another connected store — **[ASSUMPTION]**). URL
belongs to an unconnected store → refused; the plagiarism gate means pdpd never loads a page
from a store the user hasn't proven access to.

## 4. Edit a PDP (the core loop)

**Trigger:** a PDP is loaded; the user prompts in natural language (the chat drawer).

**Session state:** one **WIP PDP**; exactly one CSS loaded (the target's template).
Store-level context is injected into every AI operation; the user's store-user-level context
into their chat/editing session — admin wins on conflict; a non-blank user context triggers
the session reminder (summary 04).

**Behavior per NL turn:**

1. pdpd generates a revised WIP PDP rendered **in the loaded CSS**, sandboxed — the live
   store is untouched at every point in this loop.
2. Each turn **overwrites** the WIP PDP, with an easy undo. Keeping a direction is an
   explicit **"save as draft PDP"** (fork).
3. Draft economics: up to **10 draft PDPs** per PDP; an 11th prompts a discard (oldest is
   the one-click default); saved drafts live **30 days**, abandoned unsaved options **3
   days**; discarded drafts are unrecoverable except (maybe) via undo.
4. Preview: carousel default (WIP PDP ↔ live published PDP; a loaded past version replaces
   the WIP side), side-by-side optional with fixed aspect and linked scroll (reset to linked
   whenever the loaded WIP/draft changes). The preview is **exactly-as-live** — no diff
   annotation ever; a **text diff appears in the conversation pane on request**.
5. Generated markup must style itself with classes the merchant's stylesheet already
   defines, or self-contained inline styles — needing a new CSS rule is a bug (hard
   constraint #3's emission bound).

**Failure modes:** model failure/timeout → the WIP PDP is unchanged; the turn reports
failure plainly (safety-first two-register copy on anything touching a live page). Undo
stack empty → say so.

## 5. Assets & media

**Trigger:** upload in the editor, or an NL instruction referencing media.

**Behavior:** any file type except video files (**YouTube links accepted** — carousel and/or
body — and encouraged); on upload pdpd prompts: place it on this PDP, or store for later.
Placement obeys hard constraint #4: appended after all existing media; primary slot frozen;
re-ordering allowed for non-primary carousel items only. **Draft media** lives as long as
its draft PDP; **published media** enters the store-specific **Published Assets Library**
(pdpd-published assets only). Every media item carries an `added_by_pdpd` provenance flag.

**Merchant-deleted media reconciliation:** if a next read finds pdpd-added media gone, it
renders **greyed out** with ↩ *restore to page* / ✕ *confirm removed*; doing nothing is
safe (greyed media is invisible to render, diff, and judge); **publishing the page confirms
the removal** and the committed version records it gone.

**Failure modes:** video file → refused with the YouTube alternative stated. Upload to a
full/failed store media library at publish → the publish fails whole (see §8 failure
atomicity), never a page with half its media.

## 6. The preservation judge

**Trigger:** every publish attempt, every tier — and every page of every bulk run.

**Behavior (the escalation ladder — architecture in [`spec/05`](05-ai-agent-and-guardrails.md)):**

- **Tier 1 — deterministic, 100% of pages, ~zero cost:** manifest extraction and subset
  assertion over **text, hyperlinks, and media links** (the ruled remit — no pixel
  comparison, no canary, no page creation): scripts/pixels/iframes, ids and selector
  obligations, shortcodes/block delimiters/comments, JSON-LD types, link set, tables,
  media list; plus blank-destination, 2×-length, and link-count heuristics. Tier 1 **can
  fail a page outright**.
- **Tier 2 — model call, only for what tier 1 cannot classify.** Unknown entities default
  to *protected* (fail closed).
- Outcomes: **pass** · **hard fail** (blocks the publish; per-product "publish anyway"
  exists behind a typed confirmation, logged, never bulk) · **soft fail** (warns, one click
  to accept, logged).
- **Free tier:** the judge's findings are a **warning, not a gate** — pdpd cannot refuse a
  publish it isn't performing.
- Failures surface as a **Preservation Report** naming the business consequence, grouped by
  cause, per the judge research §7.

## 7. The containment primitive

One mechanism, three jobs (summary 01 R5): *does the normalized description-field text
appear in the normalized rendered public page?*

1. **Page-builder detection** (at mapping time and pre-publish): containment fails while the
   page carries other body copy → **refuse to publish**, name the builder if the signature
   list can (generator tags, asset URLs, class prefixes, `template_suffix`, post meta), and
   route to the free clipboard path. A **headless/JS-rendered storefront** fails as *"we
   can't verify this page"* — a different refusal with different wording, never conflated.
2. **Free-tier paste verification** (§8, free flow).
3. **Silent-publish-failure detection** (paid read-back).

Thresholds are normalized and fuzzy; tuning against real stores is a build-time task on the
test storefronts.

## 8. Publish

**Precondition (both paths):** the user has **explicitly mapped every write target** in the
field-mapping interface (pdpd field → store field/metafield). pdpd detects and offers the
store's fields but **never assumes a default**. v1.0.0 writable set: description, bullets,
images (additive), SEO fields, tags — never the title.

### 8a. Paid publish

**Trigger:** the user approves the WIP PDP for publish; **write authorization** (same
store-email identity) must exist. **Where it comes from is platform-specific**
([ADR 0013](../decisions/0013-paid-first-and-write-at-install.md)): on **BigCommerce** it is a
second, explicit OAuth consent requested at this moment on first use; on **Shopify** it already
exists — `write_products` was granted at install — so there is no consent step here, and the
only gate is pdpd's own entitlement plus this approval. **Entitlement is checked either way:**
the platform grant is never what makes a publish allowed.

**Behavior:** read the whole live page (source of truth) → run the judge (§6) → push **only
the mapped fields** via the adapter → read the page back → containment + read-back manifest
check → diff filed, version committed (§10) → offer SEO generation (§9).

**Failure modes:** judge hard fail → blocked with the Preservation Report. Read-back
mismatch (platform mangled what we preserved) → **auto-revert** and report. Live page
changed since our read (2×-length or diff-detected) → refuse and re-present — the
your-page-changed event, not an error. Push API failure → no version committed; retry
offered; never a half-published field set. **[ASSUMPTION]** Multi-field pushes are applied
in one platform call where the API allows, else ordered with rollback-on-partial-failure.

### 8b. Free publish (clipboard)

> **[ADR 0013](../decisions/0013-paid-first-and-write-at-install.md) — unchanged, with one new
> obligation.** The paid path is built and exercised first; this path ships as specified. On
> **Shopify**, though, a free-tier store now holds a **usable write token** (granted at install),
> so what routes a user here is **pdpd's entitlement check, not the platform's refusal**. That
> check is a safety feature: **`write_fields` must refuse a free-tier store outright**, before
> the adapter is ever called, rather than relying on a missing scope to fail the call for it.

**Trigger:** the user asks to use their finished option on the free tier.

**Behavior:** judge findings shown as a warning → pdpd copies **the format the connected
platform's editor accepts** (never rich-text-only — it must carry everything the judge
promised to preserve), with matching paste instructions → the preview greys out with
*"Description copied to clipboard, ready to paste into your admin. Upgrade to a paid
subscription to enable publishing from pdpd."* and two buttons: **Keep working on this
option** (un-greys) and **"I pasted and launched, now check"** — which runs containment
against the public page. **Check passes → the version enters history as `published`**
(timestamped) and metrics tracking starts. Never checked or check fails → it stays a draft
PDP under §4's rules; no tracking, no ROI, no guessing; mismatch behavior beyond that is
deferred to testing (R7 Q35). One page at a time; no CSV, no export, no bulk hand-off.

## 9. SEO generation

**Trigger:** after a publish (either path) or on request once a WIP PDP is settled.

**Behavior:** pdpd offers *"generate SEO content for this?"*; output goes to the
**explicitly mapped SEO field only**, through the same judge + publish machinery. On free,
it rides the same clipboard flow.

## 10. Version control

**Model:** ADR 0002 — append-only, content-addressed versions with `live_from`/`live_until`
temporal validity, `bulk_run_id` grouping, store tenancy.

**What exists per PDP:** the **pristine original** (the baseline read, kept forever), every
**published version** (permanent, undeletable), and current **draft PDPs** (deletable, §4
lifetimes). NL iterations are never stored.

**The Version Manager (desktop):** lists **only products pdpd has changed since account
inception**; each line shows the published version with a live-view link (new tab) and
expands into a dropdown of versions — the baseline always exists, so **there is always a
dropdown**. Per version: **Preview** (new tab), **Revert** (confirmation → §11), and a
3-dot menu with **go to metrics for this SKU** and **edit this draft** (loads that version
into the editor as the WIP PDP — after a confirmation warning if an unsaved WIP exists
**[PROPOSED — delegated edge case]**).

## 11. Revert

**Trigger:** Version Manager (desktop) or the mobile view; single PDP or an **entire bulk
run**.

**Behavior:** confirmation (*are you sure*) → pdpd reads the public page first to capture
the diff (no analysis required before re-push) → re-pushes the chosen stored version through
the publish machinery — the safety judges run invisibly; an error surfaces if one fails →
**a new version entry is appended** at the top of history (git-revert style; history never
rewinds **[PROPOSED — delegated edge case]**). **A revert costs no credits**, and it never
strips media pdpd added — removal is always its own act.

**Failure modes:** judge failure on the stored version vs. today's page → surfaced, revert
blocked pending the user's call. Bulk-run revert is a job (§13 semantics) revertable pages
proceed; failures bucket and report.

## 12. Bulk actions

**Setup — trigger:** the user starts a bulk action (from the editor or the bulk queue).

1. **Target selection:** whole catalog | collection | URL pattern | title pattern.
2. **The setup auto-saves as it is built** (there is always a *last bulk action setup*);
   the user may save it as a named **saved bulk action** — storing exemplar reference (a
   published version id), target set, **selection rule** (re-resolved at run time; a saved
   bulk action is an intention, not a work order), timestamps, label/status, and the cost
   estimate at save time.
3. **The evidence gate (hard):** one representative PDP taken through §4→§8a **to the live
   site**, verified by the user by hand, then supplied (picked in pdpd or pasted URL) and
   approved.

**Run:**

4. **Cost forecast against caps** (§15): breach predicted → three doors (pre-buy at 25%
   off · run to the cap, remainder returned as a saved bulk action · save and go get
   approval).
5. **Buckets:** pdpd derives them from the catalog's natural breaks (collections, tags, URL
   structure, product type/vendor/brand, template) — **the user orders them, never defines
   them**; default order is rising uncertainty starting with the exemplar's own bucket. No
   usable structure → size-based tranches, **announced as such**.
6. **Staged rollout:** publish bucket by bucket; stop between buckets for the user's look
   at catalog scale. Each page: pre-flight read → CSS-consistency check vs. the loaded CSS
   (mismatches bucketed, not forced) → divergence check (*wildly different* → flag-and-skip
   into the review bucket) → judge (§6) → field-scoped push → read-back.
7. **Metering:** one credit event per PDP successfully published; skipped/flagged pages and
   the sample bill nothing. The meter enforcing the cap is the billing meter, real-time,
   able to halt cleanly mid-run (remainder → saved bulk action).
8. **Confidence sample:** ~25 pages, cap ~50, **stratified** (judge near-misses, largest
   diffs, top-revenue SKUs, one per template/bucket, a couple random) — presented as a
   confidence sample, never as the safety net.
9. **Report:** published / skipped / failed counts by bucket; the user is routed to the
   review bucket, which may surface issues they didn't know existed.

**Failure modes:** worker death mid-run → resume from the queue without double-publishing
(job semantics, [`spec/02`](02-technical-architecture.md)). Platform rate-limit pressure →
the run slows; it never burns the budget on retries. Evidence page has since changed →
re-verify before fan-out **[ASSUMPTION]**.

## 13. Background jobs & notifications

All long-running work (ingest, bulk runs, watch runs, metrics sweeps) is a **job**: queued,
observable (state, progress, per-item outcomes), resumable, and listed in the activity log
(the mobile view shows the same log — a debugging and security requirement). Notifications:
**in-app always, email optional** per user setting; external-source detections arrive as
**one digest per watch-run**, never one per page.

## 14. Metrics & ROI

**Population (R8):** free = SKUs with ≥1 sale trailing 30 days; paid = ≥1 sale trailing 2
years; plus **every pdpd-published SKU, every tier, always**.

**Behavior:** opt-in at tracking start (recommended strongly); baselines captured **at first
edit, every tier**; per-SKU KPIs read from the platform's own reports (never our own
tracking) on a schedule **[ASSUMPTION: daily]**; windows trailing 30 (free) / 30·90·365
(paid); Δ% vs. pre-edit baseline everywhere. Surface: the ruled metrics-tracker table
(sortable, filterable, windowed Δ%, three fixed hot filters — see design references).
Visibility: admins by default; per-user enablement by an admin.

**Failure modes:** platform report gap → the affected window says so (fidelity beats
completeness — numbers must match what the merchant sees, so pdpd never interpolates).

## 15. Spend controls & credits

Per store: daily + monthly caps (tier defaults; user-adjustable; removable only by a
deliberate act); today's spend always visible; a Usage section in settings (spend today /
month-to-date, against which caps, on what). The bulk pre-flight estimate and the cap
forecast are the same numbers. Credits: pre-buy at 25% off (larger bundles deeper ⚠️
placeholder), monthly usage rebate paid in credits (⚠️ placeholder ladder), **never expire**.

## 16. External source context (paid add-on)

Per summary 02 / ADRs 0003–0004; the behaviors:

1. **Connect** 1–2 sources to a PDP: exact product URL (single, attested, fetched directly
   — never crawled), spreadsheet (preferred), PDF (accepted, judged); the user marks which
   source is the manufacturer. Blocklist: social, search engines, marketplaces. On a
   fetch block: say plainly it's the target site's security; link legal workarounds only.
2. **Source-usability judge:** an unparseable source is rejected up front, not fought.
3. **Bind fields:** pdpd's AI asks what to relate (part number, fit/inclusions, missing
   spec metadata); one or two fields at a time; metafields offered by discovery but read
   **only when user-designated** (default none).
4. **Live prompt:** *"flesh out my description with the manufacturer's details"* → drafts
   through the normal loop.
5. **Scheduled watch:** presets monthly / 3-mo / 6-mo (with day + month-set placement) plus
   on-demand "look for changes now" (single and bulk). On a detected change: **draft +
   notify (digest), never auto-publish**; supersession edits are surgical — add a
   *"previous part numbers"* line, swap the number in place.
6. **Group rule:** apply a source across a dynamic group (brand / URL / title selectors);
   heuristics-first relevance cascade with a verdict cache; the judge **flags**
   uncertainties to a needs-review queue, never silently skips; gated on published evidence
   like any bulk action.
7. **Billing:** add-on subscription per store (⚠️ $10/store/mo placeholder, bundled in tier
   3); detection included, publishes meter normally — never both on one event. **Charged on the
   store's own rail** — Stripe for direct signups, Shopify's Billing API for Shopify-sourced
   merchants ([ADR 0012](../decisions/0012-shopify-native-billing.md)); the add-on is one more
   subscription line either way, never a second checkout.

## 17. Store context memory

Two layers (summary 04): **admin store-level** (admin settings; injected into every AI
surface) and **store-user-level** (any user, their own, inside their session; injected into
their chat/editing sessions only; persists per user + store). Single free-text field each,
**2,000-character cap** enforced at save. **Admin wins on conflict** — the user layer can
never override it. The session **reminds the user when a non-blank store-user-level context
exists** via a **dismissible hover at editing-session start** (ruled 2026-07-17; copy in
[`design/04 §F3`](../design/04-key-flows.md)).

## 18. The mobile view

A dedicated PWA-lite route (ADR 0005): web manifest, home-screen install, standalone
window, online-only. Behaviors:

| Surface | Behavior | Writes? |
|---|---|---|
| **Login** | Returning login only — onboarding/first login is desktop-only; sessions must issue for accounts onboarded on desktop | — |
| **Reporting viewer** | The tier's tracked-SKU metrics (§14 population); display-only | — |
| **Team settings** | Admin-only: view team settings, **remotely update a setting for a teammate** | ✅ settings |
| **PDP browser** | File-browser style over every pdpd-published PDP: live version → new tab; past versions → in-app, view-only | — |
| **Jobs + activity log** | Background jobs and the activity log — a requirement, for debugging and security | — |
| **Revert** | One PDP or an entire batch run, to any past version or baseline — **the only mobile action that touches the live site**; costs no credits | ✅ revert |

Hard exclusions: no NL prompt, no batch creation, no review/approve queue, no publish path
except revert, no desktop UI on a phone, no tablet support.

## 19. Accounts, seats, tiers

Login: email+password or Google OAuth (the store connection keeps its own store-email
identity — two different identities). **Users and seats are store-scoped**; the account
level is only for switching stores without logging out; stores under one account may sit on
different tiers. Free: 5 seats / 1 store / unlimited edits. Trial: 30-day tier-3, pulled by
the user, once per account forever, no card; the card appears at the first bulk run with the
cost estimated first. Downgrade keeps everything (record stays; abilities go). Anti-abuse
guardrails on every plan, sized so no honest human hits them, **editable by Ry via config
file or admin interface** ([`spec/06 §6`](06-api-surface.md)).

## 20. Error, conflict & partial-failure conventions

- **Two-register errors:** anything touching a live page or revenue leads with what is safe
  (*"Your live site is untouched"*), then what broke and the next step; everything else is
  plain and fix-forward (summary 05 §9).
- **Mismatch-with-reality events** (live page ≠ our record; merchant-deleted media) are
  surfaced once, at the moment of relevance, with reality as the default and the undo kept —
  never resolved behind the user's back.
- **Bulk partial failure** is normal operation: passing pages proceed, failures bucket,
  the run reports — never all-or-nothing, and never a stall.
- **Jobs are resumable and idempotent** per page (a resumed run never double-publishes or
  double-bills).

## Open questions

- [x] ~~The `[ASSUMPTION]`/`[PROPOSED]` markers above (refresh cadences, multi-store omnibox
  hint, publish atomicity detail, evidence re-verify, metrics sweep cadence, revert/load-version
  edge cases)~~ — **defaults accepted by Ry 2026-07-17** (Pre-Development Questions); they stay as
  build-time detail, no longer open. (Reminder placement is now ruled — §17.)
- [ ] Free-tier export-mismatch behavior beyond "stays a draft PDP" — deferred to testing by
  Ry's ruling (R7 Q35).
