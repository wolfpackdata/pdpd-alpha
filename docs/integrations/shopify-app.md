# pdpd ↔ `pdpd-shopify-app` — role brief

> **Status:** **written** — 2026-07-31. **This file is the canonical copy.**
> [`wolfpackdata/pdpd-shopify-app`](https://github.com/wolfpackdata/pdpd-shopify-app) carries a
> short pointer stub (`docs/pdpd-role-brief.md`) that links here; the stub never restates a
> contract, only names it. **Edit here, then check the stub still reads true.**
> **Built from:** ADRs [0001](../decisions/0001-v1-platform-support.md) ·
> [0009](../decisions/0009-v1-application-stack.md) ·
> [0010](../decisions/0010-pre-buy-credit-lifts-the-cap-window.md) ·
> **[0011](../decisions/0011-the-shopify-app-installs-the-backend-calls.md)** — which is the
> ADR for §3 and §6 of this brief, and now the authority for both;
> [spec 04 §2](../spec/04-platform-adapters.md) ·
> [spec 08 §8](../spec/08-security-and-compliance.md);
> [planning 01 §3](../planning/01-product-requirements.md);
> Ry's rulings of 2026-07-31 (boundary, embedded-UI scope, billing, **write scope at install**)
> recorded on [#121](https://github.com/wolfpackdata/pdpd-alpha/issues/121).
> **Audience:** anyone — human or agent — working in `pdpd-shopify-app` who has no other pdpd
> context.

## 1. What pdpd is

**pdpd** ([pdpd.ai](https://pdpd.ai), built in
[`wolfpackdata/pdpd-alpha`](https://github.com/wolfpackdata/pdpd-alpha)) is an e-commerce tool
for working a catalog of up to millions of **Product Description Pages** — fixing, generating,
beautifying, optimizing, A/B testing, measuring, and version-controlling them. Merchants connect
their store, pdpd ingests the catalog into a **platform-neutral normalized model**, work happens
in pdpd, and approved changes are written back to the store field-by-field with a full paper
trail.

The product exists because merchants are *afraid* of tools that touch product pages. Everything
below follows from that.

## 2. Why a separate Shopify app exists

The pdpd backend already contains a complete Shopify adapter in Python
(`backend/src/pdpd/adapters/shopify/`) — it speaks the GraphQL Admin API directly. So the app is
**not** there to call the Admin API on pdpd's behalf.

It exists because Shopify makes some things available only to a *registered Shopify app*:

- **The install and OAuth surface** a merchant actually clicks through.
- **A presence in Shopify admin** — merchants expect an installed app to be visible where they
  work.
- **App-specific webhooks**, declared in `shopify.app.toml` and delivered to the app's endpoints.
- **The distribution rails of the Shopify App Store**, which
  [ADR 0001](../decisions/0001-v1-platform-support.md) names as a reason Shopify was chosen at
  all. Listing is what makes Shopify's own billing mandatory — see [§4](#4-billing--shopifys-native-billing-api).

`pdpd-shopify-app` is that registered app, and nothing more. It is **not a standalone product**,
and scope decisions in it are made in service of pdpd, never in service of the app standing on
its own.

## 3. The boundary — the app installs, the backend calls

**Decision (Ry, 2026-07-31), now recorded as
[ADR 0011](../decisions/0011-the-shopify-app-installs-the-backend-calls.md).** The app owns
install, OAuth, and webhook receipt, and passes the offline access token to the pdpd backend.
**The pdpd backend makes every Shopify Admin API read and write**, through its Python adapter.
The *direction* of the token handoff is settled; the *mechanism* is not — see
[§8](#8-open--do-not-treat-as-decided) before building it.

**The install is also the merchant's authorization step**, not a prerequisite they arrange
beforehand: pdpd's onboarding wizard hands them off to install this app and resumes where they
left off once it completes ([§6](#6-what-the-app-does-in-v100),
[design 04 flow A](../design/04-key-flows.md),
[#126](https://github.com/wolfpackdata/pdpd-alpha/issues/126)).

```
  merchant
     │  installs — grants read AND write scopes in one consent (§6)
     ▼
  pdpd-shopify-app  ──── access token + webhook events ────►  pdpd backend
  (Node · React Router 7 · Prisma)                            (Python · adapters/shopify)
     ▲                                                             │
     └──────── connection status for the embedded UI ──────────────┤
                                                                   │ GraphQL Admin API
                                                                   ▼
                                                              Shopify store
```

| Concern | Owner |
|---|---|
| Merchant-facing install / OAuth consent — **read + write in one grant** ([§6](#6-what-the-app-does-in-v100)) | **app** |
| Shopify session of record (offline + refresh token) | **app** — its Prisma `Session` table, which the Shopify library requires; treated as credential storage, not ordinary state (see the app's `docs/database.md`) |
| The credential the backend uses to call the Admin API | **unspecified — see [§8](#8-open--do-not-treat-as-decided).** The handoff is a security boundary nobody has written yet. |
| Webhook endpoint + HMAC verification | **app** (verify, then forward) |
| Acting on a webhook (index refresh, rule caches) | **backend** |
| Every Admin API read and write | **backend**, and only inside the adapter |
| Catalog, PDP content, versions, metrics, entitlements | **backend** |
| Embedded admin UI | **app** (thin — [§6](#6-what-the-app-does-in-v100)) |
| Read-scope list | **app** — `shopify.app.toml` + its `docs/scopes.md`, which carry the reasoning |
| Write-scope list (`write_products`) | **backend** — `SHOPIFY_WRITE_SCOPES` |
| Billing mutations and usage records | **backend** — Admin GraphQL, so the adapter owns them ([§4](#4-billing--shopifys-native-billing-api)) |
| Plan selection UI and the billing approval redirect | **app** ([§4](#4-billing--shopifys-native-billing-api)) |

**Why this way.** [Spec 04 §1](../spec/04-platform-adapters.md) is binding: *nothing outside an
adapter touches a platform API.* The write-back safety sequence (pre-read → conflict detection →
field-scoped write → read-back → version commit, spec 04 §5) is what keeps pdpd from breaking a
live store, and it must exist in exactly one implementation. Splitting Admin API calls across a
Python adapter and a Node app would mean two implementations of that sequence in two languages —
and the second one would be the one that eventually skipped a step.

## 4. Billing — Shopify's native Billing API

**Decision (Ry, 2026-07-31).** Shopify-sourced merchants are billed through **Shopify's native
Billing API**, not Stripe. Each platform gets its own billing rail as its connector ships, rather
than Stripe being forced across all three. Stripe stays for direct signups.

**The premise, stated plainly:** this is worth building *because pdpd intends to list on the App
Store*, and a listing is what makes Shopify's Billing API mandatory. v1.0.0 itself ships on
**developer approval** — the app working for Ry's store, no listing
([spec 08 §8](../spec/08-security-and-compliance.md)) — where native billing is not yet forced.
**Submission is the deadline, not v1.0.0.** If the listing were ever abandoned, this decision
would be worth revisiting; nothing else here depends on it.

It is recorded as **[ADR 0012](../decisions/0012-shopify-native-billing.md)**, which **supersedes
the billing row of [ADR 0009](../decisions/0009-v1-application-stack.md)** — that row now reads
"Stripe, for direct signups." [#121](https://github.com/wolfpackdata/pdpd-alpha/issues/121)
carries the remaining mechanics (revenue-share terms, whether Billing needs its own scope, the
cap re-consent flow, trial mapping).

**The split:**

- **Backend** composes and executes every billing mutation and usage record — same rule as any
  other Admin GraphQL call.
- **App** owns plan selection and the merchant approval redirect and return.
- **A Shopify-sourced merchant never sees Stripe.** No external payment page, no outbound billing
  link, anywhere in the embedded experience — reviewers reject apps that send merchants to an
  external checkout.

**The one invariant to carry into code:** pdpd's own spend cap is the *inner* brake and Shopify's
merchant-approved capped amount is the *outer* ceiling, with `pdpd_cap <= shopify_capped_amount`
enforced at write time. If the outer ceiling were the binding one, a merchant would meet it as a
**failed charge after a PDP was already published** — metered work pdpd cannot bill. Raising a
cap, including via [ADR 0010](../decisions/0010-pre-buy-credit-lifts-the-cap-window.md)'s pre-buy
credit, becomes one flow with a Shopify approval step inside it.

## 5. What the app must never do

These are **hard constraints** on pdpd as a product
([planning 01 §3](../planning/01-product-requirements.md)) — not settings, not tiers, not
negotiable. They bind this repo because a Shopify app is the one place they could be quietly
violated:

1. **Never create a page or product on a merchant's site.** Ever. pdpd only ever *updates*
   products that already exist. **Shopify has no update-only scope** — `write_products` grants
   create and delete along with update, so this constraint is enforced by pdpd's code and
   process, never by the scope grant. That asymmetry is the single most important thing to
   understand about the write scope: **the grant is broader than the promise, and the promise is
   the binding one.**
2. **Write only to fields the user explicitly mapped** — v1.0.0: description, bullets, images
   (additive), SEO fields, tags. **Never the product title.**
3. **Never modify theme or stylesheet assets.** pdpd requests **no theme-write scope on any
   platform** — so this app requests none either, in `shopify.app.toml` or anywhere else.
4. **Media is additive only.** Appended after existing media; pdpd may remove only media it
   added; the baseline primary image is untouchable and unsortable.

And, specific to this repo:

- **The app never writes to a store.** Not a convenience mutation, not a one-off fix, not a
  "quick" metafield update from a route handler. If a write is needed, it goes through the
  backend adapter so it inherits the safety sequence. (Billing charges are not store writes, but
  they follow the same rule for the same reason — [§4](#4-billing--shopifys-native-billing-api).)
- **The app never becomes a second source of truth.** No catalog copies, no PDP content, no
  version history in Prisma. Session data and nothing else.
- **No orders or customer data.** pdpd works on product content; buyer data stays out of pdpd's
  storage, logs, and prompts ([spec 08 §7](../spec/08-security-and-compliance.md)).

## 6. What the app does in v1.0.0

> **Decision (Ry, 2026-07-31) — the app needs write permission from the beginning.**
> `write_products` is **declared in `shopify.app.toml` and granted at install**, in the same
> consent as the read scopes. There is **no second, staged write authorization in this app**.
> **Why:** pdpd is building and testing the **paid tier first**, so every feature — including
> publishing to a live store — must be exercisable the moment a merchant installs. An app that
> installs read-only cannot exercise most of them.
> **The free tier is not going away** — it ships as specified
> ([planning 05 §3](../planning/05-pricing-and-packaging.md)); paid-first is a **build order**,
> not a scope cut. What this changes is **who enforces read-only** for a free store on Shopify:
> **pdpd's entitlement check**, since the app now holds a usable write token. That check must
> refuse a free-tier publish outright — treat it as a safety feature, not a billing detail.
> Whether a **separate, read-only Shopify app** should hand that guarantee back to the platform
> is open (Ry named it as a convenience possibility); nothing in this repo is shaped around
> either answer.
> This **supersedes the read-then-write staging** for the Shopify app specifically — see the
> note under [§7](#7-facts-the-app-must-not-contradict) for what it means for the specs.

- **Install OAuth requesting read *and* write scopes together**, returning the authenticating
  identity — pdpd requires the connection be authenticated by an **email associated with the
  official store account** before it will store it
  ([spec 04 §1](../spec/04-platform-adapters.md), the plagiarism gate).
  `shopify.app.toml` declares `read_products`, `read_content`, `read_reports`, `read_metaobjects`,
  `read_metaobject_definitions`; the reasoning — including why `read_customers` is deliberately
  avoided — lives in the app's `docs/scopes.md` and stays there.
- **The write scope is exactly `write_products`**, declared alongside the read scopes, and the
  authoritative list is `SHOPIFY_WRITE_SCOPES` in
  `backend/src/pdpd/adapters/shopify/adapter.py`. A scope declared in this app that isn't in that
  tuple is a bug. **`write_products` is not declared in `shopify.app.toml` yet — adding it is
  outstanding work**, and it is a real change (Shopify re-prompts every already-installed
  merchant to consent, and fires `app/scopes_update`), so the app has to handle the re-consent
  and the event. It no longer waits on the write path shipping. **No theme-write scope, ever**
  (constraint 3).
- **A broad grant is not a broad promise.** Holding `write_products` from install does **not**
  loosen anything in [§5](#5-what-the-app-must-never-do): no product or page is ever created, only
  mapped fields are written, and the app itself still never calls a write mutation
  ([§3](#3-the-boundary--the-app-installs-the-backend-calls)). The merchant-facing gate on
  publishing is pdpd's own — entitlement and explicit approval of each change — not the absence
  of a scope.
- **Webhook receipt** — verify HMAC, forward to the backend. Prefer app-specific subscriptions
  declared in `shopify.app.toml` over `afterAuth` registration.
- **Plan selection and the billing approval redirect** — the merchant-visible half of
  [§4](#4-billing--shopifys-native-billing-api). Not built ahead of the ADR.
- **A thin embedded home page** — connection status, granted scopes, last sync, and a deep link
  into pdpd.ai. **No PDP editing inside Shopify admin in v1.** The real workspace is the pdpd
  React SPA; a second editing surface is a second product to design, build, review, and keep
  truthful.

> **Correction of record (Ry, 2026-07-31).** The app's earlier position — *"`write_*` — never… a
> permanent property of the app"* (`docs/scopes.md`) — was misspoken and is **superseded**. pdpd
> writes to existing products, and `write_products` is a **permanent, install-time property of
> this app**. An earlier revision of this brief also said the write scope would come at a *second*
> consent; that too is superseded by the decision at the top of this section. What is permanent is
> the narrower and more important promise: **pdpd never creates a product or a page**
> ([§5](#5-what-the-app-must-never-do)). The app's scope docs need correcting on both points, and
> the declared scope string is not changed yet.

## 7. Facts the app must not contradict

| Fact | Where it's authoritative |
|---|---|
| Shopify Admin API version, pinned `2026-07` | `backend/src/pdpd/adapters/shopify/api_version.py` — the app's `shopify.app.toml` webhook `api_version` and `ApiVersion.July26` in `app/shopify.server.ts` currently agree; **keep them agreeing** |
| Write scope list (`write_products`, no theme scope) | `SHOPIFY_WRITE_SCOPES`, same package |
| **Read + write scopes granted together at install** — no staged second consent in this app | **[ADR 0013](../decisions/0013-paid-first-and-write-at-install.md)** — which supersedes the two-stage connection *for Shopify*; [spec 04 §1](../spec/04-platform-adapters.md) now reflects it |
| Write-back safety sequence | [spec 04 §5](../spec/04-platform-adapters.md) |
| Store-email identity check | [planning 01 §4 FR-1](../planning/01-product-requirements.md) |
| Shopify merchants bill through Shopify, never Stripe | **[ADR 0012](../decisions/0012-shopify-native-billing.md)** · [§4](#4-billing--shopifys-native-billing-api); remaining mechanics on [#121](https://github.com/wolfpackdata/pdpd-alpha/issues/121) |
| Backend stack, secrets, cloud | [ADR 0009](../decisions/0009-v1-application-stack.md) · [ADR 0006](../decisions/0006-azure-as-the-cloud.md) |

**The specs have been brought into line** (2026-07-31). [Spec 04 §1–§2](../spec/04-platform-adapters.md),
[spec 03](../spec/03-data-model.md)'s `store_connection`,
[spec 02 §7](../spec/02-technical-architecture.md), [spec 08 §1](../spec/08-security-and-compliance.md),
[planning 01 §6](../planning/01-product-requirements.md), and
[design 04](../design/04-key-flows.md) now describe the write grant as **platform-specific**:
a second consent on BigCommerce and WooCommerce, one install-time grant on Shopify. **The
two-stage shape is not wrong — it is simply not Shopify's**, and elsewhere it is still what keeps
a free-tier store read-only by construction ([§8](#8-open--do-not-treat-as-decided)). If a
document still reads
as though Shopify stages its write consent, that document is stale and
[ADR 0013](../decisions/0013-paid-first-and-write-at-install.md) wins.

**Version pinning is a correctness requirement.** If the app ever needs to name an API version,
it reads it from the backend's pin rather than declaring its own — two pins drift, and the
round-trip fidelity tests only cover one of them.

## 8. Open — do not treat as decided

- **Whether a second, read-only Shopify listing should exist.** The free tier ships either way
  ([§6](#6-what-the-app-does-in-v100)); the question is only whether its read-only guarantee is
  enforced by **this app's entitlement check** (holding `write_products` and declining to use it)
  or by a **separately listed read-only app** whose scopes make writing impossible. **Undecided** —
  Ry named the separate app as a live possibility on convenience grounds. Do not build toward
  either answer, and do not re-introduce staged write consent as a way of pre-solving it.
- **The token handoff channel.** The app already holds the offline and refresh tokens in its
  `Session` table, so the direction is app → backend — but the transport, mutual authentication,
  rotation, and revocation-on-uninstall are **not specified anywhere**. It is a security boundary
  and gets written before the first token crosses it, not after. Related: `app/uninstalled` is
  handled in the app today; the backend has to learn about it too.
- **Billing mechanics**, tracked on [#121](https://github.com/wolfpackdata/pdpd-alpha/issues/121)
  and to be settled by its ADR — the rail itself is decided ([§4](#4-billing--shopifys-native-billing-api)),
  but Shopify's current revenue-share terms, whether the Billing API needs a scope of its own, the
  cap re-consent flow, and trial mapping are all **verify-at-build**, not assumptions to code
  against.
- **Build-time verification** carried from [spec 04 §2](../spec/04-platform-adapters.md): the
  exact scope set for products / metafields / media / reports on the pinned version, and the
  theme-**read** scope justification a reviewer will ask for (CSS read; upload is the fallback if
  the answer is unfriendly).
- **Mandatory compliance webhooks.** The app already subscribes to `customers/data_request`,
  `customers/redact`, and `shop/redact` and returns 2xx, but `customers/redact` **no-ops** — which
  is correct only for as long as pdpd holds no customer data. If `read_orders` is ever added, that
  handler has to start actually deleting ([spec 08 §8](../spec/08-security-and-compliance.md)).
- **`read_reports` without `read_customers`** for `shopifyqlQuery` — Shopify documents the
  `read_customers` requirement as a property of the field, not of the query, so aggregate queries
  may be rejected regardless. **Must be tested against a development store before app review.**
  Detail and fallbacks: the app's `docs/scopes.md`.

## 9. Changing this document

This file is the canonical copy; the stub in `pdpd-shopify-app` links to it. When the boundary in
[§3](#3-the-boundary--the-app-installs-the-backend-calls), the billing split in
[§4](#4-billing--shopifys-native-billing-api), or a constraint in
[§5](#5-what-the-app-must-never-do) changes, it changes **here first**, and anything that rises to
an architectural choice gets an [ADR](../decisions/) — this brief records decisions, it does not
make them.
