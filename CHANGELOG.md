# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com), and this project adheres to
[Semantic Versioning](https://semver.org/).

Each version section links to its round report in
[`build-notes/reports/`](build-notes/reports/), which is the deep record — the changelog is
the scannable one.

## [Unreleased]

### Security

- **M11 hardening batch — the security/correctness residuals from M0–M10 (issues #112, #54, #95,
  #108; residuals D-007/D-008/D-009):**
  - **#95 — guardrail counts after membership.** `require_fair_use` now depends on
    `require_membership`, so a non-member's request to `POST /stores/{id}/bulk-runs` is refused
    **before** the fair-use counter (keyed by the path store) is touched — a non-member can no
    longer inflate a victim store's counter to the pause threshold. The fix is central to the shared
    dependency, so it holds for **every** guarded route; a route-by-route sweep confirmed
    `require_fair_use` is the only path-keyed side-effecting dependency.
  - **D-008 — TRUNCATE bypassing the append-only triggers.** The application now serves requests as
    a dedicated **least-privilege runtime role** (`pdpd_app`, `NOSUPERUSER`) provisioned after
    migrations, holding DML only — never `TRUNCATE` or DDL on the version tables. Because the role
    owns nothing and is not a superuser, an attempted `TRUNCATE pdp_version` / `audit_log` is refused
    by Postgres, proven live. The bootstrap superuser stays for cluster/migration/admin work only.
  - **D-007 — secrets at rest.** The data-dir keyring seals every value with **AES-256-GCM**
    (authenticated, tamper-evident) under a key resolved from instance config — derived via scrypt
    from `PDPD_SECRETS_KEY` when set (key never written to disk), else a `0600` per-instance sidecar
    key. The local posture is documented honestly (D-024): the sidecar path is obfuscation +
    integrity, not a boundary against full data-dir access — that boundary remains Azure Key Vault's,
    and the swap stays a config change. Adds an explicit `cryptography` dependency. The sidecar key
    is persisted in **binary mode**, so a random key byte of `0x0A` is never rewritten to `0x0D 0x0A`
    by Windows text-mode newline translation — a corruption that left the next boot unable to open
    the keyring (a ~1-in-8 reboot failure), now pinned by a shipped test.
  - **D-009 — the OIDC stub had no production guard.** `build_oidc_provider` now refuses to serve
    the offline Google stub on a production-shaped instance (keyed off `is_production_default`, on by
    default): no credentials + production config raises `OidcConfigurationError` instead of silently
    authenticating anyone; a test/dev instance still runs the stub, and real creds always select the
    real provider.
  - **#54 — manifest keys are now owner-scoped.** Each entity nested inside a masked wrapper also
    carries an `owned:<owner>::<entity>` key, so an entity re-parented/swapped between owners reads
    as *(loss at old owner, addition at new owner)* rather than as unchanged. Strictly **additive** —
    the existing subset assertion is untouched — defense in depth for future non-fenced surfaces.
  - **Mobile copy honesty (M10 warts, D-023/D-024):** the watch-digest notification now carries the
    measured `checked` count, and the mobile inbox renders it instead of a placeholder "across 0
    checked"; the notification summary and team-role labels are client-authored from machine codes,
    and the rendered-DOM vocabulary sweep is widened to the notifications and team screens so a raw
    server token (`watch_digest`, a role) rendered verbatim fails a shipped test.
  - **#108 — the `free_port` bind-close-rebind race (test infra only).** The test harness now retries
    cluster start-up on a fresh port when a port collision loses the race (a second pytest instance,
    a dev's live pdpd), so a busy full run is deterministic. Production port resolution (spec 07) is
    untouched.

### Added

- **The A5 acceptance loop, end to end, and the NFR measurement report (issue #114, M11 unit 3):**
  - **The A5 loop as one continuous run per (path × platform)** — `tests/acceptance/test_a5_loop.py`
    drives the whole release-gate sequence (connect → omnibox → single-PDP edit → publish → judge →
    version history → metrics baseline → a bulk run with staged rollout → an external-source watch →
    a mobile revert) on **one store's lifecycle**, for all four **(free|paid) × (shopify|bigcommerce)**
    combinations, against a **factory-fresh test instance running beside a second instance**
    (spec 07's side-by-side requirement is itself asserted), with **DB-row assertions at every
    station** (append-only versions, exactly-one-credit-event, detection≠publish, store tenancy). The
    path splits only at publish (free = clipboard/`verified_paste`; paid = connected write) and at the
    paid-only stations, where the **free-tier boundary is proven on rows** (bulk fan-out refused 403,
    platform-write revert degraded to the 402 write-consent moment). **Ry's own run against the live
    test stores remains the human release gate** — this automated drive is the build's proof of
    readiness, not a replacement for it.
  - **The NFR measurement report vs planning 01 §5** —
    [`build-notes/reports/v1.0.0-nfr-measurements.md`](build-notes/reports/v1.0.0-nfr-measurements.md),
    the first real measurements Ry ratifies the §5 targets against, each number produced by
    `tests/acceptance/test_nfr_measurements.py` with its command recorded (D-024): **scale** (all four
    interactive hot paths index-shaped at synthetic scale, no `Seq Scan`), **judge efficiency**
    (tier-1 resolves the bulk fixture with 0 model calls, ≥95% floor met), **latency** (NL-turn /
    publish / omnibox p50/p90, stub-model caveat stated), **bulk throughput** (≈91k PDPs/hr against the
    mock, ceiling-is-the-platform caveat), and **availability** (the restart drill measured; the 99.5%
    monthly SLO deferred to deployment). The full go-live batch (§9) is collected in the report, not
    attempted.
- **The ROI-calculator page — the GTM wedge as a tool (issue #113, M11 unit 2; PLAN §D5c):**
  a **customer-facing** standalone page at [`tools/roi-calculator/`](tools/roi-calculator/) that
  turns a prospect's own PDP workload into a dollar figure. Five inputs, one prominent
  productivity-multiplier slider, two framings — it **leads with capacity gain** ("the pages you
  were never going to get to"), with a toggle to cost avoidance ("$272k/yr"). Ry's worked case is
  the default page state **and** the regression test, reproducing exactly: $38,700/mo PDP wages →
  $15,977/mo with pdpd (subscription $3,000 + meter $77), a saving of **$22,723/mo · $272,676/yr**.
  The meter line is shown even at $77 (the honest number is the reassuring one); pricing renders as
  an **editable placeholder**, never as decided (M8 rule); state lives in the URL as a shareable
  leave-behind. It shares **no code** with the internal financial simulator and carries no app
  dependencies — one page, no build step, opens by double-clicking. A vocabulary sweep over the
  rendered DOM (`dom.test.js`, jsdom) proves no simulator vocabulary or overpromising language
  reaches a merchant (D-023/D-024); `calc.test.js` pins every advertised behaviour (D-025). Both
  suites are standalone (`node calc.test.js`; `npm test`) and outside the backend/frontend CI gates.
- **Per-PDP collection membership, and `collection` as a real bucket candidate (issue #80):**
  ingestion now captures each product's collection/category membership, so bucket derivation can
  use collections — on Shopify the natural break a merchant thinks in — instead of always falling
  back to tags/URL/type/vendor/template.
  **The adapter seam:** `NormalizedProduct.collections` carries per-product membership, and
  `Capabilities` gains two honest declarations — `surfaces_collection_membership` (does the adapter
  yield membership at all) and `dynamic_collection_membership` (does the platform maintain it
  server-side, e.g. Shopify smart collections). The **Shopify** mock declares both `True` and ships
  a realistic multi-collection fixture (department collections that split the catalog, a smart
  `Sale` collection cutting across them, a product in three collections, and the no-collection
  pathology products); **BigCommerce** maps its **categories** to the normalized collections and
  declares `surfaces=True`/`dynamic=False` (categories are static assignments — only Shopify has
  server-side dynamic membership, ADR 0003). The conformance suite exercises the new capability on
  **both** adapters.
  **Persisted at ingest:** the catalog-dimensions scan enumerates `catalog_dimensions.taxonomy`
  `collections` (no longer hard-coded empty), refreshed whenever the dimensions phase re-learns
  (connect-time full ingest and the daily reconcile). `collect_page_facts` reads membership from the
  same per-product adapter call it already makes, so **`PageFacts.collections` stops being empty on
  real ingests** and the production bucket path measures the collection dimension for real.
  **#75's honesty rule, honored forward:** now that collections are measured, the bucket
  announcement may **name** collection membership among the dimensions it examined — and still names
  a dimension pdpd holds no data for only as *unavailable*, never as a break that failed (D-024).

- **The mobile view — a PWA-lite viewer-and-revert surface, the server-side mobile scope, and
  batch revert (M10):** a dedicated phone surface per ADR 0005 — "view everything, revert anything,
  edit nothing" — its own route group in the one SPA, never a responsive collapse of the desktop
  panels (spec 06 §2, issue #109).
  **The server-side mobile scope** (`pdpd/auth/surface.py`) is a **named, default-deny allowlist**
  on the session route group, enforced by middleware **before any endpoint runs**: a request that
  declares `X-PDPD-Surface: mobile` reaches *exactly* session login, the store switcher, metrics
  read, team settings (admin write), version/PDP browse-and-read, jobs + activity read,
  notifications read/mark-read, and revert — and every other route (editor, omnibox, publish,
  bulk create/start, sources, mappings, media, connect, signup, tier, billing) is refused with a
  machine-readable code (`{"reason":"mobile_scope_forbidden"}`, D-023), writing no rows. This
  generalizes the old scattered `desktop_only` guard into one auditable scope; the allowlist is
  pinned against the real route table so moving a route across the boundary fails a test.
  **Returning login only:** no signup and no store-connect exist on the mobile surface.
  **New shared jobs + activity endpoints** (`GET /stores/{id}/jobs`, `GET /stores/{id}/activity`)
  back the jobs view on both surfaces — the store's background-job queue (filterable by state/kind,
  newest first) and the append-only activity log (newest first), each store-scoped by membership.
  **The mobile frontend** (`frontend/src/mobile/`): an installable PWA-lite shell (manifest,
  home-screen icon, standalone display, **online-only — no service worker, so no offline caching
  and no push**), a returning-login gate, a store switcher, and the viewer screens — catalog
  reporting over the tracked-SKU population with trailing windows + Δ% vs baseline and per-SKU
  detail (admin-visibility split honored, no fabricated 0%); the PDP file-browser (live version →
  new tab, past versions rendered **in-app, view-only**); version history; jobs + activity log;
  admin-only team settings; and the notifications inbox. A global surface interceptor stamps
  `X-PDPD-Surface: mobile` on every request so the same endpoints are mobile-scoped rather than a
  parallel API. All mobile copy is authored client-side from the server's codes (D-023).
  **Revert — the sole mobile write:** the single-PDP revert and the whole-run batch revert (the
  existing M4/issue-#56 backend operation) are surfaced on the phone; both carry the full M4
  semantics (append-only, media stays, **no billable event** — asserted on `credit_ledger`) and are
  visible in the jobs/activity surface.
  **Rendered-DOM vocabulary sweep + the headline acceptance flow (D-023/D-025):** the mobile
  history card, the batch-revert callout, and the in-app version viewer's bar now render every server
  code — a version `kind`, a job `state`, a provenance — through client-authored copy
  (`versionKindCopy`/`jobStateCopy`), pinned by a **rendered-DOM** vocabulary sweep
  (`frontend/src/mobile/vocabulary-sweep.test.tsx`) that drives the history cards, opens the viewer,
  and fires the batch revert, then goes red if a raw code reaches the merchant; and issue #109's on-the-road headline journey — check catalog
  revenue → open a teammate's metrics access (admin) → spot a bad batch → **revert the whole run from
  the phone** — is driven to batch-revert **completion** over a real cluster in
  `tests/acceptance/test_m10_mobile.py`, with the four guarantees (every page appended a `revert_of`
  version, zero credit debits across the batch, media untouched, activity log carries it) measured
  off the rows.
- **The BigCommerce adapter, the F2 connection-proof ladder on platform two, and conformance on
  both platforms (M9):** the second platform through the *same* interface the Shopify adapter
  implements, proving ADR 0001's binding claim that a platform is a plugin — measured by how little
  of M1–M8 changes (spec 04 §1/§3/§5, ADRs 0001/0003/0007/0008, issue #106).
  **A new adapter package** (`pdpd/adapters/bigcommerce/`) mirrors the Shopify package shape
  (transport / mapping / adapter / fixtures) over BigCommerce **REST v3** shapes via a mock
  transport and a representative recorded fixture store (34 products / 40 SKUs), implementing every
  capability in `adapters/interface.py`. The storefront serves from a **subdomain** (ADR 0008), so
  public-page reads are representative; the `*.mybigcommerce.com` control-plane host lives only in
  the transport, so the architectural-boundary grep now enforces *both* platforms' API markers.
  **The F2 connection-proof ladder is honest per platform.** BigCommerce's `capabilities()` declares
  its genuinely-thinner reporting (units + visits, **no** native best-seller-by-revenue proof query),
  so the onboarding proof degrades **best-seller-by-90-day-revenue → by-units → a-catalog-signal** on
  the declared capability, never the platform name — and the fixture is drivable into each of the
  three ladder states (each asserted). The wizard's proof card already renders the machine-readable
  `kind` code that ran; the client authors the copy (D-023).
  **ADR 0003 holds on platform two.** The BigCommerce `resolve_rule` resolver evaluates the
  platform-neutral group predicate (all six kinds, re-query not snapshot), and the cross-app
  metafield **`permission_set` gap** is real: another app's `app_only` metafield is hidden from
  discovery, so a **user-designated** field behind it takes the narrow manual/whitelist fallback
  (`admit_metafields`, reused unchanged) — the gap matters *only* for a designated field, never
  widening what pdpd reads.
  **The adapter conformance suite runs against BOTH adapters and is green on both** in the same run
  (`tests/conformance/base.py` unchanged; a second file supplies only the probe surface).
  **Registry wiring** makes a store connect as `platform="bigcommerce"` and the M1–M8 machinery
  (connect → proof → ingest → edit → judge → publish → **read-back with auto-revert** → append-only
  version → metering) run **unchanged** — including the spec 04 §5 write-back sequence, pinned on the
  new adapter by an end-to-end M9 acceptance drive asserted on database rows (append-only versions,
  exactly one credit event per published page, store tenancy).
  **The plugin claim, measured (D-024):** outside `adapters/bigcommerce/`, the conformance suite,
  and the registry wiring, the only M1–M8 production change is a small, platform-neutralizing edit to
  the publish pipeline's auto-revert (below); everything else touched is `registry.py` (registry
  wiring) and *platform-agnostic* test files that iterate every connectable platform (extended to
  cover the second one). Command in the round report / PR body.

### Fixed

- **Auto-revert now restores *every* native field pdpd wrote, on every platform (spec 04 §5):** the
  publish pipeline's rollback capture (`pdpd/stores/publish.py`) was keyed off hardcoded Shopify
  address strings, so on a read-back failure it restored only fields whose address strings a second
  platform happened to share (`description`). A BigCommerce `seo_description` → `meta_description` or
  `tags` → `search_keywords` write was left on the live store while the publish recorded
  `auto_reverted` and committed no version — the live store diverging from pdpd's record, the exact
  failure §5 exists to prevent. Capture is now driven off the write's **normalized field** and the
  adapter's **declared** `native_addresses`, so every adapter's native writes roll back the same way
  and a new platform cannot silently reintroduce the gap. Pinned by unit tests over both platforms'
  address vocabularies and by an M9-acceptance rung that mangles a BigCommerce publish and asserts
  `meta_description` **and** `search_keywords` are restored to their pre-read originals (issue #106).
- **Group rules, the heuristics-first relevance cascade, add-on billing, and the M8 acceptance
  flow (M8 unit 4):** the scale-and-money half of the external-source add-on (spec 01 §16.6–16.7,
  ADR 0003 decisions 1 & 3, issue #99).
  **The group apply is a platform-neutral dynamic rule pdpd owns** — a predicate (brand/vendor, tag,
  title/URL contains, product type, identifier) plus a per-platform resolver that pdpd re-evaluates
  against the platform's **own filter API** (the mock Shopify resolver here; two of three platforms
  have no server-side dynamic set, so pdpd stores the *rule*, never a frozen membership list).
  Membership is therefore a **query, not a snapshot**: a **newly-added matching product
  auto-inherits** the source on re-resolution, and the webhook-kept-fresh seam re-resolves every
  rule on a catalog-change event (a component test grows the mock's catalog and asserts the new
  PDP is linked). Auto-inherit reuses the unit-3 link service, so the ADR-0004 cap of 1–2 sources
  per PDP and the store-tenancy checks are the *same* ones the manual attach enforces.
  **Relevance is a heuristics-first cascade with a cached verdict.** Stage 0 — a normalized
  MPN/UPC/GTIN/SKU **identifier match** — short-circuits to accept with **zero** model calls; stage 1
  — cheap **lexical overlap** (coverage of the product's specificity tokens) — accepts a strong
  overlap and rejects a weak one, both for free; **only the ambiguous middle** reaches the **stub**
  model tier, exactly once, **fed the computed features, never the raw source text** (the same
  discipline the field binder and usability judge keep). An **uncertain** verdict (the stub's
  non-JSON digest reads as uncertain) **flags to a needs-review queue** — never a silent skip — and a
  human resolves it accept/reject. The verdict is **cached on `(source content_hash, product
  content_hash)`**, so a growing catalog **re-judges nothing** on an unchanged pair (asserted: zero
  new gateway calls and no second verdict row on the second pass).
  **The group apply is gated, and bounded by what the human approved.** It is gated on the
  **per-store add-on subscription** first of all, then on the **M6 evidence gate**
  (`assert_fan_out_allowed`, reused not re-implemented) — a hand-verified live exemplar before
  fan-out. And it publishes **only inside the run's `approved_snapshot`**: membership is re-resolved
  so the *current* group is discovered (auto-inherit), but a member outside the set the human signed
  off on is reported `OUTSIDE_APPROVED_SCOPE` and **skipped — never published, never billed, never
  even judged** (invariant *(d)*: the re-resolution surfaces a new member, it does not widen a
  running run onto it; a component test approves a run over one of two group members and asserts the
  other publishes nothing and writes no debit). An accepted, in-scope member is published through
  the ordinary paid pipeline under the run's `bulk_run_id`, so it writes **exactly one**
  `meter_debit`; the membership resolution and relevance judging that precede it write **none**. A
  **detection is not a publish**: a single page is never billed twice, asserted on `credit_ledger`
  rows.
  **Billing** adds a **per-store add-on** entitlement (orthogonal to tier) that gates the whole
  feature — held when the effective tier **bundles** it (tier 3 / trial, resolved through the same
  expiry-aware `resolve_tier` every gate reads) **or** a store carries an active subscription row;
  a refusal is a code with satisfiable remedies (subscribe / upgrade). The **$10/store/mo price is a
  placeholder** carried behind an `is_placeholder` flag (like the Terms attestation), so no surface
  renders it as decided (D-024). **Merchant surfaces:** group-rule setup + resolve, the needs-review
  queue + resolve, and the add-on view/subscribe/cancel, all store-scoped, CSRF-guarded, and
  machine-code only (D-023). **Store is the tenant boundary on the new entity routes** (invariant
  *(e)*): membership in the path store is not permission to name another store's `rule_id` /
  `review_id`, and a component test with a real second tenant asserts a store-A member gets a `404`
  (and mutates nothing) deleting/resolving store-B's group rule or resolving store-B's review — the
  store-scoped lookup, not `require_membership`, is what refuses. The **M8 acceptance test** drives
  the add-on gate, the group rule, the
  catalog-growth auto-inherit, the relevance cascade call-counts + cache + needs-review, and the
  one-debit-never-both billing over HTTP against the mock adapter and the stub — asserting on
  database rows throughout.
- **Live flesh-out, scheduled watch, supersession, and the change digest (M8 unit 3):** the
  recurring half of the external-source add-on (spec 01 §16.4–16.5, ADR 0003/0004, issue #98).
  **"Flesh out my description with the manufacturer's details"** drafts through the **normal loop** —
  the bound source is *context*, not a bypass: M2 fences and masks the body, re-injection-verifies
  the candidate and checks its class emission, and the result is a **WIP**, never a publish. M3's
  preservation judge runs where it runs for every other edit — when a person publishes, and on the
  watch's own draft — not on the turn. Only **confirmed bindings** are context, so a fact the user
  never bound never reaches the model or the page; with nothing bound, the turn reports
  `facts_used: 0` rather than inventing manufacturer detail.
  **Scheduled watches** carry the three fixed presets — **monthly / 3-month / 6-month** — placed on a
  day of the month and (for the 3-/6-month sets) an anchor month, plus on-demand **"look for changes
  now"** in both single (inline) and bulk (one queued job) form. The tick is a **clock-injectable
  queue job** on the M2/M4 lifetime-sweep pattern (`payload["now"]`), so a year of ticks runs in
  milliseconds and "fires on the placed day, not before" is an assertion rather than a wait; the
  placement day is bounded to 1–28 at the route, the service and the schema, so a placement that
  some month could not honour is refused rather than silently moved. **Change detection is
  content-hash based** against **the watch's own memory** of what it last saw — not the source row,
  which any re-read refreshes — so an unchanged source at the next tick **drafts nothing and
  notifies nobody**. On a detected change pdpd **drafts and notifies; it never auto-publishes**: no
  module on the watch path names a write capability, builds an adapter, or calls the meter, and
  importing the watch service in a fresh subprocess pulls in neither the platform registry, nor any
  concrete adapter, nor `pdpd.stores.publish`, nor `pdpd.stores.credits` (measured); a **detection
  writes no meter debit** — asserted as an empty credit ledger after a detection, so M6's
  exactly-one-credit-event-per-published-page is untouched. Each detection produces an append-only
  `kind=draft` version per linked PDP with its **judge report attached**, drafted from the
  pristine/live version so a merchant's in-progress WIP is never clobbered; at the 10-draft cap it
  reports `draft_cap_reached` rather than discarding someone's draft.
  **Supersession is surgical:** a changed *bound identifier* swaps the part number
  **in place** and adds one **"previous part numbers"** line — measured as a diff, the only bytes
  that move are the number and that line — with the swap running **through the fence-and-mask**, so a
  part number inside a JSON-LD block, a tracking pixel or a shortcode is preserved verbatim, and M4's
  revert restores the prior version at **no credit cost**. The added line carries **no marker
  attribute** deliberately: measured against the judge, any `data-*` hook scores its own later
  removal a hard `hooked_wrapper` finding, which would make every revert of a supersession
  `judge_blocked`; attribute-free paragraphs judge `pass` in both directions. Detections arrive as
  **one digest per watch-run, never one per page** (spec 01 §13), and every digest entry is
  machine-readable — ids, hashes and outcome codes, never a server-authored merchant sentence
  (D-023). A **spreadsheet or PDF source reports `not_remotely_checkable`** rather than implying a
  check pdpd never performed, and a URL re-read clears the **blocklist and no-crawl gates again**, so
  a domain blocklisted since the first ingest stops the next tick. **Store is the tenant boundary on
  both ends of a source→PDP link:** the attach refuses a `pdp_id` another store owns with the
  `pdp_not_found` code, and the version read behind a draft is store-scoped as well, so a link that
  reached the drafting path some other way still reads no other store's body and writes no row
  against their page. The source-fetch seam moved onto `Seams` so the API and the worker share one
  fetcher (still the recording mock — **no network egress**). New `source_pdp_link`, `source_watch`,
  `watch_run` and `notification` tables (migration 0024); new watch/notification/flesh-out/supersede
  routes. Refs #98.
- **Source-usability judge (config seam) + field binding, no metafields by default (M8 unit 2):**
  the step after ingest — binding a source's facts to a PDP's fields, **safe by default** (spec 01
  §16.3, ADR 0003 decision 2, issue #97). The **source-usability judge's thresholds are a config
  seam that reaches the running app** (`pdpd.sources.config.UsabilityThresholds`): the prose-length
  and named-column floors are read per instance from `<data-dir>/config/source-usability.json` and
  handed to every ingest, so Ry retunes them post-prototype with a config edit and a restart — not a
  code change and a redeploy. They default **lenient**, so a real source is rarely fought.
  **Field binding** relates a source's facts — its identifiers, its named fields, **and the columns
  of its rows**, which is all a multi-row manufacturer spreadsheet has — to writable PDP fields: a
  part number → the description, fit/inclusions → bullets, a meta field → the SEO description. The
  **user confirms each, one or two at a time**; there is **no bulk auto-bind** — a proposal is inert
  until confirmed, and the batch size is a **cap** the HTTP boundary refuses to exceed (422), not a
  default a client can raise. Every confirm is guarded: a binding may target **only a writable
  field** (**never the title**) that the user has **actually mapped** — an unmapped or read-only
  target, or a fact the source lacks, is refused with a machine code (D-023). "Never the title"
  also holds where pdpd *reports* and *asks*: the bindable set is intersected with the writable
  fields, so the required `title_readonly` mapping every onboarded store carries is neither listed
  in `bindable_fields` nor named to the model as an allowed target. **Metafields stay off
  by default:** discovery *offers* a store's metafields to populate the picker, but a mapped field
  whose platform address is a metafield is **proposable only if the user designated that address and
  the admission gate admitted it** — so with none designated the binding path reads **zero**, no
  matter how many the store has, and designating one is what makes it readable. Metafield-ness is
  the **platform's own declaration** (`Capabilities.native_addresses`), never an address-shape guess:
  Shopify's `seo.title` / `seo.description` are dotted *native* fields, and a shape heuristic
  mislabels them. A designated metafield the platform will not serve (WooCommerce `_`-protected,
  BigCommerce cross-app) is admitted only through a **narrow manual/whitelist fallback**
  (`field_mapping.manual_value`), and only because it is designated. The **model tier follows ADR
  0003's cascade**: the free heuristic decides every fact it recognizes, only an unrecognized fact
  escalates, and then as **one** call for the batch — **cached** per store on the source + question
  (`binding_ask_cache`, so refreshing the screen costs nothing) and **recorded on the usage stream**
  as a `usage_event` (spec 10). That row is a **record, not a gate** — D-022's spend caps read the
  credit ledger's `meter_debit` rows, which this path does not write, so **no cap brakes a binding
  ask today**; gating it is an open call. A strict-JSON reply re-routes the pairing and the
  proposal records which
  tier decided it; the stub's non-JSON reply leaves the heuristic standing, and a model can never
  name a field the user did not map. The user **marks which source is the manufacturer**
  (`external_source.is_manufacturer` — store-scoped and unconstrained; nothing yet relates a source
  to a product). New `source_field_binding` and `binding_ask_cache` tables + the two column additions
  (migrations 0022, 0023). Refs #97.
- **External-source ingest — attested URL, spreadsheet, judged PDF, no crawl (M8 unit 1):** the
  first rung of the external-source add-on (spec 01 §16.1–16.2, ADR 0004, issue #96). Three source
  kinds ingest behind **one interface** (`pdpd.sources.ingest.ingest_source`): a **spreadsheet**
  (CSV/XLSX, preferred — stdlib `csv` + `openpyxl`, read-only, no macros), **one attested product
  URL** (fetched **directly, exactly once**, parsed **JSON-LD → embedded platform JSON → DOM** over
  that single document — never crawled), and a **PDF** (born-digital via **pdfplumber**, MIT/
  license-clean — **not PyMuPDF/AGPL**). The legal posture is load-bearing, not decoration: a
  **Terms attestation is required before any ingest** — refused up front with no fetch or parse, and
  its copy is a **placeholder pending counsel** (#8), flagged as such so no surface renders it as
  settled; a **source blocklist** (social/search/marketplaces) and a **no-crawl gate** (homepage/
  section/discovery inputs) each refuse **before any outbound request**, honestly linking only the
  legal workarounds (authorized-dealer access, export/print → upload, or "give the exact product
  URL"). The **source-usability judge** is heuristics-first (an identifier, or a name + real prose,
  or a multi-column table → usable) with the **model tier only for the ambiguous middle**, through
  the stub `ModelGateway` — an uncertain verdict **flags to needs-review**, never silently passes.
  An **unparseable (scanned) PDF is rejected up front**, not ground on; the priced OCR escalation
  (Mistral OCR) is a **stubbed go-live seam** that refuses rather than reaching the network. The one
  outbound fetch passes through a **fetch seam** whose build implementation is a recording mock with
  **no real network egress**, wrapped in a single-flight self-rate-limiter. Ingested sources land as
  **content-addressed** `external_source` rows (migration 0021) carrying the recorded attestation.
  Every outcome is a **machine-readable code + workarounds**, never a server-authored merchant
  sentence (D-023). Refs #96.
- **Anti-abuse guardrails, the usage dashboard, and the M7 acceptance flow (M7 unit 4):** the
  milestone's last rung and its proof. **Anti-abuse guardrails** now sit on every plan, free and
  paid alike (spec 06 §5) — a per-process, in-memory fair-use limiter (the login-lockout shape) on
  the two abuse-prone write paths, the AI-rewrite **NL turn** (per user) and **bulk-run open** (per
  store). They are a backstop, **not a second spend cap**: the thresholds are code defaults sized so
  no honest human hits one (240 turns/min, 60 opens/min), **Ry-editable** at
  `<data-dir>/config/guardrails.json` (the `auth.json`/`billing.json` seam), a malformed knob falls
  back rather than configuring a merchant-hitting zero, and a trip is **honest about being a pause**
  — **429** with a `Retry-After` header and a `fair_use_pause` code carrying the guardrail, scope,
  limit and window but **no money field** a client could mistake for the merchant's own brake
  (D-023). The client authors the merchant sentence, which names neither a limit nor a charge. The
  **M7 acceptance flow** drives one store up the whole ladder — **free → trial → paid → downgrade** —
  asserting on database rows at each rung: free holds 5 seats and clipboard publish but is refused
  paid publish **through the API** with no write scope on record; the trial is pulled with **no card
  taken** (empty ledger, `trial_used` set); the first run's estimate is the meter's own number; the
  second write authorization opens the paid path and **a theme scope is refused** (never requested,
  never accepted); a rebate credit funds a window identically to a purchase and **survives a month
  rollover** as balance; the trial expires to a downgrade that leaves **every version and ledger row
  byte-identical**; and a second trial is refused on the account. Refs #90.
- **The forecast doors' vocabulary sweep, both sides, and one register (issue #86):** the three
  breach doors were the last merchant surface rendering a server-authored sentence verbatim with **no
  vocabulary sweep on either side**. Now guarded like `BucketOrder`'s announcement is — a
  rendered-DOM sweep in the SPA acceptance test and a backend anchor
  (`test_the_forecast_door_headlines_are_written_in_merchant_words`) over the headline strings — and
  the register drift is fixed: the doors say **"your spending limit"** and **"a saved setup"**, the
  words the rest of the screen uses, never "your cap" or "a saved bulk action". Refs #86.

- **Trial ladder, downgrade, usage rebates, and never-expiring credits (M7 unit 3):** the
  non-purchase ways credit arrives, and the trial that precedes any of it. The **monthly usage
  rebate** is now a real mechanism — it measures a *closed* month's metered spend, rates it against
  a **Ry-editable ladder** (`<data-dir>/config/billing.json`, the same seam as `auth.json`), and
  credits the result as a `rebate` ledger row. The spec's ladder is an explicit placeholder, so the
  code **invents no numbers**: with no ladder configured the rebate is `not_configured` — no rate,
  nothing credited — and the API's rebate surface returns `configured: false` with **no rate on the
  wire** (D-023), so the placeholder is never rendered to a merchant as a decided price. A rebate
  credit **funds the live window's ceiling exactly as a purchased credit does** (issue #89): `rebate`
  moves from spend-netting to the funding side beside `purchase`, so a rebate and a purchase are
  **indistinguishable in spend behaviour**, both are gone from the ceiling the next window (the
  per-window brake, D-022), and both are **balance forever** — proved by driving a month rollover
  and asserting the balance is unchanged (credits never expire: there is nowhere to write an expiry).
  The award credits **exactly once** — a new partial unique index
  (`uq_credit_ledger_store_month_rebate`, migration 0020) makes a second award for the same
  store-month fail at the database, so a re-run of the month-close batch pays no one twice. The
  **trial** is confirmed *once per account forever*: the trialed store carries an indelible
  append-only audit row so it cannot be hard-deleted to reset the trial, the once-ever flag lives on
  the account, and a second store — or a re-connection — is refused; pull → consume → expire →
  downgrade destroys **zero rows** (asserted on the database). The **first bulk run** shows the cost
  estimate *before* the card — the estimate is produced with no credit purchase on file and equals
  `charge_micros(tier, pages)`, the same one arithmetic source the meter bills. **Pre-buy bundles**
  reuse M6's Stripe test-mode purchase path with a configurable discount that defaults to the ruled
  25% floor (`price_at_discount_micros(c, 2500) == pre_buy_price_micros(c)` for every `c`), so a
  larger-bundle rung only ever deepens the discount and the path is not forked. ADR 0010 is built
  consistent with and its status left `proposed`. Refs #89.

- **The second write authorization, scoped and theme-free (M7 unit 2):** the write connection made
  real and put in the ladder. It is a *separate, later act* — requested only when a merchant first
  publishes (the D-013 gate returns a **402**, never bundled into connect), authenticating as the
  **same store-email identity** the read connection did; a different identity is refused at the
  second gate and **stores nothing**, proved over the API. Scopes are now **structurally limited to
  the designated write surfaces**: each adapter declares the exact list it *requests*
  (`required_write_scopes` — Shopify's is `("write_products",)` and only that), a grant carrying any
  scope pdpd did not request is refused before the platform is touched, and **no theme-write scope
  is ever requested on any platform** — a build-time test sweeps the whole registry and fails the
  moment a theme scope appears, so hard constraint 3 is enforced by construction rather than by
  comment. The free **clipboard path is untouched** — it needs no write scope and a read-only store
  still renders, judges, and copies. A revoked or expired authorization **degrades honestly**:
  publish refuses with a *distinct, satisfiable* reason (`write_authorization_revoked`, not the same
  sentence as "never authorized"), the live page is proven byte-identical because the gate refuses
  before any adapter call, and re-authorizing restores publishing (the withdrawn row is refreshed in
  place, never doubled). Revocation is a real merchant capability (`DELETE …/publish/consent`),
  allowed even after a downgrade removed the publish entitlement — you can always take back what you
  granted. Per D-023 the payload carries reason **codes**; the client authors the words — and the
  402 branch of both `publishPdp` and `revertPdp` is now pinned by frontend tests that feed the
  **real** server strings and assert the merchant copy is client-authored, distinct for
  revoked-vs-first-time, and never the server sentence rendered verbatim. Refs #88.

- **Tiers, store-scoped seats, and the entitlement boundary (M7 unit 1):** what a tier *is*, what
  it *entitles*, and one place that decides. The tier lives on the **store**, never the account
  (spec 01 §19), so two stores under one account sit on different tiers at once and neither leaks
  the other's abilities — proved over the API, not asserted. `pdpd.entitlements` is the single
  authority: a pure catalog (free / trial / tier 1–3, the free band of **5 seats / 1 store /
  unlimited edits**, and the capability sets) plus a store-facing authority that resolves the tier,
  expires a trial **at read time** rather than by a sweep, and answers every gate. Endpoints hold a
  `require_capability` dependency and invent no rules of their own; the free tier's refusal is a
  server-side **403 on the request itself**, so a client that lies gains nothing — the acceptance
  test drives it with hand-rolled calls rather than through the SPA. Money is not duplicated: the
  tier's unit price and cap defaults are read from M6's table (`billing.pricing`), with `trial`
  priced and capped as tier 3 by rule and `free` carrying the dearest price it should never reach.
  Seats are store-scoped and the band refuses **before writing** with the limit, the current count
  and the remedies that would satisfy it (codes only — the client authors the words). A downgrade
  is the *same two writes* as an upgrade — one column and one audit row, with no direction branch
  for a cleanup to be added to — and the test reads every version, metric and ledger row out of
  Postgres before and after and compares them value for value; the append-only triggers of ADR 0002
  refuse the deletion independently, so "downgrade keeps everything" is structural rather than
  untested. Migration `0019` makes `store.tier` NOT NULL, defaulted to `free`, CHECK-constrained to
  the catalog, and a trial without an end date unrepresentable. Refs #87.

- **The bulk surfaces and the M6 acceptance flow (M6 unit 4):** the milestone made legible to a
  merchant. The setup wizard (target selection, the always-present autosave, named saved setups)
  with the **evidence gate** step — a page picked, an attestation the merchant *looked at it on
  their live store*, and a submit the server refuses without both; **range ordering, never
  definition** (there is no API call and no control anywhere in the SPA that changes what a range
  contains), with the size-fallback **announced as batches** rather than presented as a grouping
  pdpd found; the **forecast and the three doors**, shown only when a breach is actually predicted
  and carrying the same numbers the meter will bill; the always-visible **spend-today** indicator
  and the **Usage** section (spend today / month to date, against which limits, on what); the
  **staged-rollout progress** surface with the between-range stop, continue/stop controls, a live
  meter and a *"not reached yet"* column that never reports an untouched page as one that passed;
  the **review bucket** listed with a merchant-worded reason per page (authored from pdpd's measured
  outcome code, never the server's own sentence); and the confidence sample
  presented as a **sample** — the count out of the count published, the stratum that picked each
  page, and a standing sentence that the other pages were not checked. The vocabulary rule is a
  test rather than a review note, and it is enforced at **two** levels: `copy.test.ts` runs every
  exported sentence through a forbidden-word check ("judge", "agent", "commit", "deploy",
  "guarantee", "we verified", …), and — because that check only ever sees `copy.ts`, which is how
  three server strings reached the screen past it — the merchant-facing surfaces are swept again
  over their **rendered DOM**, driven by a test backend that answers with the server's real
  strings. Refs #78.

- **`GET /stores/{id}/bulk-runs/{run_id}/review` — the review bucket as a list, with reasons.**
  The run report has always *counted* these pages; a merchant routed to "issues they didn't know
  existed" (spec 01 §12.9) needs to know which pages and why. The list is read from the same
  `bulk_page_outcome` rows the count comes from, so the number and the list cannot disagree, and
  pages pdpd *tried and could not finish* are deliberately not folded in — a platform timeout is
  a failure the report counts, not a judgement waiting for the merchant. Refs #78.

- **The M6 acceptance test** (`backend/tests/acceptance/test_m6_bulk.py`) — one end-to-end bulk
  run over HTTP against a fresh per-instance Postgres, the mock platform, the model stub and the
  **test-mode** payment stub: the evidence gate blocking fan-out until a page is published and
  approved → ranges derived and reordered → a forecast that predicts a cap breach and offers the
  three doors → the pre-buy door walked for real (checkout → provider webhook → credit) and the
  breach gone because the *window's ceiling* moved → the run executing range by range and stopping
  between → **the worker killed mid-run and resumed with no double publish and no double bill** →
  a cap halt leaving a resumable saved bulk action → the confidence sample stratified and billing
  nothing → the review bucket listed → the judge escalation rate recorded and under the D2 ceiling
  on the fixture corpus. Refs #78.

### Fixed

- **The editor's routes disclosed any store's PDP body — no PDP-ownership guard (M8).** Every route
  under `/stores/{store_id}/editor/pdps/{pdp_id}/…` proved *membership* on the path store but never
  proved the path `pdp_id` belonged to it, and the service's version read (`_live_version`) carried
  no store filter — so any authenticated member of any store could read any other store's live PDP
  body by supplying its UUID. Measured over HTTP against a real cluster, two real tenants: before,
  `GET /stores/{attacker}/editor/pdps/{victim_pdp}/load` returned **200** with the victim's body and
  `…/drafts` returned **200**; after, every editor route (`load`, `turn`, `undo`, `drafts` list,
  `draft` save, draft discard) returns **404**, exactly as `GET …/pdps/{B}/versions` already did, and
  a rejected load creates **no `wip_state` row**. Two layers, matching the watch path (#98): the
  `_require_pdp(store_id, pdp_id)` router guard on every route, **and** `load_pdp`'s version read
  routed through the store-scoped `loadable_version` so the data layer refuses a foreign UUID too,
  not just the router — each pinned by a test that fails when that layer alone is reverted (the guard
  removed makes `…/drafts` 200 again; the scoping reverted makes the service return the foreign
  session). A sweep of every other router found **no other route with the same shape**: each proves
  its sub-entity's ownership by store-scoping the lookup (`bulk`'s `_load_run`/`_load_action`,
  `media`'s `_get_owned`, `binding`/`watch`'s `_source_or_raise`, `free_publish`/`publish`/`revert`'s
  PDP checks, `metrics`'s existing `_require_pdp`, `stores`' seat lookup). Refs #102.

- **A free store could publish to its live storefront through revert (M7 unit 1).** `revert` is
  entitled on every tier by rule, and its target was resolved with no filter on version *kind* — so
  a saved **draft**, which the editor mints on the free tier, was a legal revert target, and
  reverting to one ran the real publish pipeline. Measured over the API on database rows: a store
  downgraded to `free` was refused `POST /publish/pdps/{id}` with 403 `capability_not_entitled` and
  then published the very same brand-new copy with 200 through
  `POST /pdps/{id}/revert`. The same path was also an **unmetered** publish on a *paid* store —
  `usage_event` and `credit_ledger` both stayed empty while a `kind='published'` row appeared —
  which is a breach of *exactly one credit event per published page*, since a revert bills nothing
  by rule. A revert target must now be a version that was **live** (`baseline` or `published`);
  a draft is refused 400 `not_a_revert_target` before any adapter call. Ry's ruling that revert
  stays entitled after a downgrade is untouched: reverting to a version that *was* live still
  works on every tier. Refs #87.

- **Pricing, caps and the metrics sale window read the tier the gates read (M7 unit 1).**
  `credits.store_tier` and the metrics worker's population refresh each read `store.tier` raw
  rather than resolving it, so an **expired trial** kept tier 3's $0.005 unit price, its $100 daily
  cap and the paid 2-year sale window while every entitlement gate already treated the store as
  free — pdpd's two halves disagreeing about what a merchant is on. Both now resolve through
  `entitlements.authority`, and the authority's docstrings no longer claim more than is true: the
  one place the raw column is still read is `store_entitlement_view`'s `recorded_tier`, which is
  reported and never decided on. Refs #87.

- **The Bulk edits tab is no longer a dead end on a store's *first* visit (M6 unit 4).** The same
  defect one step earlier than the evidence-gate one below, and worse: it needed only a **new**
  store. `GET /stores/{id}/bulk/autosave` answers `null` until an autosave exists, both step-1
  buttons are disabled without one, and the only writer of the autosave fired on a *change* of the
  selection — so a merchant who accepted the default (*"Every product page"*, the obvious choice)
  never wrote one and sat on step 1 of 5 with two greyed buttons, no matched-page count and no
  other control. Spec 01 §12.2 says *"there is always a last bulk action setup"*, so now there is:
  an empty read writes the default rule, which is the same PUT the first change would have made.
  The escape a merchant might have stumbled on is closed too — picking a kind that needs a value
  sent `{kind, value: null}`, which the server refuses with a 422, so the attempt produced an
  error banner and left them exactly where they were; that rule is now held until there is a value
  to save. Green before this because the test backend answered a populated autosave
  unconditionally: it now starts empty on request, which is the state every store is really in.
  Refs #78.

- **The refusals a stuck merchant reads are now written in the merchant's words (M6 unit 4).** The
  screens rendered the server's own sentences verbatim — *"this run has no verified **exemplar**:
  … before anything **fans out**"*, *"this run has no **buckets** … **derive its buckets** before
  starting it"* — every flagged word on this surface's own forbidden-word list, and "derive its
  buckets" naming an object and an action the interface does not have (the step is *Set the
  order*; the things are *ranges*). The vocabulary test only ever saw `copy.ts`. Fixed on both
  sides: each refusal now crosses the wire as a **code** (`blocked_codes`, position for position
  with `blocked_reasons`; `X-PDPD-Refusal` on the 409s) and the SPA writes its own sentence from
  the code — a refusal it has no wording for says exactly that rather than falling back to pdpd's
  own words or inventing a reason. The bucket plan's `announcement`, which the ordering step
  renders verbatim and which said *"pdpd split this selection by product type (3 **buckets**)"*,
  is reworded server-side and pinned by a vocabulary test over `derive_buckets` itself. The mock
  backend now answers with the server's **real** strings, so the tests can no longer approve a
  screen the server never produces. Refs #78.

- **The review list no longer puts pdpd's own words — including "judge" — on the merchant's
  screen (M6 unit 4).** The list rendered `ReviewPage.detail` verbatim, and `detail` is the
  pipeline's sentence for a log: *"so pdpd **bucketed** it instead of publishing to it"*, *"it
  shares 0.00 of its **element profile** with the evidence page"*, and, for a judge-blocked page,
  the literal `judge_blocked: …`. Rewording the server was not available — those strings are
  shared with the editor's publish surface — and would not have fixed it anyway: a reworded
  pass-through is still a pass-through. So the boundary moved to the surface, in the same shape as
  the refusals above: the review payload's `outcome` **code** is the contract, the SPA writes both
  the label and the explanation from it, and `detail` never reaches the screen. An outcome this
  build has no wording for says so outright rather than rendering the raw code. Refs #78.

- **"You stopped this run" is now read, not inferred (M6 unit 4).** The banner — the only place the
  surface says *"everything published before you stopped is live and charged for"* — was worked out
  from `state === "done" && some range has pages left`. That is false whenever the Stop lands on
  the last page of the last range: every range settles, so nothing is left over, and the merchant
  who stopped the run is shown a clean finish with the sentence they most need missing. The fact
  was already measured — `bulk_progress.stop_run` writes `stopped_by_user` at the transition, and
  it is the sole author of it — and `RunOut` simply did not carry it. It does now, the banner
  renders from it, and the inference is deleted. Refs #78.

- **The refusal path is walked end to end by a test (M6 unit 4).** `refusalMessage` — the whole
  client half of the refusal fix — was pinned by nothing: replacing it with `return fallback`, or
  with a hard-coded sentence carrying two forbidden words, left the entire frontend suite green.
  A 409 is now driven from the server through the mapping to the **rendered banner**, in both its
  branches (a coded refusal, and one carrying no code), asserting the merchant reads this
  surface's own sentence and never the response's `detail`. Refs #78.

- **The test backend stopped being kinder than the server (M6 unit 4).** The root cause of the
  above: `frontend/src/test/bulkServer.ts` invented gentler, merchant-worded review details than
  the pipeline produces, so every shipped test approved a review list nobody ever sees. It now
  answers with the server's real strings — pinned on the backend side by a unit test over
  `check_css_consistency` / `measure_divergence`, so the copy cannot drift silently — and the
  forbidden-word sweep runs over the rendered DOM of the rollout screen, the review block and
  every refusal banner rather than over source constants. Refs #78.

- **"A page pdpd errored on is not review work" is now a test, not a docstring (M6 unit 4).**
  `REVIEW_OUTCOMES` deliberately excludes `error` — a page pdpd tried and could not finish is a
  failure the report counts, not a judgement waiting for the merchant — and the surface lists every
  review page under *"pdpd decided not to write to these. Your live pages are exactly as you left
  them"*, which pdpd has not measured for a page it errored part-way through. Folding `error` in
  left the whole suite green. A component test now drives a real platform fault mid-run and asserts
  the page is counted as a failure on the report and **absent** from `/review`. Refs #78.

- **The Bulk edits tab is no longer a dead end at the evidence gate (M6 unit 4).** The shipped tab
  asked *"which page did you check?"* and had nothing to offer in reply: the candidate list was a
  prop nothing but a test ever supplied, so in the real SPA the control held one blank option and
  a submit that could never enable — ordering, the forecast, the doors, the rollout, the review
  bucket and the sample were all unreachable. The list is now the server's:
  `GET /stores/{id}/bulk-runs/{run_id}/evidence-candidates` returns the versions the gate itself
  would accept — published, still live, this store, **inside the run's approved scope** — so a
  page offered is a page `POST …/evidence` takes, and the page reads it for itself. A store with
  nothing published still live inside the selection gets that stated as the measured fact it is,
  with the way out of it, instead of a control it cannot use. The help text also stops offering a
  *"paste its address"* field that was never built. Refs #78.

- **The setup screen dates the count it is showing instead of claiming it holds now (M6 unit 4).**
  *"N pages match right now"* rendered `snapshot_size` — the count taken when the setup was saved.
  Reading the setup back re-resolves nothing, so a page that matched the rule after the save made
  the sentence quietly false: driven live, an eighth matching page left the surface still saying
  seven. `SavedActionOut` now carries `snapshot_resolved_at` (the snapshot's own `resolved_at`,
  measured, never invented) and the sentence reads *"N pages matched when pdpd last counted, on
  …"*. The number is unchanged and still worth showing; what changed is that pdpd no longer states
  a present-tense fact it measured in the past. The rule is still re-resolved when the run starts.
  Refs #78.

- **The rollout's central honesty claim is now pinned by a test that fails without it (M6 unit
  4).** *"Not reached yet"* renders the run's counted `remaining`, and the whole point of the
  column is that `size − published` is a different, dishonest number. Every shipped test passed
  with that fix reverted: the one asserting it read a fixture row where the counted and inferred
  numbers happen to be equal. The assertion now reads the **settled** range by column — 200 pages,
  198 published, 2 left for the merchant, **0** not reached — which is exactly the row where the
  two diverge, so the inference reports two pages as never reached when all 200 were, and the
  suite goes red. Refs #78.

- **A merchant whose spend is above their own limit is told what paid for it (D-022 / ADR 0010).**
  After a pre-buy, "spent $4.00 of your $2.00 limit" is correct — a spending limit brakes spend
  the merchant has **not already paid for**, so credit bought inside the window raises that
  window's ceiling by exactly what was bought. Rendered as a bare pair of numbers it reads as a
  broken product. Both money surfaces now render one sentence built from three **measured** fields
  (`spent`, `cap`, `funded` — nothing is derived in the browser): it states the two numbers, names
  the funded portion as its own thing, explains the limit by what it brakes, and says outright
  that **tomorrow the limit is back to the merchant's own number**. The last clause is the load-
  bearing one and is pinned by a test that fails on any wording implying the purchase raised the
  limit — it did not; it lifted one window's ceiling, once. Refs #78.

- **A bulk run's report lists every gate refusing it, not the first one found (issue #82, NB-2).**
  `_run_out` built its blocked reason first-wins while a comment beside it claimed *"the user is
  owed every reason"* — the "say only what is true" defect this project keeps enforcing, this time
  in prose no test pinned. Resolved in the direction the comment described, because it is also the
  better product: the gates (evidence, scope, plan-in-scope, plan-exists, exemplar-in-scope) are
  independent, so a merchant shown only the first satisfies it, presses Start, and is refused
  again by a gate that was already true when they were last told anything. `blocked_reasons`
  carries them all and `blocked_reason` is now that list's first entry — a summary derived from
  the full account rather than standing in for it — and the bulk surface renders the list.
  Refs #82.

- **A bucket plan no longer reads as if it disagrees with itself (issue #82, NB-4).** The plan
  announced *"pdpd stopped before URL shape, product type, vendor and template"* while
  `examined_dimensions` listed those same four as measured. Both statements were true of different
  things — coverage is read for every dimension, while the split search stops at the first usable
  one — but a surface rendering both looked self-contradictory. The two ideas are now two fields:
  `dimensions_considered` and `dimensions_not_considered` **partition** `dimensions_with_data`
  (renamed from `examined_dimensions`; `unavailable_dimensions` → `dimensions_without_data`), and
  the second is exactly the set the announcement means by "stopped before". The UI labels them as
  the different questions they are — *"pdpd looked at"*, *"pdpd stopped before"*, *"pdpd has no
  information about"*. Refs #82.

- **A range the run ended inside stops claiming a worker is on it (carried from M6 unit 2).** A
  Stop pressed mid-bucket — and a spend-cap halt — returned without touching `bulk_bucket.state`,
  so the row went on saying `running` for a run that had been over since the merchant clicked, and
  every later read of the progress surface repeated it. The worker now parks the bucket where it
  puts the claim down: `running` → `paused`. Not `done` (its unreached pages have no outcome, and
  a merchant reading "done" would take the range for complete) and not `pending` (that would erase
  the pages it did publish). The surface labels it *"Stopped partway"*. Refs #78.

- **The `_credit_events` test helper no longer under-checks the "a revert costs nothing"
  guarantee:** the helper's docstring claimed to collect *credit* events while its query filtered
  `kind == 'publish'` only, so a path that began billing a revert under `model_call`,
  `platform_call`, `judge` — or, now, under `credit_ledger` — would have satisfied a "zero credit
  events" assertion while charging the merchant. **Both** remedies the issue offered are applied:
  the helper is renamed `_publish_meter_events` with a docstring narrowed to what it actually
  queries (honest at the call site), **and** a new `_billable_ledger` helper measures the whole
  billable surface — every `usage_event` kind and every `credit_ledger` kind, grouped — which the
  single-page and bulk revert assertions now snapshot before and compare after. A revert that
  started emitting *any* billable event turns the suite red instead of leaving it green.
  Refs #62. Refs #77.

- **Stop now stops a run inside the bucket it is publishing, and the worker cannot erase it (M6
  unit 2):** `POST …/bulk-runs/{id}/stop` is offered on a `running` run, but the worker never
  re-read the run's state inside its per-page loop and both of its terminal writes were
  unconditional. Measured on database rows: a Stop committed mid-bucket landed (`state=done`), the
  worker published and **billed two more pages after it**, then wrote the state back to
  `paused_between_buckets` — an ended run, in flight and continuable again — and overwrote
  `run.totals`, destroying `stopped_by_user` and `planned`, the only durable record that a human
  stopped the run. Buckets are not small (`DEFAULT_TRANCHE_SIZE = 250` is only the fallback; a
  tag/template bucket over a real catalog is tens of thousands of pages), so the window was an
  unbounded number of live-store writes and credit events after the merchant said stop. The worker
  now re-reads the run's state before every page and puts the claim down when a human has ended the
  run, and its `paused_between_buckets` / `done` writes are one guarded compare-and-set against
  `state = running`, so a stop committed by another session can never be overwritten. The page
  already in flight finishes — abandoning it mid-page would leave a storefront field written with
  no version and no meter event behind it — so the bound is one page, and that page is billed
  exactly once, as always. **And that page is counted:** `stop_run` reads its counts at the instant
  the stop commits, which is *inside* the page still in flight, so the snapshot it writes is short
  by exactly that page — measured on rows, a stop on a bucket's first page left the run row saying
  `published: 0` against one `bulk_page_outcome` row and one `usage_event`, and on its third page
  `published: 2` against three and three. Nothing rewrote it afterwards, because the guard above
  correctly refuses the worker's terminal write on a stopped run. The worker's stopped exits now
  rewrite the **counted columns only**, from `bulk_page_outcome` — the same rows the run report and
  the meter read — while `state`, `stopped_by_user` and `planned` stay exactly as the human's stop
  wrote them. Not user-visible today (no endpoint returns `run.totals`; `GET …/report` recomputes
  from the ledger), but it is the run's permanent record, and #77 reconciles the cost forecast
  against it. Refs #76.

- **A run can no longer start with an empty plan and become unpublishable (M6 unit 2):** confirming
  a moved scope drops the bucket plan (it described the old set — correct), but the run report then
  said `can_fan_out: true`, `start` answered 200, and the run sat `running` with zero
  `bulk_bucket_member` rows — unplannable ever after, because the plan lock closes at `running`.
  Reached from an ordinary click sequence, with no signal. Unit 1 deliberately left *"must a run
  have a plan?"* open; **the answer is yes, and Start refuses without one** — checked at the
  fan-out chokepoint, not in a route, so no future caller can skip it. Deriving the plan implicitly
  at Start was rejected: bucket **order** is the user's one decision about a plan (pdpd defines the
  buckets, the user orders them), and a plan derived by the Start click would be published in
  pdpd's default order without the human ever seeing it. The refusal is satisfiable by
  construction — a run that has not started is in a plannable state — and the run report carries
  the same reason plus `bucket_derivation_required`, so the UI can point at the door before the
  click. Refs #81.

- **The evidence must be a page the run will actually publish to (M6 unit 2):** an exemplar outside
  the run's approved scope proved the treatment on a page the run would never touch — and, since
  the buckets' default order is rising uncertainty *measured against the exemplar's template*, it
  anchored the plan to that page too. `approve_evidence` now refuses an exemplar the run's scope
  does not cover, at the moment the evidence is supplied (where the user can simply pick another
  page), and confirming a scope that would drop the evidence page out is refused with both ways
  out named. Carried forward from #75's verification. Refs #76.

- **Bucket derivation is behind a real per-store rate budget, and says so honestly when it runs out
  (M6 unit 2):** `_adapter_for_store` built an adapter with **no** budget, so an interactive
  derivation over a large selection could spend a store's whole platform allowance — and
  `RateBudgetExceeded` / `AdapterError` escaped the route as unhandled **500**s. The route now
  builds its adapter with an interactive budget and answers **503** ("try again in a moment", the
  true and actionable statement) or **502** when the platform will not answer, writing no partial
  plan either way. The workers likewise default to a real depleting per-claim budget instead of an
  unlimited one; every handler already treats exhaustion as *slow down*. Carried forward from #75's
  verification. Refs #76.

- **A bucket finding now says how much data it rests on (M6 unit 2):** a dimension counted as
  "examined" as soon as **one** page in the selection carried a value, which is thin grounds for a
  statement like *"tags did not split this selection"* — one page in ten thousand reads exactly
  like ten thousand in the announcement. The plan now carries the **counted coverage** per
  dimension and the announcement states it inline ("tags (3 of 480 pages)"), so the merchant reads
  how strong the finding is instead of being asked to assume it. Carried forward from #75's
  verification. Refs #76.

- **The bucket plan is part of what the human approved (M6 unit 1):** the scope gate compared the
  selection rule's **re-resolution** against the run's approved set — but what decides which pages a
  run touches is the **persisted bucket plan** (`bulk_bucket_member`), which is written once at
  derivation and then locked, and nothing reconciled the two. So a page could drift *into* the
  selection, be written into the plan by an ordinary click on *derive buckets*, and drift back
  *out*: the re-resolution then matched the approval exactly, the gate went quiet, the run started,
  and the locked plan named a page nobody signed off on. No adversary and no unusual sequence
  required — a title edit on the store is enough. Two guards now stand where one did.
  **Derivation cannot admit an unapproved page:** buckets are derived over
  `approved_scope(run) ∩ re-resolution`, so a transiently selected page never enters the plan.
  **Fan-out asserts the plan it will actually walk:** `begin_fan_out` checks the persisted
  `bulk_bucket_member` rows against the approved scope, and the run report shows the same reason
  before the user clicks *start*. The check is a **subset** rule with a staleness clause, never
  equality — a plan *smaller* than the approval is inside the human's sign-off and is not blocked,
  which is exactly the removals-only case that deliberately starts without a re-confirmation. A
  planned page the rule no longer selects is refused as **stale**, which finally makes
  `bulk_setup`'s own promise — *a catalog that lost products must not be published to ghosts* —
  true of the plan and not only of the rule. Both refusals are **satisfiable and specific**: they
  name re-deriving the buckets, a click the user already has, and past the planning states (where
  the plan is locked and cannot be re-derived) pdpd says that instead of asking for something it
  would refuse. Component tests replay both drifts end to end over HTTP and assert against the
  persisted rows, and a fourth asserts the removals-only case still starts with no scope
  confirmation anywhere in it, so neither the hole nor an over-correction can return quietly.
  Refs #75.

- **The bucket announcement states what pdpd did, not a ranking it never made (M6 unit 1):** a
  derived plan announced the chosen dimension as *"the catalog's clearest natural break here"* — a
  comparative claim across six dimensions, of which pdpd typically measured two and *looked at*
  only the ones up to the first that worked (the search stops at its first hit; collection
  membership it cannot read at all, #80). The announcement now names the dimension it split by and
  the procedure that chose it, the dimensions it tried first and the measured reason they were not
  usable, the ones it has no data for, and the ones it stopped before — with no claim about how
  those compare. Same rule the size-fallback copy already followed: a finding only about what was
  measured. Refs #75.

- **Cross-milestone hand-offs land on what they named (M5 hardening, unit 2):** both links between
  the metrics tracker and the Version Manager accepted an identifier and threw it away, so a button
  that promised *"open this version"* delivered a tab switch. **Editor/tracker → Version Manager:**
  the shell dropped the `pdpId` outright and carried the version id as a React `key`, whose only
  effect was to force a remount — the merchant arrived on the unfiltered list. `VersionManagerPage`
  now takes a real `focus` prop (PDP + optional version), expands that page's history on arrival,
  and opens the version dropdown **on the handed version** rather than on whatever is live; an id
  the store does not hold falls back to the live version instead of faking one. Because the list
  is **paged** (50 rows, most-recently-changed first) and this surface has no pager, expanding a
  row was only ever possible for a page that happened to load — and the pages metrics attribute
  numbers to are precisely the ones that sort off it. A new
  `GET /stores/{store_id}/changed-products/{pdp_id}` returns that **one row by id** (a page pdpd
  never changed is a 404, never an invented row), and the surface pins it to the top of the list,
  labelled, so the hand-off lands on the page it named at any list size. The list caption now says
  *"Showing N of M changed products"* whenever the loaded page is short of the total, instead of
  counting rows the merchant cannot see. **Version Manager → metrics:** `onOpenMetrics` was wired
  as `() => setWorkspace("metrics")`, dropping the `pdpId` even though the tracker already held
  the `selected` state that opens the detail panel — the id now reaches it, so *"see this page's
  numbers"* opens on that SKU. Focus is **one-shot**: navigating the workspace tabs by hand clears
  it, so a hand-off cannot keep re-expanding a page — on a by-then stale, non-live version — every
  later visit. Component tests assert each direction arrives **focused**, including from off the
  loaded page, so dropping an identifier again fails the suite rather than quietly degrading into
  navigation. Refs #72. Refs #66. Refs #57.

- **The metrics tracker reports a population it actually counted (M5 hardening, unit 1):** three
  places where the metrics surface — or its own tests — stated something nobody measured. **(1)**
  The tracker's footer read *"Showing N of M tracked SKUs"* with `M` taken from the length of one
  API page, so a 5,000-SKU store confidently read *"Showing 200 of 200"*. `GET /stores/{id}/metrics`
  now returns a **measured `total`** (a `count(*)` over the same per-store, per-window predicate
  the page reads) plus `has_more`, and the footer states the counted population; when the
  store is larger than one load the surface says so outright and warns that sorting, filtering and
  search apply to the loaded rows only — a fabricated **count** is the same defect class as a
  fabricated `0%`. **(2)** The flat/negative Δ threshold lived in two places: the cell rendered
  `|Δ| < 0.05` as `0.0%` while the filter rules tested the raw value with a strict `< 0`, so a row
  shown as flat could turn up under *"is negative"*. Both now go through one `deltaDirection` in
  `frontend/src/metrics/delta.ts`, so the display and the predicate cannot disagree about the same
  number. **(3)** The M5 acceptance test's *"never zero-filled"* assertion could never execute — the
  fixture writes every raw field on every row — so the milestone's own lens claimed a check it never
  ran. A `PatchyReportTransport` now models a platform that *declares* `sessions` and withholds it
  from half the rows, and the test counts its own firings so the guard cannot go vacuous again.
  Refs #71. Refs #66. Refs #62.

### Added

- **The meter, the spend caps, the breach forecast, the confidence sample, and credit purchase
  (M6 unit 3):** money (spec 01 §12.4/§12.7/§12.8 + §15, spec 03 §5, planning 05). Five things
  land together because each of them is only true if the others are:
  - **One credit event per PDP successfully published in a bulk run — never zero, never two.** The
    `credit_ledger` debit is written in the **same transaction as the version commit**, beside the
    row it names, so a worker killed anywhere leaves a page either published-and-billed-once or
    not-started-and-not-billed. Never-two is enforced three times over: the per-page
    `bulk_page_outcome` anchor a resumed run consults, the shared transaction boundary, and a
    partial unique index on `(store_id, version_id) WHERE kind = 'meter_debit'` that refuses a
    second debit even if the first two were wrong. Measured under a killed-and-resumed claim:
    12 published pages, 12 outcome rows, 11 debits and 1 sampled page — no page twice.
  - **`credit_ledger` is append-only and credits never expire.** Append-only is a database trigger
    (`UPDATE`/`DELETE` raise), not a convention, so a balance can only ever be re-derived by adding
    rows. There is **no expiry column and no sweep** — the ruled promise (planning 05 §4) is kept by
    having nowhere to write an expiry, and a test fails if a future migration adds one.
  - **Spend caps are the merchant's brake, never null and never zero.** One `spend_cap` row per
    store, seeded from the tier defaults on first read (so a store that never opened settings still
    has one), `> 0` CHECKs on both columns, and removal as the explicit recorded `caps_removed`
    flag with who and when.
  - **A cap breach is predicted, never hit.** The forecast and the meter call the *same* function —
    `pricing.charge_micros`, integer micro-USD, never a float — so *"the pre-flight estimate and the
    cap forecast are the same numbers"* (§15) is a property rather than two code paths agreeing.
    A predicted breach offers the three doors of §12.4 (pre-buy at 25% off · run to the cap with the
    remainder returned as a **named saved bulk action** · save and go get approval), each carrying
    measured numbers. In flight the worker asks the ledger, between pages, whether the *next*
    page's charge fits the remaining headroom — never whether the total has been exceeded — so the
    run halts at `stopped_at_cap` one page short with no half-published page. Measured with room
    for exactly two pages of four: two published, two untouched on the storefront, spend equal to
    the cap and never over it, and a remainder saved action carrying the run's own approved rule,
    exemplar and a measured cost estimate.
  - **The confidence sample bills nothing — zero credit events, not a debit and a refund.**
    Membership is decided **inside each page's own publish transaction**, with the judge's verdict
    in hand, so a sampled page's debit is simply never written. Stratified on measured signals with
    stated policy lines (judge near-misses, large diffs, top-revenue SKUs, one per bucket/template,
    a couple seeded-random), each sampled page recording **which** stratum chose it; the report
    also names the strata that contributed **no** page — stated plainly as absence, because pdpd
    does not record whether a stratum found nothing, spent its quota, or was never reached before
    the sample filled. The two coverage strata (per bucket, per template) are deliberately
    unquota'd and take precedence over the signal strata, which is measured rather than asserted.
    Bounded twice — ~25 and never
    more than a tenth of the run's plan — so it never grows with the batch and is never *the* batch.
    Resume-safe: the sampler is rebuilt from the sample rows the run already has.
  - **Stripe credit purchase, TEST MODE ONLY.** Checkout behind a payment seam (the stub gateway
    runs locally and in the suite — no key, no network), and a webhook whose **signature is the
    authentication**: HMAC over `"<t>.<raw body>"`, constant-time, with a replay window. A bad or
    stale signature is 401 and stores nothing; a replayed delivery — which the provider sends by
    design — is an idempotent 200 that credits nothing twice. A live key or a live-mode event is
    refused outright.
  - **Forecast-vs-actual reconciliation, read from the ledger.** `GET …/bulk-runs/{id}/reconciliation`
    compares two independent records — `credit_ledger` and `bulk_page_outcome` — against one exact
    identity: *published = billed + sampled + (the evidence page, if the run carried it)*. It agrees
    for a run a human **stopped** as well as one that ran to the end, which is what makes M6 unit 2's
    stopped-totals reconcile checkable rather than merely written down.
  - New surfaces: `GET /stores/{id}/billing/usage`, `PUT …/billing/caps`,
    `POST …/billing/caps/remove`, `POST …/billing/credits/checkout`, `POST /billing/webhooks/stripe`,
    and `GET …/bulk-runs/{id}/forecast` · `…/reconciliation` · `…/sample`. Migration
    `0018_money_ledger_caps`. Refs #77.
  - **From the unit's independent verification, round 1** — three statements corrected and three
    behaviours pinned by tests that fail when they are reverted (each counterfactual run):
    a stale comment claiming the worker writes a *rebate* at a user stop (no rebate is written
    anywhere, and the sample is decided online, not drawn at the stop) is gone; the sample's
    `strata_unmeasured` — documented as *"strata pdpd had no data for"* while, on this unit's own
    twelve-page run, five strata were reported that way with twelve pages of measured diffs and
    judge tiers behind them — is now `strata_absent` and says only what it computes; the sampler's
    claim that *"each stratum has its own quota"* is corrected to the signal strata, which is what
    it was ever true of. Newly protected: **stop is refused on a cap-halted run** (restoring
    `stopped_at_cap` to `STOPPABLE_STATES` now fails the cap test); **the debit and the version
    are one transaction** (a debit made to fail leaves no version, no outcome row and no ledger
    row — moving the debit into its own commit fails it); **a hand publish appends no credit
    ledger row** (the whole billable ledger is snapshotted across one, so dropping the bulk-only
    qualifier fails the M4 acceptance run); and **coverage is unquota'd** (quota-checking it fails
    the new unit test). Refs #77.
  - **From the unit's independent verification, round 2** — the pre-buy door now *does* what its
    headline says, and four comments that described money nobody wrote are gone. Measured before
    the fix: with room for two pages of four, the door quoted the shortfall, the merchant paid it
    in full, and **nothing changed** — the re-forecast predicted the same breach, and the run still
    ended `stopped_at_cap` at two of four. A purchase moved only the balance, which nothing in the
    publish path reads. **A cap now brakes spend the merchant has not already paid for:** credit
    bought inside a cap window raises that window's ceiling by exactly what was bought
    (`headroom = max(0, cap + funded − spent)`), so the shortfall the door quotes and the credit it
    sells are one quantity rather than two that never meet. `spent_micros` is untouched by funding
    — "spent today" stays what was actually published — and the funding is exposed on both surfaces
    that show a cap and a spend, so `cap − spent` is never mistaken for the headroom the run obeys.
    Pinned end to end by `test_the_pre_buy_door_delivers_the_run_it_promises`, which pays through
    the real checkout-and-webhook path and then asserts the run: drop the funding term and it fails
    three ways (breach still predicted, run `stopped_at_cap`, two pages handed back). Separately,
    four comments stated that a hand publish *"billed once already"* or could spend against a
    store's cap; this branch's own new test proves a hand publish appends **no** credit-ledger row
    at all (it is paid for by the subscription), so the comments now say that — the evidence page
    carries no credit event whatsoever, which is *why* the reconciliation identity counts it as its
    own term. The dead `uq_credit_ledger_run_rebate` comment, which described the sample as
    *"settled once"*, is corrected in the same pass: nothing writes a rebate, because a sampled page
    is never billed in the first place. Refs #77.
  - **From the unit's independent verification, round 3** — the two most load-bearing docstrings in
    the enforcement path still said *"the ledger never crosses the cap"*, a sentence the pre-buy
    fix made false and the branch's own test disproves (cap two units, four units spent, by design).
    The arithmetic is correct and unchanged; the sentences were wrong, and now say what is true:
    **the ledger never crosses the window's ceiling, `cap + funded`** — a cap brakes *unfunded*
    spend, so the merchant's own number is crossed only by spend they have already paid for. The
    window-scoping of that funding term — ADR 0010's entire stated cost, and the only thing keeping
    a pre-buy from permanently raising every future cap — was **held by no test**: deleting the
    window predicates from `purchased_credit_micros` left 101 tests green. It is now pinned by
    `test_pre_bought_credit_funds_only_the_window_it_was_bought_in`, which measures that a purchase
    stamped yesterday funds neither today's daily ceiling nor April's monthly one, so tomorrow's
    daily headroom is `cap − spent` again — and which fails on exactly that deletion. Finally, the
    *"sample rebate"* fiction removed everywhere else survived in a shipped test that justified
    itself with a scenario that cannot occur (a sampled page has no debit to consume a cap with)
    and a fabricated `reference="confidence_sample"` row shape no code path writes. The behaviour
    under test is kept and the justification now states what it measures: a `rebate` frees the
    headroom the charge it returns consumed, on a kind with **no writer today**, guarded
    structurally. The same slip in `credits.py` — netting justified *"because a future correction
    is an `adjustment` row"*, when `adjustment` is excluded from `_SPEND_KINDS` and moves no cap —
    is corrected with it. Refs #77.
  - **From the unit's independent verification, round 4** — the halt predicate that *is* the unit's
    headline claim was held by no test. `_halt_at_cap`'s docstring says the check asks whether the
    **next page's charge fits** the remaining headroom rather than whether the ceiling has already
    been crossed, but the only test of it set the daily cap to exactly two pages' worth — at a whole
    multiple of the page price, *"the next charge does not fit"* and *"the headroom is gone"* fire on
    the same page, so the test could not tell the property from its negation. Measured: weakening the
    predicate to `headroom <= 0` left the whole money file green (10 passed). Caps are not multiples
    by construction — `daily_micros` is any integer ≥ 1, and a cap that is a whole multiple at one
    tier's page price is not one at another's, while caps persist across tier changes. Now pinned by
    `test_a_cap_that_is_not_a_whole_multiple_of_the_page_price_still_stops_one_page_short`, which
    sets a two-and-a-half-page cap and asserts the ledger stops at two pages and never crosses the
    daily ceiling; under the `headroom <= 0` weakening it is the only failing test in the file. No
    code changed — the shipped predicate was already correct. Refs #77.
  - **From the unit's independent verification, round 5** — the money invariant's own test carried a
    docstring stating a measurement nobody can reproduce.
    `test_a_killed_run_bills_each_published_page_exactly_once` claimed that dropping the
    `settled_pages` consult *"was run"* and sent *"the debit count to 6 against 4 published pages,"*
    failing both of its asserts. Verification ran both literal readings of that mutation and got
    neither number: the run never reaches `done`, so the test fails earlier, at the state assert, and
    the double-billing it describes is not merely unobserved but **structurally impossible** —
    `record_outcome` inserts into `bulk_page_outcome` under the unique `(bulk_run_id, pdp_id)`, so a
    re-walked page's version, debit and outcome roll back together and cannot leave a second debit.
    The docstring now states the guard it actually holds — the consult, and the constraint behind it
    saying the same thing — and hands the out-of-transaction counterfactual to
    `test_the_meter_event_and_the_version_commit_are_one_transaction`, which holds it directly.
    Prose only: no behaviour, assertion or test changed. This is the honesty rule applied where it is
    easiest to skip — *pdpd never states a number or a finding it did not measure, in a docstring any
    more than in the UI.* Refs #77.

- **The staged rollout engine (M6 unit 2):** the fan-out half of bulk (spec 01 §12.6–12.9). A
  started run is a **queued job that publishes one bucket and stops**: the between-buckets pause is
  the worker's shape, not a flag, so *"stop between buckets for the user's look at catalog scale"*
  is structural — the run goes `paused_between_buckets`, and **continue** re-enters through the
  same gates as **start** (a pause is a look, not a standing permission) while **stop** closes the
  run keeping its plan, its bucket order and every outcome it recorded. The fan-out walks the
  **persisted plan** — buckets in `user_order`, pages from `bulk_bucket_member` — and never
  re-resolves the selection rule mid-run, so unit 1's approved record stays the work order. Per
  page, in the spec's order: **pre-flight read** → **CSS-consistency check** against the template
  the evidence was verified through (a mismatch is **bucketed, not forced**) → **divergence check**
  (a page *wildly different* from the evidence page is **flagged and skipped** into the review
  bucket, with the numbers pdpd measured and the line it compared them against) → the candidate
  from **the editor's own turn pipeline** (fence-and-mask, verified re-injection, class-emission
  bound — bulk gets no weaker guarantees than a hand edit because it runs the same code) → the
  **paid publish sequence** (judge → field-scoped push → read-back → version commit), by calling
  `publish_pdp`, because *"no adapter may shortcut the sequence"* would be a slogan if the fan-out
  had one of its own. **Exactly one credit event per successfully published page, across worker
  death.** Every page ends in one `bulk_page_outcome` row, and that row commits **in the same
  transaction** as the version, the judge report and the publish meter event it anchors — so a
  killed worker leaves a page wholly done or wholly not started, and a resumed run reads the ledger
  before touching anything (the unique `(bulk_run_id, pdp_id)` is the backstop). A component test
  kills a worker mid-bucket, re-drives it, and counts versions and meter rows per page. **Platform
  pressure slows the run rather than burning the budget on retries:** the worker reserves a
  measured per-page call allowance and stops *between* pages when the store's budget cannot carry
  another one, parking the job with its resume cursor for the queue's cooldown — so a throttle
  never becomes a page-level `error` that the ledger would then refuse to retry. The **run report**
  counts published / skipped / failed **by bucket from the outcome rows** (never from a tally),
  routes the user to the review bucket, and carries the **judge-tier split measured per page**
  (`bulk_page_outcome.judge_tier`, new): the D2 economic claim is read off real run data, and the
  tier-1-only rate is **absent, not 100%**, until something has been judged. **The evidence page is
  never published to** — the human already published and verified it by hand, so re-running the
  treatment would apply the approved change twice *and* supersede the exemplar the rest of the run
  is authorised by. Refs #76.

- **Saved bulk actions, the evidence gate, and bucket derivation (M6 unit 1):** the setup half of
  bulk (spec 01 §12.1–12.3, §12.5; spec 03 §4). A bulk setup **auto-saves as it is built** —
  there is always a *last setup*, and exactly one, enforced by a partial unique index on
  `(store_id, created_by) WHERE status = 'autosave'` rather than by care — and may be promoted to a
  **named saved bulk action** holding its target selection (whole catalog · collection · URL pattern
  · title pattern), the exemplar as a **reference** (a published `pdp_version` id; nothing copies
  version content), the save-time resolved set and cost estimate. A saved action is **an intention,
  not a work order**: the rule **re-resolves at run time** and the run reports the honest diff
  (added/removed counts of rows actually read), so a catalog that moved since the save is published
  as it is, never as it was. **A run owns the scope it was approved over.** Because the setup keeps
  auto-saving, the row a run came from is not a stable record of anything: a run therefore copies
  the rule *and* a freshly measured page-id list **onto itself** when it is opened (a `CHECK` makes
  a run with no record of its approved set unrepresentable), and opening a run off the autosave
  freezes that autosave into its own record first — invisible to the user, never listed as a saved
  setup, not deletable. Editing a saved action after a run is open therefore cannot move that run's
  target set, and the added/removed diff is a statement about *the run*, not about a row that was
  rewritten underneath it. Fan-out then **refuses** when the re-resolution contains a page the
  approval never covered — any addition is material; a page that has *left* the selection is
  reported but does not block, since a smaller set is inside the sign-off — and
  `POST /bulk-runs/{id}/scope` is the satisfiable half: the user confirms the set as it resolves
  now (optionally against the count they were shown), which re-approves the scope and discards a
  bucket plan derived over the old one. A collection rule pdpd has not measured is **refused with a
  reason**, never resolved to a fabricated empty set. **The evidence gate is hard:** a `bulk_run` opens in
  `pending_evidence` and leaves it only with the full triple — an exemplar published version that is
  *currently live*, the user's explicit approval, and a verified-at timestamp — enforced in the
  service, at the single `begin_fan_out` chokepoint, **and** by a database `CHECK`, so a route that
  forgets the gate, a future worker, or a raw `UPDATE` all fail. Evidence that has gone stale (the
  page changed since it was verified, measured against the recorded content hash) **re-blocks**
  fan-out until it is re-verified — and **re-verification is a real path**, not just a refusal:
  posting the version that is live on the exemplar page *now* rewrites the whole triple and the run
  keeps the state it was in (a stale `running` run resumes running), so stale evidence never bricks
  a run. It opens only for evidence pdpd has *measured* as stale, never for a finished run, and only
  for a version **of the page that was already verified**, so it is not a back door for swapping the
  exemplar mid-run — the exemplar is the audit record of the human sign-off and the anchor the bucket
  order was derived against. A run that has left the planning states
  (`pending_evidence`/`approved`) **cannot have its buckets re-derived _or reordered_**: the plan is
  the record of a run in flight, replacing it would destroy the user's ordering, the per-bucket
  progress, and the `bulk_page_outcome.bucket_id` anchor exactly-once publishing resumes from, and
  `user_order` is the queue the fan-out walks, so rewriting it would move the cursor out from under
  work already done. **pdpd derives the
  buckets; the user only orders them:** natural
  breaks are tried in the spec's order (collection · tag · URL · product type · vendor · template),
  a dimension is usable only with full coverage and ≥2 values, and no usable structure falls back to
  size tranches **announced as such** — an announcement that names **only the dimensions pdpd
  actually measured for this selection**. Anything it holds no data for is reported as unavailable
  and carries no finding: pdpd ingests no collection membership yet (#80), so it does not tell a
  merchant their collections fail to split their catalog, having never read them — the same refusal
  `SelectionRuleUnresolvable` makes on the rule side. Buckets are disjoint and non-empty *by construction* —
  `bulk_bucket.size > 0` is a `CHECK` and `bulk_bucket_member` carries a unique
  `(bulk_run_id, pdp_id)` — and the default order starts at the exemplar's own bucket then rises in
  **measured** uncertainty (the fraction of a bucket's pages whose template differs from the
  exemplar's); when that is not measurable it is `null`, never a fabricated `0.0`. Migration `0016`
  lands `saved_bulk_action`, `bulk_run`, `bulk_bucket`, `bulk_bucket_member` and `bulk_page_outcome`
  — the last carrying the unique `(bulk_run_id, pdp_id)` a resumed run consults before touching a
  page, the anchor exactly-once metering will need. Refs #75.

- **Metrics tracker surface and the M5 acceptance flow (M5 unit 4):** the ROI numbers now have a
  screen. A sortable, filterable, windowed **metrics tracker** built on TanStack Table (ADR 0009)
  with the design-03 tokens, following the ruled sketch
  [`docs/design/references/sketches/metrics-tracker.html`](docs/design/references/sketches/metrics-tracker.html):
  identity columns kept narrow (choosable via a Columns dropdown) so the metrics read to the right,
  the ruled three metric columns (Revenue · Units · Visitors) each with a **Δ%** computed within the
  selected window, every column sortable both ways, a **rule builder** behind the Filter button, the
  three fixed hot filters (top 50 by revenue · biggest gainers · biggest decliners), and Δ% coloured
  with an up/down arrow — positive green, **negative theme coral, never red**. A **per-SKU detail**
  shows the irreplaceable pre-edit baseline beside each window's mirrored figures and the **version
  timeline**, linking straight into the M4 Version Manager; a window whose trailing interval spanned
  a publish says so and shows each version's live fraction rather than crediting one of them.
  Visibility stays **admin-by-default with per-user grants** surfaced in team settings and enforced
  **server-side** — a 403 from the API, never UI-absence. **Honesty is the surface's whole job:**
  a tracked SKU with nothing mirrored reads *not enough data yet*, a KPI the platform doesn't report
  reads *unavailable* **with the reason**, a zero baseline yields no percentage at all, and sorting
  keeps every gap at the bottom in **both** directions — an absence is not a small number, and there
  is no code path on this surface that turns one into `0%`. The **M5 acceptance test** runs the
  milestone end to end on a fresh test instance against the mock adapter: reports ingest → the R8
  population resolves on **both tiers** → an edit captures the baseline → publish → later
  (restated) reports ingest → the tracker shows the trailing windows, Δ% vs baseline and the version
  attribution — with the **fidelity assertion** that every mirrored figure equals the platform's own
  report exactly (revenue keeping its decimal string and currency) — and a free-tier SKU whose paste
  was never verified has no baseline and does not appear. New API fields: identity and tracked-reason
  on the store rollup rows, and the baseline identity plus the platform's declared-KPI record on the
  per-SKU detail. Refs #66.
- **Trailing windows, Δ% vs baseline, and version attribution (M5 unit 3):** pdpd now answers the
  number the whole product exists to prove — *did this content change earn anything?* (FR-7, spec
  03 §6). Per tracked SKU and trailing window (30/90/365), it computes **Δ% vs the pre-edit
  baseline** for each KPI, with exact `Decimal` arithmetic. The join from a metric to the version
  that earned it is **temporal**, via `live_from`/`live_until` (ADR 0002): an observation covers a
  trailing interval, and where that interval spanned a publish — or a revert — it is marked
  **mixed** (the platform's single window aggregate is never silently credited to one version),
  with the per-version live *fractions* reported as honest "split" evidence. **Honesty is enforced
  end to end:** a window or KPI with no current value or no baseline reads as *not enough data yet*
  (never a fabricated 0%); a KPI neither side supplied is absent, not zero; a genuinely-zero
  baseline yields no percentage (`baseline_zero`) rather than a divide. Metrics are an **admin
  surface by default** (spec 08 §6, R7 Q25): a new `require_metrics_visibility` gate lets an admin
  grant per-user access, enforced **server-side** — a regular member without the grant gets a 403
  from the API, and the grant is a real seat flag set via `POST
  /stores/{id}/team/{user}/metrics-visibility`, not a hidden button. **Scale:** a new
  `metrics_rollup` cache (a *derived* table, not a record — no immutability trigger) is filled by a
  **rollup pass** at the tail of the metrics ingest job, so the store-level ROI list is a single
  index range scan on `(store_id, window)` rather than an O(catalog) recompute; the per-SKU detail
  view recomputes live off the indexed mirror/baseline/version primitives. Both interactive shapes
  are proven index-shaped by EXPLAIN on a seeded corpus of thousands of tracked SKUs, with a
  negative control. New API: `GET /stores/{id}/pdps/{pdp}/metrics` and `GET /stores/{id}/metrics`.
- **Tracked-SKU population and metrics-baseline capture (M5 unit 2):** pdpd now records *who* it
  measures and captures the pre-edit ROI `t₀`, per R8 (FR-7, summary 01 R8). Two tables land beside
  the observation mirror. `tracked_sku` holds the population as **temporal membership intervals**:
  a SKU enters by opening an interval and leaves by having it **closed** (`until` set) — never
  deleted, never a silent rewrite of `reason`/`since` — so entry and exit are both a matter of
  record. The R8 rule is a pure function: **free** tracks a SKU sold in the trailing 30 days,
  **paid** in the trailing 2 years, and **every tier** tracks a SKU **published through pdpd**,
  sold or not — and that `pdpd_published` reason outranks `sold_window` when both hold, so a
  published SKU never leaves the population when its sale window rolls. A **population refresh**
  runs at the end of each metrics job (as sale windows roll), deriving the sale signal honestly
  from the ingested mirror — a positive sale in a window no longer than the tier lookback — and
  reconciling entries and exits without touching any captured baseline. `metrics_baseline` is the
  **pre-edit KPI snapshot** captured at first edit — before anything publishes — as the companion
  to M4's version-side (content) baseline: it is **captured once per PDP ever and immutable** (a
  DB trigger blocks UPDATE and DELETE), so the irreplaceable `t₀` is never recomputed or dropped.
  The snapshot records only the KPIs the platform declared *and* returned, per window — absent
  means absent, never zero-filled. The **free-tier honesty rule** is enforced directly: on free,
  only a **verified paste** (`provenance=verified_paste`) yields a baseline and a tracked SKU — an
  unverified clipboard copy creates neither. On paid, the baseline is captured at the publish
  pre-read and the SKU is tracked on commit. Refs #64.

- **Platform-report ingestion with exact-mirror fidelity (M5 unit 1):** pdpd now reads the
  platform's own per-SKU reports into an append-only `metrics_observation` mirror — and it is
  never the system of record for metrics (FR-7). A new `metrics` job kind pages the store's
  SKU-bearing PDPs through the adapter's `read_reports`, honoring the per-store rate budget, and
  is **resumable** (a flat batch cursor commits with each window/batch) and **idempotent per
  (SKU, window, source report)** — a unique constraint on `(pdp_id, window, source_report_id)`
  makes re-reading a window a structural no-op, so it can never double-count. Every observation
  records the **source report id** for provenance, with KPI values in a JSONB key-value bag so
  the paid KPI list stays cheap to change (R2). **Fidelity beats completeness, enforced at write
  time:** a KPI the platform did not *declare* (`capabilities()` / `supplied_kpis`) or did not
  *return* is simply absent from the bag — never interpolated, estimated, or zero-filled — and a
  missing window or an absent SKU produces no row at all ("not enough data yet" is a real state,
  not `0`). A **late platform restatement** (a report whose numbers change between reads) carries
  a *new* source report id, so it lands a fresh snapshot beside the old one: the mirror reflects
  the latest read while history is never mutated. `ReportResult` gained a `report_id`, and the
  mock Shopify adapter extends its D-014 knobs with report fidelity — a thinner-reporting shape
  (the BigCommerce/F2 degradation), missing windows, and a restatable report — so the ingestion
  path is tested against a faithful platform. Refs #63.

### Fixed

- **The test suite reclaims each instance's data directory the moment its test ends:** every
  component/acceptance test stands up a real Postgres cluster under its own `tmp_path` (spec 07
  §6), but pytest keeps a session's `tmp_path` trees on disk until later sessions prune them — so
  a full run piled up hundreds of ~40 MB clusters and **exhausted the CI runner's disk mid-suite**
  (`initdb`/the diag writer failing with "No space left on device", never a real assertion). An
  autouse fixture now `rmtree`s each test's `tmp_path` on teardown — set up first, so finalized
  last, after every cluster has already stopped — capping peak disk at the one or two clusters live
  at once instead of the whole session. No test behavior changes; the suite just stops accumulating.
  Refs #64.

- **The preservation judge now keys entities in prose-bearing wrappers (M4 unit 1):**
  `fence_and_mask` masks a hooked element only when it carries **no visible prose** — a wrapper
  holding both a JS hook and visible copy is prose, and its contents are the rewriter's to edit.
  That masking boundary is correct, but the judge keyed such a wrapper on **nothing at all**: it
  produced zero mask tokens, so `manifest(original) ⊆ manifest(candidate)` never saw it. Deleting
  a `<div data-widget="reviews" data-shop="acme">Customer reviews load here.</div>`, or stripping
  its hooks while keeping the copy verbatim, returned **`pass`** on a page whose reviews app would
  silently stop mounting. Unlike every #51 face — which sat inside a token the editing agent never
  saw — **this one was reachable by an ordinary rewrite**, because an unmasked wrapper is exactly
  what the model can edit. The manifest now emits one hard `hooked_wrapper` entity per JS-hook
  attribute (`data-*`, `aria-labelledby`, `aria-controls`) on every element the mask leaves in
  place, counted for multiplicity so two wrappers sharing a hook value are two obligations. The
  rule keys the **hooks, never the contents**, so rephrasing, merging, splitting or adding copy
  inside a hooked wrapper still passes; `aria-label` and `id` are deliberately excluded (a human
  label churns in an ordinary rewrite, and ids that matter are already asserted through reference
  and selector obligations). A **valueless** hook is keyed on its presence: `[data-reviews]`
  presence selectors and boolean theme attributes (`<details data-collapsible data-section-id>`)
  mount on the attribute alone, so keying them on their absent value would have left the same
  hole open — and asymmetrically, since the identical hook on a *prose-free* wrapper is masked
  and hard-fails through `mount_point`. Measured at **zero false-positive delta** across a
  24-case clean-rewrite corpus. Seven golden-set hard-fail rows pin the faces, one safe-rewrite
  row guards against over-protection, and `hooked_wrapper` joins
  `REQUIRED_HARD_FAIL_CLASSES` so the class cannot quietly drop out of the gate. Nested
  *atomic* entities (script / JSON-LD / iframe / vendor mount / custom element) were already
  masked individually regardless of ancestor atomicity — verified, and unchanged. Refs #53.

- **The preservation judge can now see inside a masked mount wrapper (M3 unit 6):** `fence_and_mask`
  masks an empty hook element — a `<div id="reviews-root">`, a `data-*` mount — together with its
  **whole subtree**, as one atomic token. Tier 1 keyed that token on the hook alone
  (`mount:<id-or-attr>`), independent of the subtree's contents and of the mount's own attribute
  *values*, so anything nested inside could be dropped while the hook survived and
  `manifest(original) ⊆ manifest(candidate)` still held: **a dropped nested `<script>`, `<iframe>`,
  vendor widget, theme delimiter, or nested JSON-LD block returned `pass`**, as did emptying the
  mount's own `data-config="prod-123"` to `data-config=""`. Six of seven reproduced faces passed a
  page that would ship broken. This was correctly judged non-blocking for #40 — on the fenced AI
  path the model receives the wrapper as one verbatim token it cannot reach into — but M4's revert
  judges **stored versions rather than freshly fenced proposals**, which is exactly the
  "judge wired to a non-fenced candidate" condition the gap needs. The manifest now **recurses into
  every masked token**: nested scripts, iframes, vendor hooks, custom elements, tracking pixels,
  comments, shortcodes, template tokens and JSON-LD `@type`s become **first-class manifest members
  keyed exactly as they would be at top level**, using the mask's own `is_atomic` boundary
  predicate so judge and mask cannot disagree at depth. Every non-empty attribute **value** inside a
  masked entity is manifested too (`attr_value`, hard), which is what makes an emptied or rewritten
  mount configuration a detectable loss — scoped deliberately to masked entities, since attributes
  on ordinary prose elements churn legitimately in a rewrite. The recursion is a property of the
  manifest, not of the fenced path, so it holds regardless of how the candidate arrived. Golden-set
  rows now cover each face (nested script, nested iframe, nested vendor widget, nested delimiter,
  nested JSON-LD, an emptied mount attribute, an emptied template-token attribute, and the whole
  subtree emptied with the hook intact) plus a mount-heavy safe rewrite, so the zero-false-negative
  gate protects them permanently. Measured false-positive impact on the clean-rewrite corpus:
  **0 → 0 of 11** (no tuning needed). (#51)

  **Round 2 — three silent passes that survived the first fix.** Independent verification found the
  recursion left three pages returning `pass` with an **empty finding list**, which is the same
  failure mode in the same code path. All three are closed. (1) **`<template>` bodies.** The nested
  walk skipped text under `script`/`style`/`template` — right for the first two (a `{{` inside
  minified JS is not a template token) and exactly backwards for `<template>`, which is in the
  mask's own atomic set and is where a theme's Liquid/Handlebars **row templates** live. Emptying a
  `<template>` body — nested in a mount *or* at top level — dropped `template_token` entities
  invisibly; `<template>` had **zero test coverage anywhere in the repo**. The skip is now
  `script`/`style` only. (2) **A structural floor under every masked subtree.** A wrapper carrying a
  hook is keyed `mount:<hook>`, which is blind to its contents, and the other rules only see nodes
  that are atomic, JSON-LD, or a text payload — so a child that is none of those (`<circle/>` in an
  inline `<svg>`) could be deleted with every manifest key intact. Each descendant element now
  contributes a `nested_element` entity keyed on its tag-name path, so a **dropped** subtree element
  loses a key while an **added** one only adds one (enriching a widget is still a pass).
  (3) **Multiplicity.** The subset assertion compared *sets*, so identical keys collapsed: two
  widget mounts sharing one vendor's `data-app` value — an ordinary PDP shape, and the very case the
  `attr_value` rule was written for — shared a single key, and emptying **one** of them left the
  surviving twin holding that key alive. The manifest now records occurrence **counts** and tier 1
  asserts `count(candidate) >= count(original)` per key. Measured against the verifier's own
  independent artifacts: **0 of 14 nested faces missed** (was 4) and **0 false positives of 16** on
  their clean-rewrite corpus. Their three cases are golden-set rows, `nested_element` joins the
  required-hard-fail coverage set, and `outcome_for` / `apply_tier2` remain byte-identical to
  `develop` — the deterministic veto is untouched. (#51)

- **The free path no longer verifies an append of text the theme already shows (M3 unit 5):** the
  delta check closed the general false-success case but kept measuring the edit by **set
  membership** — *are these shingles somewhere on the page* — never by position. A page read
  flattens the **whole** rendered page into the haystack (announcement bar, nav, tabs, footer), and
  the copy merchants most often append to a description is exactly the boilerplate their theme
  already displays: shipping terms, a returns window, a warranty line. For a pure append of *n*
  words only the two windows spanning the join are genuinely new, so `added_found` tends to
  `(n-2)/n` and crossed the 0.85 threshold at **14 words** — *"Free shipping on every order over
  fifty dollars, and free returns for thirty days, no questions asked"* is 17. An append removes
  nothing and whole-value and tail containment are trivially satisfied, so all three conditions
  passed against a page the merchant never touched: a `kind=published` / `provenance=verified_paste`
  row committed, the predecessor closed, a diff filed, a publish meter event billed, and the
  merchant told *"Found it — your live page is showing the new description."* Raising the threshold
  cannot fix it, since `(n-2)/n` tends to 1.0 for a long enough append; the signal had to become
  **positional**. `delta_containment` now also requires the edit's **junction** shingles — the
  windows straddling each edit boundary, containing words from both the new material and the
  surviving context — to be on the page. A junction can only exist there if the edit landed there,
  and the check does not dilute with the length of the append. Junctions are measured on
  **block-aware** token streams, so the last word of the description and the first word of the next
  section are no longer treated as adjacent: flattening a page must not manufacture the very
  adjacency the check looks for. The edit is measured both block-aware and flat and the better
  score taken, so a platform that re-wraps the merchant's paragraphs on paste does not read as a
  failed paste. An edit with no surviving context to anchor against (a first body, a whole-body
  replacement) asserts no junction rather than failing. (#44)

- **The mock storefront renders theme chrome, so page-read defects have somewhere to hide (M3 unit
  5):** `_render_theme` emitted `<main>` plus the description alone. A real storefront page is
  mostly *not* the description, and every check runs against the whole flattened page — so the mock
  was testing the free path against a page shape that does not exist in production, and the append
  defect above was invisible end-to-end. The mock now renders an announcement bar, nav, a
  "Shipping & returns" tab, care instructions and a footer, deliberately carrying the boilerplate
  merchants append to their own descriptions. Relatedly, the `mangle` knob now applies only to
  products pdpd has actually **written** to, per its own contract ("mangles *written* content...so
  *read-back* containment fails"): mangling the pre-publish read as well made a mangle fixture look
  like a page whose body pdpd does not own, a different refusal entirely. (#44)

- **A settled check no longer strands the merchant with no way back to editing (M3 unit 5):**
  `FreeClipboardPanel` hid **both** buttons on the `settled` branch, including *"Keep working on
  this option"* — the only control that un-greys the preview. Checking an unchanged version against
  a live baseline answers *"there's nothing new to record. Change something first, then copy it
  across"* while removing the means to go and change something; the preview stayed at
  `opacity:.4; pointer-events:none` until a page reload. Settled now removes the **retry** button
  only, never the exit. (#44)

- **The free path no longer reports "verified" for a page the merchant never pasted into (M3 unit
  5):** free-tier paste verification measured plain **containment of the candidate** in the live
  page. That is the right question on the paid read-back — pdpd wrote the exact bytes and only
  needs to absorb the platform's normalization — but the wrong one here, and it failed **open**: a
  normal edit is a small delta on a large body, so an **untouched** page already contains ~95% of
  the candidate. A realistic 800-character description with a three-word edit and **nothing
  pasted** scored 0.95, reported `verified`, committed a `kind=published` /
  `provenance=verified_paste` row, closed its predecessor, and told the merchant *"your live page
  is showing the new description."* That contradicts the module's own "never a false success"
  contract and spec 01 §8b (a verified paste is the **only** way a free version reaches history and
  metrics), and it minted "edited" SKUs that were never edited on the live store. Verification now
  measures the merchant's **change**: two new primitives, `delta_containment` (what the edit added
  must be present, what it removed must be gone — both halves load-bearing, since `added` alone
  misses a deletion-only edit and `removed` alone misses a pure append) and `tail_containment` (a
  clipboard paste fails at the *end*, and a paste missing its last 15% still scored 0.85 whole-value
  while dropping the review widget, the size-chart shortcode and the JSON-LD that live there), plus
  an **entity-delta** check that every load-bearing entity the edit introduced is on the page. An
  edit that changes no visible text and no entity is now an honest `cannot_verify` rather than a
  verify — unknown is never verified. Truncated pastes are rejected from 50% through 95%. (#44)

- **A repeat "now check" no longer publishes a second time (M3 unit 5):** `_commit_verified_paste`
  had no already-published guard, so every successful check appended another `kind=published` row,
  closed the previous one, filed an empty diff of the body against itself, and billed another
  publish meter event — four checks produced four published versions. The panel hid the button
  after a verified result, but a refresh, a re-entry into the flow, or any non-UI caller
  duplicated. A check whose candidate already matches the current live version's content hash now
  answers with the new `already_published` status and records nothing, mirroring the paid path's
  `NothingToPublishError` guard as an answer rather than an error — asking "did my paste land?"
  twice is a fair question with a true answer. The API carries `settled` alongside `verified` so
  the UI can present a settled repeat check as done rather than as an alert with a retry button.
  (#44)

- **Auto-revert now restores every written field, not just the description (M3 unit 4):** the
  rollback / auto-revert path decided what to write back from a **second, hand-maintained address
  allowlist** that had drifted out of step with the pre-read capture — it omitted `tags`. A publish
  with `tags` mapped that failed read-back therefore restored the description but **left pdpd's tags
  on the live store** while telling the user *"Your live site is untouched"*; because no version row
  commits on an auto-revert, the merchant's original tags were unrecoverable from pdpd. `_restore` is
  now driven off `_field_originals` — the capture is the single source of truth for what can be
  restored, so the two lists cannot disagree again. An address the normalized read cannot expose (a
  metafield, D-016) is simply **absent** from the capture and is left alone rather than blanked, which
  is the pre-existing safe behavior now stated honestly in code and docstring. Regression tests cover
  a multi-field (`description` + `tags` + `seo.description`) auto-revert end to end and pin the
  capture/restore invariant directly. (#43)

- **A malformed "publish anyway" can no longer bypass the judge hard fail (M3 unit 4):** the typed
  confirmation — the deliberately hostile friction spec 01 §6 / research §7 require, and the only
  thing between a preservation hard fail and a live write — was **never validated**;
  `PublishOverride(reason="", typed_confirmation="")` published over a tier-1 hard fail with an
  unattributable audit trail, so a client or an empty-form UI bug could write over the veto.
  `PublishOverride.validate()` now requires a non-blank `reason` and a `typed_confirmation` exactly
  equal to `OVERRIDE_CONFIRMATION` (`"PUBLISH ANYWAY"`; surrounding whitespace is forgiven, the phrase
  is not — a near-miss is a refusal), and `publish_pdp` enforces it **in the service, before any
  adapter call**, so every caller gets the friction and not just the HTTP route. A malformed override
  raises the new `InvalidOverrideError` (**400** at the endpoint) rather than being silently
  downgraded to "no override" — the hard fail stands and the user is told exactly what to type;
  `OverrideIn` carries `min_length=1` on both fields as defense in depth (**422** at the edge).
  The deterministic veto itself is unchanged. (#43)

### Added

- **The Version Manager surface, and the M4 acceptance flow (M4 unit 4):** the desktop surface over
  the version store (spec 01 §10, design 04 §D, design 05 §3/§4, issue #57). The list shows **only
  products pdpd has changed**, and membership is decided by the *version store* rather than the
  catalog — a page is on it because pdpd published something to it, so the screen can never claim a
  change pdpd has no record of. A page pdpd merely read, or only ever drafted against, is absent;
  a page whose single change was a **revert** is present, because a revert is a publish. Backed by
  a new `GET /stores/{id}/changed-products` (search over SKU/title/URL, paged with a true total)
  and a partial index on `(store_id, kind, pdp_id, live_from)` so the first screen a merchant sees
  is not a sweep of every version the store holds. Per product, **always a dropdown**, always
  including the **baseline** — the pristine page is what a worried merchant reaches for first, so
  it is never hidden behind a "show original" affordance. Per version: **Preview**, which renders
  *that version's* stored content in the merchant's own stylesheet in a new tab (never a link to
  the live page, which is only that version for the one row that happens to be live); **Revert**
  behind a confirmation, with the safety checks invisible on the way in and surfaced only when one
  fires; and a **3-dot menu** carrying this product's numbers (an honest M5 placeholder rather than
  a dead link) and **edit this version**, which loads the chosen version into the **WIP side** of
  the editor's carousel while the live side keeps showing the storefront — the asymmetry is the
  point, since that is the comparison that tells a merchant whether to put it back. History shows
  kind, provenance, author and timestamp, the filed diff on request, **bulk-run grouping** as a
  visible tag with the run-scope revert directly under it, and tags. The bulk revert runs as a
  **job with progress on screen** (202 + poll), and asking twice never starts a second run over the
  same live pages. All copy is merchant-native and asserted against a banned-term list, so "judge",
  "agent", "commit" and "deploy" leaking into a user-facing string is a failing test rather than a
  style note; a revert is described throughout as an **addition, never an erasure**. **The M4
  acceptance test** lands on both sides: `backend/tests/acceptance/test_m4_versions.py` drives
  edit → publish → edit → publish → history → diff → revert-to-baseline → bulk revert against a
  real Postgres, the real publish pipeline and the real append-only triggers, and
  `frontend/src/versions/VersionManagerPage.acceptance.test.tsx` drives the same flow through the
  real surface. Both pin the four guarantees together — the live page matches the baseline, a
  **new** row is appended with `revert_of` provenance, **zero** credit events, and pdpd-added media
  still present — plus the temporal "what was live at T" query. "Exactly one live version at any
  instant" is asserted as a property of the **whole chain** (the validity intervals must *tile* the
  timeline: each row closes exactly where the next opens), not merely as "one row is open", which
  would pass on a chain riddled with gaps and overlaps. Refs #57.

- **Revert as a re-push, single and bulk-run (M4 unit 3):** revert (FR-5, spec 01 §11, issue #56)
  lands as what the spec rules it to be — **a re-push, never a mutation**. Reverting to a stored
  version does not rewind history and does not edit a row: it takes that version's content back
  through the **same** publish pipeline every other write uses (`publish_pdp` — pre-read → conflict
  check → judge → field-scoped write → read-back → append) and **appends** a new version with
  `provenance=revert_of` and `revert_of_version_id` pointing at what was restored. History only
  grows; the version reverted *from* stays immutable and in the dropdown. Revert is therefore not a
  second pipeline and **cannot** bypass the deterministic veto, skip the read-back, or leave a
  half-written field set — the only thing it supplies is a new **`PublishIntent`**, a small seam
  carrying *why* a push is happening (provenance, run grouping, whether it meters, whether it
  touches media, whether the destination-shape heuristics apply). The default intent is the
  ordinary paid publish, byte-for-byte unchanged. **A revert costs no credits**: it is the one
  publish path that records **no `publish` meter event**, enforced in the commit itself rather than
  by a caller remembering — but it is still audited, under its own `pdp.revert` action. **It never
  strips media pdpd added**, and the rule is read strictly: a revert does not publish pending draft
  assets *and does not even grey out a merchant-deleted one it notices on the pre-read*, because
  recording a removal is still changing an asset's state and FR-5 rules that removal is always its
  own act. **Confirmation is a service precondition**, not a UI courtesy — refused before a single
  adapter call, so no caller reverts a live storefront without an explicit act. **The safety judges
  run invisibly and a failure surfaces**: no Preservation Report on the way in (there is no analysis
  to do before a re-push), but a hard fail on the stored version vs. today's page comes back as a
  `judge_blocked` outcome *carrying its report*, blocked pending the user's call. Of the four
  your-page-changed signals, revert keeps the one that matters — the live page no longer matching
  what pdpd knew — and drops the three that compare the destination to the *proposal's* shape,
  since a shorter, less-linked target is the literal intent of undoing an expansion; on an ordinary
  publish all four still apply. **Bulk-run revert** turns ADR 0002's first-class `bulk_run_id` into
  a queue job: resumable (each page's appended version, ledger entry and cursor commit in **one**
  transaction, so a worker killed mid-run resumes at the next page), **per-item idempotent** via two
  deliberately redundant checks — the job's per-page ledger, and the revert service re-checking the
  live version's content hash, which holds *even if the ledger were lost* — and partial-failure-safe:
  a page the judge blocks, whose live page changed, or whose run version had no predecessor buckets
  with its reason and reports, while the rest of the run proceeds and the job still finishes.
  A revert run gets its **own** `bulk_run_id`: folding it into the run it undoes would make that
  run's grouping return its own reversal and make a re-plan target the reverts. Re-asking for a
  revert of an in-flight run coalesces onto that job rather than racing a second over the same live
  pages. HTTP surface: `POST /stores/{id}/pdps/{id}/revert` plus `POST`/`GET`
  `/stores/{id}/bulk-runs/{id}/revert`, CSRF-protected and store-scoped, with pipeline outcomes
  re-presented as structured 409s — and deliberately **not** `desktop_only`, since revert is the
  mobile view's one live-touching action (spec 01 §18). Because revert judges a **stored** body
  rather than a freshly fenced proposal, the unit pins the #53 dependency directly: a stored version
  carrying load-bearing entities **nested inside prose-bearing wrappers** produces zero mask tokens
  and is protected by manifest keying alone, with every hook — nested, aria-wired, and
  presence-only — keyed and every loss a hard fail. Refs #56.

- **Version store queries, baseline capture, and blob spill (M4 unit 2):** the append-only version
  store *in anger* — the query layer the Version Manager, revert, the diff view and every metrics
  baseline sit on (ADR 0002, spec 01 §10, spec 03 §3, issue #55). **The query layer**
  (`pdpd/stores/versions.py`) answers the four product questions: **per-PDP history** newest-first
  with kind/provenance/author/timestamps; **"what was live on this page at T"** off the
  `live_from`/`live_until` chain, resolved **half-open** (`live_from <= T < live_until`) so a
  handover instant belongs unambiguously to the successor and never returns two live versions —
  a gap answers `null` rather than guessing, and drafts never participate because a draft was
  never on a storefront; **"what changed in this bulk run"** via the first-class `bulk_run_id`
  grouping that makes a run one revertable unit; and a **version-pair diff** that is field-scoped
  and text-level, reporting only the fields that actually differ. The diff is not a second
  implementation — `publish.make_diff` and the re-derived diff now both call one primitive
  (`version_store.unified_diff_text`), so a diff shown in the Version Manager is **byte-for-byte
  the artifact the publish that created it filed**, proven on spilled bodies. **Tag semantics**
  arrive as a *named pointer* in their own `version_tag` table rather than a column: a version row
  is immutable and a tag is renamed, re-pointed and deleted, so re-tagging moves the pointer and
  the version it used to name is untouched and still in history. Names are unique per PDP, and a
  discarded draft takes its tags with it. **Baseline capture at first edit** (FR-7's dependency,
  **every tier**) captures the pristine original as `kind=baseline`, once per PDP **ever** —
  idempotency enforced **structurally** by a partial unique index
  (`uq_pdp_version_one_baseline`), not by an application check, so two racing first-edits cannot
  both win: the loser catches the violation inside a savepoint and reads the winner's row. That is
  what makes capture cheap enough to sit in front of *every* path, which is where it now sits —
  the paid pipeline captures from its existing pre-read (no second round trip) before a single
  field is written, and the **free path captures at the clipboard hand-off, not at the check**,
  because on free the write is the merchant's own paste at a moment pdpd never observes, so the
  check step is already too late. The pristine original is irreplaceable: once pdpd writes, the
  platform's copy of what was there before is gone. **Blob spill** is now exercised for real —
  `store_fields`/`load_fields` are the one write/read pair for the seam, bodies over the ~256 KB
  threshold go to the blob store by content hash with the row keeping only the pointer, and reads
  rehydrate transparently so the threshold is invisible above that line. The content hash is taken
  over the **logical** fields, so storage location never changes a version's content address and
  identical bodies dedupe to one blob either side of the threshold. **The scale guard** proves
  ADR 0002's riskiest assumption rather than asserting it: a seeded corpus of 8,000 versions
  across 2,000 PDPs is `ANALYZE`d and the real query plans are read — history, the temporal probe,
  bulk-run grouping and the baseline lookup must each use an index and must not sequentially scan
  `pdp_version`. The planner is left alone (no `enable_seqscan = off`), and a **negative control**
  asserts an unindexed predicate on the same corpus *does* seq-scan, so the guard cannot pass
  vacuously. Three new indexes back it (`ix_pdp_version_pdp_temporal`,
  `ix_pdp_version_store_bulk_run`, plus the baseline uniqueness index). The append-only invariants
  are re-proven under every write path this unit adds: a captured baseline still cannot be
  `UPDATE`d or `DELETE`d at the database layer, and tagging a version does not trip the trigger.
  Migration `0011_version_queries`; endpoints under `/stores/{id}/pdps/{id}/versions`,
  `/tags/{name}`, `/baseline` and `/stores/{id}/bulk-runs/{id}/versions`. Refs #55.

- **Free clipboard path, publish surfaces, and the M3 acceptance flow (M3 unit 5):** the second
  publish path, the UI for both, and the milestone's end-to-end proof (spec 01 §6/§7/§8b, design 01
  §4, design 04 §B5, issue #44). **The free clipboard path** — on free **the user is the publish
  mechanism**, so pdpd cannot refuse a publish it isn't performing: `pdpd/clipboard.py` builds the
  hand-off in **the format the connected platform's editor accepts** — the description's HTML
  source, written to the clipboard as `text/plain` and paired with instructions that put the
  merchant's editor into its HTML view first, because a rich-text copy would carry the words and
  silently drop the scripts, shortcodes, structured data and anchor targets the safety check just
  promised to preserve. `package_losses()` proves that rather than asserting it, re-extracting the
  manifest from the package and reporting anything the original carried that it does not (a
  rich-text hand-off of the same body fails this; the HTML-source package does not).
  `pdpd/stores/free_publish.py` wires the flow: the safety check runs and its findings are shown
  **first, as a warning that never gates** (a hard fail still hands over the copy), then the ruled
  greyed-preview copy with *Keep working on this option* / *"I pasted and launched, now check"*.
  The check reads the merchant's live public page through containment job 2 and is the **only** way
  a free version reaches history — a verified paste commits an immutable `kind=published`,
  **`provenance=verified_paste`** row closing the predecessor's `live_until`, with the diff filed,
  the safety-check report linked and the meter event in the same transaction; every other outcome
  commits nothing and says so plainly, keeping *we couldn't find your description on the page*
  distinct from the headless *we can't verify this page at all*. **The publish surfaces** —
  `GET /stores/{id}/publish/preflight` surfaces the §8 mapping precondition (an unmapped write
  target blocks with a route to the mapping screen, never a silent skip) and the D-013 consent
  state; the paid publish response now carries the **Preservation Report** (`pdpd/app/schemas.py`,
  shared by both paths) so a block and a success render the same findings from the same shape.
  Frontend `src/publish/`: the mapping-precondition block, the write-authorization prompt as its
  own moment, the Preservation Report card (business consequence first, grouped by cause), the
  hard-fail block with a per-product override that must be typed out in full and reasoned (never
  bulk), the soft-fail one-click acknowledgement, the your-page-changed re-present, the filed diff
  behind the user's own click, and the free path's greyed preview and two buttons. All copy is
  merchant-native (design 01 §4) and enforced as a test: no "judge", "agent", "commit" or "deploy"
  reaches a merchant's screen. **The M3 acceptance test**
  (`backend/tests/acceptance/test_m3_publish.py`) drives the real app over HTTP against one pinned
  mock storefront: mapping precondition → write consent → clean publish with read-back, closed
  predecessor and filed diff → a hazard edit **blocked** and then let through only by the typed
  override → the mangle knob → auto-revert with nothing committed → the free clipboard hand-off,
  a simulated paste onto the mock's public page, "now check" → a `verified_paste` version → a bad
  paste failing honestly. Plus the judge-cost claim the economics rest on, asserted rather than
  assumed: the acceptance batch's clean pages are decided by **tier 1 alone — zero model-gateway
  calls** (a counting gateway wraps the stub, and the committed report's `tier_reached` is 1).
  The API layer discriminates the publish endpoint's overloaded **409** on the outcome field
  rather than the status code — a *refusal outcome* is a structured result the UI re-presents,
  while a plain `{detail}` body (nothing-to-publish, and the malformed-override **400** added by
  M3 unit 4) is raised with its detail intact, so the refusal that names the exact phrase the
  user has to type still reaches the screen.

- **Paid publish pipeline: write consent, read-back, and auto-revert (M3 unit 4):** the universal
  write-back sequence no adapter may shortcut, ending in an immutable version row (spec 01 §5/§8a,
  spec 04 §5, spec 03 §3, spec 08 §1-2, issue #43). **Write consent (D-013)** —
  `pdpd/stores/publish_consent.py`: the second, explicit authorization at first publish
  (`connect_write` against the platform), enforcing the **same store-email identity as the read
  connection**, refusing a theme-write scope, and writing the `store_connection` (`scope='write'`)
  row with the token stored **by reference** in the secrets seam (never inlined); idempotent per
  store (one row per scope). M7 owns the full free/paid boundary; this is the minimal seam publish
  needs. **The publish sequence** — `pdpd/stores/publish.py`, the exact §8a / spec-04-§5 order:
  **pre-read** the whole live page (product fields + rendered public page) and file the snapshot to
  the **blob seam** (referenced on an append-only audit row) → **merchant-deleted-media
  reconciliation** (a pdpd-published item gone from the live page is greyed out; publishing confirms
  the removal → `confirmed_removed`) → **conflict detection**, the *your-page-changed* event, not an
  error (live no longer matches the last-known version, blank destination, destination 2× the
  proposal, more links in the destination → refuse and re-present) → **pre-publish containment**
  (a builder-owned or headless live page is refused distinctly) → **the judge (tier 1 → tier 2)**,
  a hard fail blocks (the deterministic veto is untouched; a per-product typed "publish anyway"
  can pass it, recorded on the report — never bulk) → **field-scoped write of mapped fields only**
  (never the title, never a page create, never theme/CSS — the four hard constraints are the
  adapter's structural preconditions), driven field-by-field **ordered with rollback**: a partial
  push failure re-writes the fields already written back to their pre-read originals, so a push
  failure never leaves a half-published set → **read-back** (re-read the public page **and** the
  platform-stored fields, re-run containment + the manifest check — the platform itself can mangle
  what the API accepted) → **failure → auto-revert and report** (restore the pre-read originals,
  audit it, commit nothing) → **version commit** (only on a verified read-back): an immutable
  `pdp_version` (`kind=published`, `provenance=pdpd_push`, `live_from` now) **closing the
  predecessor's `live_until`**, the diff filed to the blob seam, the `judge_report` linked via
  `judge_report_ref` (pre-generated so the append-only version carries it at INSERT), the audit
  row, and the **publish meter event** (`usage_event kind=publish`) — one transaction shape.
  **Media publish**: draft media → `published` (appended positions, the primary slot untouched —
  the adapter guarantees `upload_media` never returns a primary item), entering the store's
  **Published Assets Library**. Endpoints (`app/routers/publish.py`, store-scoped, CSRF-guarded,
  desktop-only): `POST …/publish/consent` (403 on a refusal, storing nothing) and
  `POST …/publish/pdps/{pdp_id}` — a `published` outcome is 200; the write-consent gate is a
  distinct 402; every other sequence outcome is **re-presented as a structured 409** (returned, not
  raised, so the durable pre-read/greyed/auto-revert record commits rather than rolling back).
  Platform: the **mock Shopify adapter only** (no network egress); LLM: the **stub gateway only**
  (D-003). No new migration — the M0/M3 schema already carried every column and enum the pipeline
  needs (write scope, `published`/`pdpd_push`, `judge_report_ref`/`diff_ref`/`live_until`,
  `greyed_out`/`confirmed_removed`, `usage_event 'publish'`). Tests: the write-consent flow
  (identity match, unaffiliated + wrong-identity + theme-write refusals, idempotency), every §8a
  failure mode (judge block, mangle → auto-revert via the D-014 knob, your-page-changed refusal,
  push-failure atomicity with rollback), the version-store temporal chain on commit, unmapped fields
  untouched (**proven at the adapter boundary** — only mapped addresses ever cross it, never the
  title), media publish + merchant-deletion reconciliation, and the endpoints over HTTP
  (`tests/unit/test_publish_helpers.py`, `tests/component/test_write_consent.py`,
  `tests/component/test_publish_pipeline.py`, `tests/component/test_publish_endpoints.py`). (#43)

- **Judge tier 2 — model classification with a fingerprint triage cache (M3 unit 3):** the
  preservation judge's model tier — *a model call only for what tier 1 cannot classify, and never
  a gate* (spec 01 §6, spec 05 §1-2/§6, spec 10, research §5, issue #42). `pdpd/judge/tier2.py` is
  the **pure** logic: it re-runs the shared fence-and-mask extractor to find the entities tier 1
  protects but cannot *name* in merchant terms (opaque payloads, bare custom elements, empty JS
  mount points — a named vendor widget like Judge.me is deliberately excluded), fingerprints each
  by a **SKU-invariant structural signature** (tag/class/attribute *names* only — text and values
  dropped, digit-runs masked — so the same widget across 40,000 SKUs hashes identically), and turns
  a model completion into a merchant-English **explanation + repair proposal**. Two invariants are
  made *structural, not conventional*: `classification_to_finding` emits an **unconditionally hard**
  protection-only finding (so a confident "this is harmless" still cannot unprotect an unknown), and
  `parse_classification` **fails closed** — a response is trusted only if it is a complete, well-
  typed JSON classification, so the deterministic stub's non-JSON digest (and any garbage) leaves
  the entity protected. Tier-2 output reaches a verdict only through `apply_tier2`, which can only
  *add* findings — **no model output can pass a page tier 1 failed**. `pdpd/stores/judge_tier2.py`
  is the impure seam: one gateway call per *unseen* fingerprint, the answer cached in **`entity_triage`**
  (keyed `(store_id, fingerprint)`, one call per widget not per SKU — spec 05 §6), and every real
  call metered as an escalation into the new **`usage_event`** stream (spec 03 §5) — the raw data
  behind the **tier-2 escalation rate**, the one number that silently breaks the token economics
  (spec 10). The configured model tier (small / Haiku-class per spec 05 §2) is recorded on every
  escalation, never chosen at call time. Migration `0010_usage_event_triage` lands both tables
  (store-scoped, ADR 0002). LLM: the **stub gateway only** (D-003) — no real model, no network.
  Tests: SKU-invariant fingerprinting, fail-closed parsing (stub + malformed JSON → protected),
  the always-hard annotation finding, the veto invariant extended to tier 2 (unit); and over real
  Postgres — escalation protects + meters, the same widget on a second SKU is a **cache hit with no
  second call**, and a confident "harmless" model still cannot pass a hard fail
  (`tests/unit/test_judge_tier2.py`, `tests/component/test_judge_tier2_escalation.py`). (#42)

- **Containment primitive + page-builder / headless refusals (M3 unit 2):** the one mechanism
  behind three publish-path jobs (spec 01 §7, spec 04 §2/§5, spec 09 §3, summary 01 R5, issue
  #41) — *does the normalized mapped-field text appear in the normalized rendered public page?*
  `pdpd/judge/containment.py` is the pure, fuzzy, **config-tunable** answer: both sides are
  HTML-stripped and normalized (casefold, punctuation, whitespace), then matched by exact
  substring for short needles or by **word-shingle coverage** against a tunable
  `match_threshold` for longer ones — the fuzziness absorbs the platform's harmless reformatting
  (re-encoded entities, re-wrapped whitespace) without letting a real partial loss read as
  contained. Thresholds live in `ContainmentConfig` with placeholder defaults; **real-store
  tuning is a go-live task**, then frozen into regression fixtures. `assess_publish_containment`
  is the single gate both **page-builder detection** (pre-publish) and **silent-publish-failure
  detection** (paid read-back) call, resolving fail-closed: unreadable page → not contained;
  **headless** (client-rendered SPA shell — empty root mount + JS bundle, negligible server
  prose) → the distinct **"we can't verify this page"** refusal; contained → verified;
  not-contained with a builder owning the body → the **builder refusal**, named, routed to the
  free copy-to-clipboard path. The two refusals are **kept distinct and never conflated** —
  different cause, different wording, and a builder *signature* on a page that still shows the
  mapped text does **not** refuse (**containment is the gate**). `pdpd/judge/builders.py` names
  the builder from a signature list (PageFly, Shogun, GemPages, Zipify Pages, LayoutHub,
  EComposer) across `template_suffix`, builder metafield namespaces, `<meta name=generator>`,
  CDN asset hosts, and class prefixes — falling closed to *an unrecognized page builder* when
  marks are present but match nothing known. **D-014 mock fidelity:** the mock Shopify transport
  now renders the *current* (write-mutated) fixture state through `read_public_page` — a page per
  `templateSuffix` variant (the `pagefly` variant carries builder signatures yet still renders the
  mapped prose), plus render knobs for **builder-owned pages** (the builder owns the body, the
  mapped description absent, signatures present), a **headless page**, and a **platform-mangles-
  content** mode (strips structured elements + truncates, so read-back containment fails) — the
  test double every publish-path behavior reads back through. Tests: the containment
  true-positive / false-refusal / partial-loss matrix, builder-vs-headless refusal-wording
  distinctness, builder detection across every signal, and the mangle knob visible to read-back
  (`tests/unit/test_containment.py`, `tests/unit/test_mock_fidelity.py`). No LLM, no platform
  egress: pure deterministic code. (#41)

- **Preservation judge tier 1 + hazard golden sets (M3 unit 1):** pdpd's provable guarantee that
  a rewrite did not break the merchant's store — the deterministic publish veto (spec 01 §6, spec
  05 §1/§4, spec 03 §3, the judge-technique + per-platform-risk research, issue #40). The judge is
  an **inventory, not a diff**: `pdpd/judge/manifest.py` **reuses the M2 fence-and-mask
  extractors** to build an identity-keyed manifest of every load-bearing entity (scripts/pixels/
  noscript fallbacks/iframes/styles keyed on `src` or a normalized-source hash, vendor widget
  mounts, custom elements, empty JS mount points, shortcodes/template tokens/HTML comments
  byte-exact, JSON-LD `@type` sets, ids + intra-doc reference and inline-script **selector
  obligations**, hyperlinks, media links), and `pdpd/judge/tier1.py` asserts
  `manifest(original) ⊆ manifest(candidate)` — every load-bearing entity survives, every
  obligation still **resolves** in the candidate tree (the app's JS can still find its mount
  point), the tree still parses (unbalanced/misnested/duplicate-id = a site-breaker, while a
  benign unescaped `&` in a URL is **not** malformed), **nothing executable was gained** (the
  both-directions BigCommerce injection check), plus the **blank-destination / 2×-length /
  link-count** heuristics. Outcomes are **pass / soft_fail / hard_fail** with the severity
  asymmetry the research demands (a lost widget/pixel/shortcode/JSON-LD/affiliate link or an
  unresolved mount = **hard**; a dropped plain link/image/table or a changed heading outline =
  **soft**). **THE DETERMINISTIC VETO is a type**: `apply_tier2` folds a (future) model
  classification in by **only adding findings** — it can protect more, never unprotect, and has
  no channel to express a pass, so no model output can ever upgrade an outcome (unit-tested end to
  end). The **Preservation Report** (`pdpd/judge/report.py`) groups findings **by cause** (one fix
  per bulk cluster) and names the **business consequence** in merchant English ("your Judge.me
  widget would disappear"; "conversions from this page would stop being attributed"), offering
  fix / edit / skip and the deliberately-hostile per-product "publish anyway" — **never bulk,
  never a default**. New migration `0009_judge_report` + `judge_report` table (spec 03 §3):
  outcome, tier reached, the grouped `manifest_delta` (JSONB), and typed/attributed/logged
  overrides; persisted via `pdpd/stores/judge.py`. The **hazard corpus** (`tests/golden/
  hazard_corpus.py`) seeds real-shaped Shopify / WooCommerce / BigCommerce PDP bodies carrying
  every load-bearing entity class from the risk research, each with a safe prose-only rewrite and
  one hazard rewrite per class; the **golden-set regression suite** (`tests/golden/
  test_judge_golden_set.py`, unit-marked so it runs in CI) is a **release gate from now on** —
  **zero false negatives on hard-fail classes** (not one hazard is allowed to pass, and it must
  fail for the right cause), with the safe rewrites tracked as the false-positive guard, never at
  the gate's expense. The three public fence-and-mask predicates the judge reuses
  (`is_tracker_img`, `vendor_signal`, `visible_prose`) are exported from `ai/fence_mask.py` so the
  judge and the mask share one taxonomy and can never disagree about what is load-bearing. No LLM
  and no platform egress: tier 1 is pure deterministic code at ~zero token cost. (#40)

- **Draft PDP lifecycle + additive-only media (M2 unit 3):** draft economics and the media
  backend (spec 01 §4.3/§5, spec 03 §3, planning 01 §3 constraint 4, issue #34) — **fully
  sandboxed**: no editor or media route can reach a live store, and an upload lands in the
  **blob seam**, never on a platform (the platform's own media-upload capability stays
  unreachable, asserted structurally). **Draft lifecycle** (`stores/editing.py`,
  `app/routers/editor.py`): the **10-draft cap** per PDP — an 11th is refused **409** with the
  discard prompt (the current drafts and the **oldest as the one-click default**); re-submitting
  with `discard_version_id` discards one and saves. Draft **delete** is allowed (the DB triggers
  already permit deleting a `kind=draft` row) and **cascades the draft's media away** in the same
  act. **Lifetime sweeps** (`workers/lifetime.py`) run as ordinary `lifetime` **queue jobs**
  (wired into the worker runtime) — **saved drafts live 30 days, abandoned WIP options 3 days**;
  both are **clock-injectable** (the pure sweep functions take `now`; the job reads an optional
  injected clock from its payload) so tests advance the clock instead of waiting real days. A
  scheduler enqueues one sweep per connected store (`enqueue_lifetime_sweep`, mirroring the
  reconciliation sweep). **Media backend** (`db/models/media.py`, `stores/media.py`,
  `app/routers/media.py`, migration `0008_media_lifecycle`): the `media_item` table (spec 03 §3)
  with hard-constraint-#4 invariants enforced at the **database** layer — `added_by_pdpd`
  provenance (**always true** for pdpd uploads), a `CHECK` that a pdpd-added item is **never at
  the primary slot** (placed `position >= 1`, unplaced store-for-later `position IS NULL`), a
  kind-payload `CHECK` (`image` → blob-seam pointer, `youtube_link` → url), and `ON DELETE
  CASCADE` on the owning draft so **draft-media lifetime follows its draft**. The **upload
  endpoints** accept any file type **except a video file** (refused **415** with the YouTube
  alternative stated) and a **YouTube link as its own kind**; the two-door **placement prompt**
  (this PDP vs store-for-later); **placement rules enforced at the API** — appended after all
  existing media, the primary slot untouchable, **reorder for non-primary carousel items only**.
  The reconciliation **states** `greyed_out` / `confirmed_removed` exist in the enum now (the
  read-back reconciliation UI arrives with M3). `job_kind` gains `lifetime`. Tests cover the
  10-cap discard prompt, lifetime sweeps (30 d / 3 d) via job clock injection, video refusal +
  the YouTube path, primary-slot immutability + append-only positions, the provenance flag on
  every upload, and draft-media cascade with draft discard — plus the sandbox guarantee extended
  over the media path. (#34)

- **Sandbox editor UI + previews + the M2 acceptance flow (M2 unit 4):** the editor surface —
  pdpd's product thesis, where NL editing renders faithfully in the merchant's own CSS (issue #35,
  design 01/03/04/05, spec 01 §3-5). The **desktop editor page** (`frontend/src/editor/`) opens on
  the *page*, not a blank chat: a **topbar omnibox** (a pasted in-store URL is no-click
  straight-to-load; typed text searches the identifier index; an unconnected store's page is
  refused — the plagiarism gate, stated), a **preview** that owns the center rendered
  **exactly-as-live** in the merchant's own stylesheet via a **Shadow DOM sandbox** (no pdpd token
  leaks in, no annotation ever), and **Petey** as a chat drawer streaming NL turns over **SSE**
  with a per-turn **undo**. **Compare** (`preview-mode.ts`, pure): the **carousel** default (two
  states — your version ↔ live published), a **side-by-side** toggle with a fixed window and
  **linked scrolling** that **resets to linked whenever the loaded WIP/draft changes**, and the
  **mobile-width device toggle** (~390px phone frame; the content inside stays the merchant's CSS).
  A **text diff on request** (`diff.ts`, word-level, added=green/removed=coral) appears as a **card
  in the conversation** — never an overlay on the preview. **Drafts** (`DraftsTray`): save-as-draft,
  the list, and the 10-cap **discard prompt** (oldest = one-click default; `drafts.ts`, pure).
  **Assets** (`AssetUploader`): any file except **video** (refused with the YouTube alternative),
  YouTube-link add, and the additive **placement prompt** (primary image stated as frozen). The
  **store-user context editor** (self-only, 2,000-char counter) lives in the drawer, and the
  **session reminder** (the ruled F3 copy) hovers, dismissibly, when the user context is non-blank.
  All UI copy is **merchant-native** — never "agent" / "judge" / "commit" / "deploy" (design 01).
  **THE M2 acceptance test** runs in CI two ways: the **frontend e2e**
  (`EditorPage.acceptance.test.tsx`) drives the real editor page through load → NL turn → WIP
  rendered in the store CSS with the class-emission bound held → undo → save as draft → carousel
  and side-by-side both render → mobile-width preview → text diff on request; the **backend
  acceptance** (`tests/acceptance/test_m2_editor.py`) proves the same chain through a real
  per-instance Postgres (omnibox resolve → load → stub turn → undo → draft). Plus vitest coverage
  for preview-mode logic, the draft-cap prompt, the diff, the omnibox, and the uploader. **THE
  SANDBOX GUARANTEE holds** — no editor route reaches an adapter; nothing in M2 can touch a live
  store. Codes against the unit-1/2 APIs (#32/#33); the draft-list/discard and media calls are
  **reconciled against unit 3's landed contract (#34)** at integration — per-kind media create
  endpoints (image bytes as base64 JSON, YouTube link as its own kind) with the `this_pdp` /
  `store_for_later` placement target, and the structured 409 draft-cap discard prompt. (#35)

- **Editor session + NL turns + fence-and-mask (M2 unit 2):** the editor session backend and the
  fence-and-mask primitives (spec 01 §4, spec 02 §3, spec 05 §3-4, decision D-012, issue #33) —
  **fully sandboxed**: no editor route can reach a live store (asserted structurally). The
  **fence-and-mask primitives** (`ai/fence_mask.py`, pure) deterministically extract every
  load-bearing entity from a page fragment — scripts/noscript pixels/iframes/embeds, tracker
  pixels dressed as content (known hosts or 1×1), custom elements, vendor widget mounts
  (`jdgm-*`, `yotpo`, Okendo `data-oke-*` …), empty JS mount points, HTML comments (Gutenberg /
  theme delimiters), shortcodes and template tokens — replacing each with an **opaque token
  before the model sees the fragment** (*the model cannot delete what it never saw*), and record
  the manifest the M3 judge reuses (ids, intra-doc reference + inline-script selector
  obligations, JSON-LD `@type` sets, links). **Re-injection is verified** with html5lib: every
  token back exactly once, a valid tree (malformed/misnested trees and duplicate ids caught) —
  failure fails the turn safely, WIP unchanged. The **NL turn** (`ai/editing.py`, pure) composes
  the fenced fragment + the loaded stylesheet's defined classes + the ruled context precedence,
  calls the **ModelGateway stub** (D-003), re-injects/verifies, and enforces the
  **class-emission bound** as a deterministic post-generation check (generated markup uses only
  stylesheet-defined classes or inline styles — hard constraint #3; a violation fails the turn).
  The **editor session service** (`stores/editing.py`) + endpoints (`app/routers/editor.py`,
  store-scoped, CSRF-guarded): **load-PDP** (pristine/live version + the session's one CSS —
  `PreviewBlocked`/409 without a stylesheet — + both context layers + greyed-media placeholder),
  **NL turn over SSE** (accepted assumption; a safe failure streams an `error` event and leaves
  the WIP untouched), **overwrite + server-side undo** (empty stack says so), and **save-as-draft**
  forking the WIP into a `pdp_version` (`kind=draft`). New migration `0007_wip_state` adds the
  ephemeral `wip_state` (current body, server-side undo stack, loaded version/CSS, 3-day
  abandoned lifetime; never a version row). New deps: `html5lib` + `beautifulsoup4`. Tests cover
  hazard-shaped mask round-trips, token-loss/duplication/malformed-tree/duplicate-id detection,
  the class-emission bound, overwrite+undo semantics, a model failure leaving the WIP unchanged,
  and **the sandbox guarantee** — `write_fields` / `upload_media` unreachable from every editor
  route. (#33)

- **Omnibox + store context memory (M2 unit 1):** the two pre-editor surfaces — finding the
  page and remembering the store (spec 01 §3/§17, spec 03 §8, spec 05 §3, FR-10). **Omnibox**
  (`catalog/omnibox.py`, `app/routers/omnibox.py`, store-scoped, read-only over the identifier
  index): a pasted public URL resolves *no-click straight-to-load* when indexed in this store;
  an un-indexed page on the store's own domain is "not in this store"; a URL on **another store
  the caller has a seat on** offers the store-switch hint; a URL on a domain the caller hasn't
  connected is **refused — the plagiarism gate** (pdpd never loads a page from a store the user
  hasn't proven access to), domain ownership decided by the store's `public_base_url` host and
  never a cross-tenant scan. Identifier **search** ranks matches over variant/parent/product id,
  SKU, UPC, title, and URL — exact identifier > exact title > prefix > substring — store-scoped
  and bounded. **Context memory** (`stores/context.py`, `app/routers/context.py`, migration
  `0006_context_memory`): the two layers of spec 03 §8 — `store_context` (admin-only edit, one
  per store, injected into every AI surface) and `store_user_context` (any user, their own only
  by construction, per user+store) — with the **2,000-character cap enforced at both the API
  (422 over cap) and the column (`CHECK`)**, a permission split (a regular member cannot write
  the admin layer but can read it), and the **session-reminder flag** a non-blank user layer
  raises (spec 01 §17). The **prompt-assembly helper** (`ai/prompt_assembly.py`, pure) encodes
  the ruled precedence **hard constraints > admin context > user context > the turn's prompt**,
  with the admin layer **appended last carrying the wins-on-conflict instruction** (ruled
  2026-07-17); `assemble_session_prompt` loads both layers for a live session. No path reaches a
  store (the sandbox guarantee holds); the model gateway is untouched. New migration adds only
  the two spec 03 §8 tables (no M2+ tables leak). (#32)

- Repository bootstrapped to the Wolfpack GitHub SOP: `main` + `develop`, PR and issue
  templates, label set, `.gitattributes`. (#1)
- Documentation tree for the pre-planning → planning → specification workflow, with
  placeholder documents throughout. (#1)
- ADR 0001: v1 platform support — Shopify, WooCommerce, BigCommerce; Adobe Commerce
  deferred. (#1)
- Background research: PDP competitive landscape and v1 platform-support justification.
- **Application scaffold (M0 unit 1):** uv-managed Python 3.12+ / FastAPI backend under
  `backend/` with the isolated data-directory + port seam (spec 07) — data dir and port set
  resolved flag > env > platform default, per-process only; an instance is its
  `(data dir, port set)` pair. Each instance runs its own Postgres 16 cluster under the data
  directory; per-directory lockfile guard; instance marker; `pdpd` / `pdpd-test` launchers in
  `bin/` with reset-to-fresh rails that cannot touch production. Cloud-ready seams (filesystem
  blob store, deterministic stub model gateway, data-dir keyring) behind protocols; health
  endpoint reporting instance identity; Alembic configured with zero migrations. CI runs ruff
  + the test suite (including the two-simultaneous-instances acceptance test) on PRs into
  `develop`. (#12)
- **Core Postgres schema + append-only version store (M0 unit 2):** SQLAlchemy 2 models and
  the first Alembic migration (`0001_m0_core`) for the M0 core (spec 03) — identity/tenancy
  (`account`, `user`, `store`, `store_user`, `store_connection` with a unique `(store_id,
  scope)` and a `token_ref` pointer into the secrets seam), catalog/PDP identity (`pdp` with
  store-scoped omnibox indexes, `field_mapping`), the append-only `pdp_version` (content-hash,
  JSONB field payloads, `~256 KB` body spill to the blob seam, `kind`/`provenance`,
  `live_from`/`live_until`, first-class `bulk_run_id`), plus `job` (SKIP LOCKED queue shape)
  and `audit_log`. ADR 0002's four fixed invariants are enforced at the **database** layer by
  triggers: a `pdp_version` row never UPDATEs except closing a NULL `live_until` exactly once;
  `baseline`/`published` versions never DELETE while `draft` versions do; `audit_log` refuses
  UPDATE and DELETE. Migration + invariant tests apply on a fresh per-instance cluster (spec
  07 seam) and assert every refusal at the DB layer. (#14)
- **Auth, sessions, and store-scoped seats (M0 unit 3):** app authentication and the
  store-scoped authorization model (spec 06 §1, spec 08 §1/§6, ADR 0009). Server-side sessions
  in Postgres — a new `0002_auth_session` migration + `session` table whose row stores only the
  SHA-256 hash of the opaque cookie token (never the token itself), with a **30-day rolling**
  lifetime slid forward on each authenticated use. Secure, http-only session cookie plus a
  readable CSRF cookie; **CSRF enforced on mutating routes**. Endpoints: signup (desktop-only,
  server-enforced), login, logout, current-session, and the `/account/stores` switcher.
  Passwords are **argon2** (argon2-cffi) and never logged. Google OIDC via **authlib** behind a
  provider seam with a **deterministic offline stub** selected until real Google credentials are
  configured (a go-live item) — mirroring the model-gateway stub pattern. Store-scoped
  authorization dependencies (membership + role), an admin-only guard, and per-store seat
  counting, exercised by an admin-only team surface. Minimal auth lockout/rate-limit reads a
  Ry-editable `config/auth.json` under the instance data dir (defaults in code) — **M7 hardens
  it**. (#15)
- **Frontend scaffold (M0 unit 4):** React + TypeScript + Vite SPA under `frontend/` (ADR
  0009) — the delivery surface later milestones' UI lands on. Design-system tokens (design 03)
  as CSS custom properties, dark theme default with the light theme parked as a second value
  set behind `[data-theme="light"]`; bespoke minimal components (no heavy UI kit). App shell
  with topbar; login page against the landed unit-3 auth API (`POST /auth/login`; "Sign in
  with Google" fetches `GET /auth/oidc/google/start` for its `{authorization_url, state}` and
  navigates the browser to the authorize URL); authenticated placeholder shell with a
  store-switcher stub. Spec 07 §3
  instance-identity surface: every page shows the instance address (host:port) and the test
  instance carries a visible coral-outline badge, driven by `/health`
  (`is_production_default`). Served by FastAPI via `app/spa.py` (mounts `frontend/dist` when
  built, no-ops gracefully when absent so the backend suite runs without a Node build); Vite
  dev proxy for local hot reload. CI gains a frontend job (npm ci, typecheck, vitest, build);
  vitest smoke tests cover the login form and the badge logic at both instance types. (#16)
- **Platform adapter interface + mock Shopify adapter + conformance suite (M1 unit 1):** the
  per-platform plugin layer (spec 04 §1-2, ADR 0001) under `backend/src/pdpd/adapters/`. One
  `PlatformAdapter` interface with all twelve capabilities (`connect_read`/`connect_write`,
  `list_catalog`, `read_product`, `read_public_page`, `read_theme_css`, `write_fields`,
  `upload_media`, `read_reports`, `resolve_rule`, `webhooks`, `capabilities`), operating only
  in normalized-model terms (`adapters/normalized.py` — the single currency crossing the
  boundary). A template-method spine makes the **per-store rate budget** (`adapters/rate_budget.py`)
  a structural guarantee — every platform call passes through it. The four hard constraints are
  enforced at the interface: no page-create path, `title` is non-writable by construction, no
  theme-write scope (refused at connect) and no theme-write method, and media upload is
  append-only/never-primary. A **mock Shopify adapter** (`adapters/shopify/`) implements the full
  interface over a synthetic, recorded-shape fixture store (`store_2026-07.json`: 34 products /
  40 SKUs, 2 template variants, taxonomy-rich, with deliberate pathologies) whose shapes follow
  the **pinned GraphQL Admin API version `2026-07`**; raw Shopify shapes are translated to the
  normalized model in `adapters/shopify/mapping.py`, and the only platform-API surface lives in
  `adapters/shopify/transport.py`. A **reusable conformance suite** (`tests/conformance/`)
  asserts the interface semantics against the mock and is the base M9's BigCommerce adapter
  reuses; a greppable **boundary test** proves nothing outside `pdpd/adapters/` touches a
  platform API. (#22)
- **Catalog ingestion jobs, worker runtime, identifier index (M1 unit 3):** the first real
  consumers of the M0 `job` queue (spec 01 §2, spec 02 §2/§4). A **worker runtime**
  (`backend/src/pdpd/workers/`) — the same codebase in worker mode — claims jobs from Postgres
  with `SELECT … FOR UPDATE SKIP LOCKED`, dispatches by `job.kind`, and drives each to
  completion: idempotent per item, resumable via a per-item cursor with a lease that reclaims a
  crashed worker's job, and throttled by the **per-store rate budget at the adapter seam** (an
  exhausted budget *pauses* the job with its cursor preserved rather than burning the budget on
  retries). A **catalog ingest handler** (`workers/ingest.py`) pages `list_catalog` into the
  **identifier index** — one `pdp` row per (store, product, variant) carrying the omnibox
  identifiers — committing each page together with its cursor advance so a mid-catalog crash
  resumes cleanly and the index is live on what's ingested so far. Idempotency is a database
  guarantee: a unique expression index `uq_pdp_identity (store_id, platform_product_id,
  COALESCE(platform_variant_id, ''))` backs an `INSERT … ON CONFLICT DO UPDATE`, so re-ingesting
  (a resumed page, a reconciliation, a webhook refresh) updates rather than duplicates. A
  **webhook receipt skeleton** (`webhooks/receipt.py`, `POST /webhooks/{platform}/{store_id}`)
  is signature-verified at the adapter seam, idempotent and replay-safe via a
  `webhook_receipt` table keyed on the platform delivery id, and enqueues a coalesced refresh
  ingest — wired to the mock adapter (the platform until go-live). A **daily reconciliation
  sweep** (`workers/sweep.py`) enqueues one coalesced reconcile ingest per connected store. An
  **ingestion-status endpoint** (`GET /catalog/{store_id}/ingestion`, store-scoped) surfaces
  the job's state and progress for the connect wizard. New migration `0004_ingest_index` (the
  `pdp` uniqueness, `webhook_receipt`, and a `(state, kind, created_at)` claim index) — all
  within spec 03's shapes, no M2+ tables. A `pdpd --worker` mode attaches to a running
  instance's cluster (no lock, no cluster start) and runs the loop alongside the API. Tests
  cover SKIP LOCKED contention (no double-claim), resume-after-kill without duplicate rows,
  webhook idempotency/replay, the rate budget honored, reconciliation idempotency, and the
  **O(catalog) guard** — SKU/URL/product-id lookups stay index-shaped (Index Scan, never Seq
  Scan) on a ~5,000-SKU ingested catalog (spec 09 §2). (#24)
- **Store connect flow: identity check + connection proof (M1 unit 2):** the front door
  (spec 01 §1, spec 08 §1) under `backend/src/pdpd/stores/` and `app/routers/connect.py`.
  Connect endpoints drive the adapter's read-scope `connect_read` and enforce the
  **store-email identity check** (the plagiarism gate): a grant whose authenticating identity
  is not an email associated with the official store account — or which requests a theme-write
  scope — is **refused and never stored** (the token never reaches the secrets seam and no
  `store_connection` row is written). On success the store is created as a **tenant** (ADR
  0002), the connecting user becomes its **admin** seat, the read token is stored **by
  reference** in the secrets seam (`token_ref`, never inlined), the `store_connection` row is
  written, an **ingestion job is enqueued** (a `pending` `job` row — M1 unit 3 consumes it;
  enqueue only), and the grant is audited. The **connection proof** — *"here's a best seller
  PDP to show you we're connected"* — reads 90-day revenue via `read_reports` and degrades
  down the **F2 ladder** driven purely by `capabilities()` (revenue best seller → units best
  seller → catalog signal); it is a trust moment, not a gate, so any failure degrades rather
  than blocks the wizard. **Wizard-resumable connection state** (`0003_connect_session`
  migration + `connect_session` table, one active wizard per user): OAuth denial and a refused
  identity check leave a resumable, reasoned state a later request picks up. A platform →
  adapter **registry** (`adapters/registry.py`) is the one place a platform name becomes a
  concrete adapter; until go-live the mock adapter is the platform. Write authorization stays
  deliberately deferred to first publish (spec 01 §4 / §8). (#23)
- **CSS ingestion + template detection + the catalog-dimensions agent (M1 unit 4):** the
  style/dimensions steps of ingest (spec 01 §2.3-2.5, spec 03 §2) under
  `backend/src/pdpd/catalog/`. **CSS ingestion** (`catalog/css.py`) reads the theme stylesheets
  via the adapter's `read_theme_css` and stores the bundle content-hashed into the **blob seam**
  (`css_template` row: `source=api`, `content_hash → blob`, whitespace-insensitive
  `variant_signature`); when the read is unavailable it reports `upload_required` and writes
  nothing, and the editor's `require_preview_css` gate **refuses a preview until a stylesheet
  exists** — the **direct-upload fallback** (`source=upload`) restores it. Never written back
  (hard constraint 3); a re-read of an unchanged theme upserts on `(store_id,
  variant_signature)` rather than duplicating. **Template-variant detection**
  (`catalog/templates.py`, `catalog/scan.py`) reads each product once and stamps every `pdp`
  row's `template_ref` with its normalized template (null `template_suffix` → `default`),
  yielding the template inventory. The **catalog-dimensions agent** (`catalog/dimensions.py`)
  enumerates taxonomy (tags, collections, product types, vendors/brands) and the template
  inventory and **proposes bulk-action buckets from URL / tags / brand**, routing the proposal
  through the **model-gateway stub** (deterministic; real-model quality is a go-live item,
  D-003) and upserting one `catalog_dimensions` snapshot per store. **Metafields are discovered
  but never read into use** (`catalog/metafields.py`, ADR 0003): discovery aggregates the
  adapter's offered metafields for the mapping picker, creates no `field_mapping`, and no
  metafield value enters taxonomy or a bucket. A one-scan **style/dimensions phase**
  (`catalog/style_dimensions.py`) orchestrates all three and is wired into the worker runtime,
  which runs it after a `full`/`reconcile` ingest completes when given seams (fully isolated —
  a phase failure never charges back to the succeeded ingest job). New migration
  `0005_css_dimensions` adds `css_template` + `catalog_dimensions` (spec 03 §2 shapes, no M2+
  tables); the normalized product gains `product_type` / `vendor` so the taxonomy has native
  fields to enumerate. Tests cover the upload fallback (preview refused without a stylesheet),
  two-template-store variant detection, the dimensions output shape through the stub, and
  metafield discovery-not-use. (#25)
- **Onboarding wizard, field mapping, and the M1 acceptance flow (M1 unit 5):** the blocking
  first-login wizard (spec 01 §1, design 04 §A) and the no-defaults field-mapping surface.
  Frontend `OnboardingWizard` under `frontend/src/onboarding/` — why-connect copy → pick
  platform (Shopify · BigCommerce) → mock-OAuth read connect → **connection proof** (best-seller
  PDP with F2-honest copy) + live ingestion progress → **field mapping** → land in the editor;
  resumable (a denied OAuth / failed identity check keeps the wizard open with the reason
  shown), and **blocking** — `AuthenticatedShell` shows the wizard until the account holds a
  store seat. Backend **field-mapping CRUD** (`app/routers/mappings.py` + `stores/mapping.py`)
  over the existing `field_mapping` table: store-scoped, admin-gated + CSRF-protected mutations,
  one row per `(store, field)`. The contract is enforced end to end — **no default, ever** (an
  unmapped field is absent from the `effective_mappings` read resolver, invisible to read/write
  paths), **Title is required** and read-only by construction (`title_readonly` says where the
  title is *read*, never written; the wizard cannot finish until it is mapped), and the writable
  set is the v1.0.0 set (description, bullets, SEO description, tags, media — never the title).
  Discovery *offers* the store's metafields as picker candidates through the adapter interface
  (`read_product`), creating no mapping (ADR 0003). The **M1 acceptance test**
  (`tests/acceptance/test_m1_onboarding.py`, CI-runnable) drives the milestone lens on a fresh
  test instance + mock adapter: connect → ingestion completes → identifiers queryable + proof
  displayed asserted hard, with the CSS/dimensions inputs asserted and their DB-persistence
  facets guarded on unit 4's tables (they activate once that unit integrates). (#26)

### Changed

### Fixed

- **Launchers boot a migrated instance.** `bin/pdpd` / `bin/pdpd-test` (and every
  programmatic bring-up) now apply `alembic upgrade head` during `runtime.bring_up` — after
  the per-instance cluster starts and before the app serves — through a single shared upgrade
  path (`pdpd.db.migrate.upgrade_to_head`). Previously the launch path started a factory-fresh
  instance against an initialized-but-unmigrated cluster, so every schema-backed request
  (e.g. signup) failed on missing tables; only the test fixtures applied migrations. The
  upgrade is idempotent (a no-op once at head) and a failure aborts boot with a clear message
  rather than serving a half-migrated cluster. (#20)
