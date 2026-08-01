# Platform Adapters

> **Status:** **written** — v1.0.0 spec batch, 2026-07-16. Per-platform API facts carry
> build-time verification flags — platform APIs move. Assumptions are marked inline.
> **Built from:** ADRs [0001](../decisions/0001-v1-platform-support.md) ·
> [0003](../decisions/0003-external-source-group-rules-and-field-access.md) ·
> [0007](../decisions/0007-v1-platform-staging.md) ·
> [0009](../decisions/0009-v1-application-stack.md); summaries 01/05/06; the
> [field-access research](../research/external-source-group-rules-and-field-access.md).
> **Amended 2026-07-31** by [ADR 0011](../decisions/0011-the-shopify-app-installs-the-backend-calls.md)
> (the Shopify grant comes from the app install; the adapter still makes every API call) and
> [ADR 0013](../decisions/0013-paid-first-and-write-at-install.md) (no staged second write
> consent on Shopify). **The two-stage connection still holds on BigCommerce and WooCommerce.**

## Purpose

The per-platform plugin layer: auth, ingestion, and write-back. ADR 0001 makes the
architecture binding — a normalized model with the platform behind an adapter; this document
is what makes that promise real. **v1.0.0 ships the Shopify and BigCommerce adapters; the
WooCommerce adapter's shape is specced here but implemented in a later build (ADR 0007).**

## 1. The adapter interface

Every platform implements one interface; nothing outside an adapter touches a platform API.
Capabilities (all operating in normalized-model terms, [spec 03](03-data-model.md)):

| Capability | Contract |
|---|---|
| `connect_read(oauth)` | Complete the read-scope OAuth **and return the authenticating identity** — pdpd verifies it is an email associated with the official store account before storing the connection. **The adapter consumes a grant; it does not necessarily obtain one** — see the note below. |
| `connect_write(oauth)` | The explicit write authorization; same identity requirement; scopes limited to the designated write surfaces — **never a theme-write scope, on any platform**. **When it happens is platform-specific:** a *second*, separate consent at first publish on BigCommerce and WooCommerce; **granted together with read at install on Shopify** ([ADR 0013](../decisions/0013-paid-first-and-write-at-install.md)). The capability and its scope-limiting guarantees are identical either way. |
| `list_catalog(cursor)` | Paged catalog read yielding normalized identifiers (variant id, parent id, SKU, UPC, title, URL). Resumable. |
| `read_product(pdp)` | Full product: fields, discovered metafields/custom fields (offered, not read into use), media list with positions, template signal. |
| `read_public_page(url)` | The rendered public page (for containment, baselines, read-back). Plain GET, self-rate-limited. |
| `read_theme_css()` | Theme stylesheet(s), read-only. Failure → the upload fallback path. |
| `write_fields(pdp, mapped_payloads)` | Write **only** the explicitly mapped fields; atomic where the platform allows, ordered-with-rollback otherwise **[ASSUMPTION]**. Returns what the platform stored (for read-back). |
| `upload_media(pdp, blob)` | Into the merchant's media library; append-position only; never primary. |
| `read_reports(skus, window)` | Revenue/units/traffic (+ conversion and top-5 KPIs where available) from the platform's own reports. Declares which KPIs this platform can supply. |
| `resolve_rule(predicate)` | Evaluate a platform-neutral group-rule predicate via the platform's filter API (ADR 0003). |
| `webhooks(subscribe/verify/handle)` | Catalog-change events keeping the identifier index and rule caches fresh. |
| `capabilities()` | Static declaration: KPI set, metafield semantics, rate-limit model, proof-query support — how the product degrades per platform (e.g. the F2 proof ladder) without `if platform ==` scattered upstream. |

**Where the grant comes from is platform-specific, and the interface hides that.** `connect_*`
takes a grant and returns a connection; **who ran the browser flow that produced it is not the
adapter's business.** On **BigCommerce** pdpd runs the flow itself. On **Shopify** the merchant
installs the registered [`pdpd-shopify-app`](https://github.com/wolfpackdata/pdpd-shopify-app),
Shopify shows the consent screen, and the app hands the resulting offline token to the backend
([ADR 0011](../decisions/0011-the-shopify-app-installs-the-backend-calls.md) ·
[role brief](../integrations/shopify-app.md)). This asymmetry is exactly what the adapter
boundary exists to absorb: **everything above `connect_*` is identical on both platforms.**

Two consequences the interface does not resolve, both tracked:

- **The hand-off channel** — how a token crosses from the Node app to the Python backend, with
  mutual authentication, rotation, and revocation — is a security boundary that is **specified
  before the first token crosses it**, not discovered during integration
  ([#124](https://github.com/wolfpackdata/pdpd-alpha/issues/124)).
- **`connect_read` promises to return the authenticating identity**, but a Shopify offline token
  is shop-scoped and carries none. Under the install path the identity check has no stated
  source ([#123](https://github.com/wolfpackdata/pdpd-alpha/issues/123)). The contract above is
  written as it should be; **the Shopify adapter cannot yet honour it**, and that gap is a
  blocker, not a detail.

**Rate budgets:** every adapter call passes through a per-store budget the workers enforce —
the bulk fan-out's throttle lives at this seam.

**Conformance suite:** one test suite runs against every adapter (sandbox store), asserting
the interface's semantics — the measure of ADR 0001's "platform is a plugin" claim, and the
gate a new adapter must pass ([spec 09](09-testing-strategy.md)).

## 2. Shopify adapter (v1.0.0)

- **Auth:** the registered app [`pdpd-shopify-app`](https://github.com/wolfpackdata/pdpd-shopify-app)
  — **the merchant installs it, and the install is the authorization**
  ([ADR 0011](../decisions/0011-the-shopify-app-installs-the-backend-calls.md)). The app runs
  OAuth and receives webhooks; **this adapter makes every Admin API call** and never runs a
  browser flow. Onboarding hands the merchant off to the install and resumes afterward
  ([design 04 flow A](../design/04-key-flows.md)). **Developer approval at minimum is a build-1
  requirement** (the app must work for Ry's store without an App Store listing — summary 06
  D5a). **Read scopes *and* `write_products` are granted together at install** — there is no
  staged second write consent on Shopify
  ([ADR 0013](../decisions/0013-paid-first-and-write-at-install.md)). Adding a scope to
  a live app re-prompts every installed merchant, so the scope set is settled at declaration
  time; the gate on publishing is pdpd's own entitlement and per-change approval, not the
  absence of a grant.
  **Build-time verification:** exact scope list for products/metafields/media/reports on the
  pinned API version; theme-**read** scope justification for CSS (a reviewer will ask; upload is
  the fallback if the answer is unfriendly).
- **APIs:** GraphQL Admin API (pinned version) via the thin httpx client (ADR 0009);
  Shopify's Python library where it genuinely helps (OAuth/session verification).
- **Fields:** description = `descriptionHtml` **or a user-mapped metafield**; SEO fields;
  tags; metafields discovered via `metafieldDefinitions` — offered in the mapping picker,
  read/written **only when user-designated**.
- **Builder signals:** `template_suffix` (e.g. `"pagefly"`) and builder metafield namespaces
  — the strongest free page-builder signal; containment remains the gate.
- **Reports:** the 90-day revenue-by-SKU connection proof is the reference implementation.
- **Media:** product media API; append-only positions; primary never touched.

## 3. BigCommerce adapter (v1.0.0)

- **Auth:** OAuth/API account with the store-email identity check. **[ASSUMPTION]**
  Dev-approval-equivalent posture (works via API credentials before any marketplace
  listing); verify at build.
- **APIs:** REST (v3 catalog) via the thin client. Architecturally close to Shopify (ADR
  0001) — the cheap second adapter that proves the interface.
- **Fields:** product `description`, SEO fields, custom fields + metafields — cross-app
  metafields sit behind `permission_set`; the gap only matters for a field the user
  designated → narrow manual/whitelist fallback (ADR 0003).
- **Reports:** thinner than Shopify — `capabilities()` declares it and the connection proof
  degrades per **F2**: best seller by 90-day revenue if available → by units → a catalog
  signal.
- **Storefront:** the reference store serves from a **subdomain** (ADR 0008), so public-page
  reads are representative.

## 4. WooCommerce adapter (interface now, implementation later — ADR 0007)

Specced so nothing in v1.0.0 forecloses it:

- **Auth:** WooCommerce REST over WordPress — application passwords / OAuth1a; the
  store-email identity check maps to a WP user with shop-manager+ capability
  **[ASSUMPTION — verify at build]**.
- **Fields:** post content as description; `meta_data` for metafields — `_`-prefixed
  protected meta needs the plugin-side path for a user-designated field (ADR 0003's flagged
  gap).
- **Hazards the adapter owns:** shortcodes and Gutenberg block comments are load-bearing
  content (judge research tier 2); page-builder post meta (`_elementor_*`, `_et_pb_*`) as
  builder signals; self-hosted variance means `capabilities()` honesty matters most here.
- **Distribution:** WordPress plugin model — a GTM question for the build that ships it.

## 5. Write-back safety (all platforms)

The universal sequence — no adapter may shortcut it:

1. **Pre-read** the whole live page (snapshot filed) — the source of truth before any
   change.
2. **Conflict detection:** destination blank, destination 2× the proposal, more links in
   the destination, or a live page that no longer matches our last-known version → refuse
   and re-present; the *your-page-changed* event, not an error.
3. **Field-scoped write** of mapped fields only.
4. **Read-back:** re-read what the platform stored **and** the public page; re-run the
   manifest check and containment — the platform itself can mangle preserved content
   (Shopify's admin editor strips elements the API round-trips). **Failure → auto-revert
   and report.**
5. **Version commit** with the diff filed — same transaction as the meter event.

**Two-way sync posture:** pdpd is not a sync engine; it detects divergence at edit/publish
time and lets reality win by default (greyed-media pattern, your-page-changed event) rather
than continuously reconciling.

## 6. Repo-based ingestion — deliberately not in v1.0.0

The early concept included reading headless/custom storefronts via their repo. **Out**:
custom sites are excluded from the ICP (*"they will do this kind of thing on their own"*,
summary 01 §6), and headless storefronts already get the honest *"we can't verify this
page"* refusal (containment can't see client-rendered pages). If it returns, it returns as
an adapter implementing this same interface — nothing structural forecloses it.

## 7. What a future adapter must satisfy

Adobe Commerce, Wix, Squarespace, Salesforce — the checklist is the interface (§1) plus:

- The **identity check** (an email provably associated with the store).
- **Field-scoped writes** with no whole-page write path and no theme-write scope.
- A **public-page read** containment can run against (a platform that can't offer one can't
  support pdpd's verification story, free tier included).
- **Read-back** fidelity documentation — what the platform mangles.
- `resolve_rule` semantics for dynamic groups (ADR 0003's predicate set).
- Report capabilities declared honestly (`capabilities()`), with the F2-style degradation
  path stated.

## Open questions

- [ ] Build-time verification list: Shopify scope set + theme-read posture; BigCommerce
  pre-marketplace auth posture; Woo identity mapping (all flagged above; ADR 0003 §
  *Revisit when* carries the field-access items).
