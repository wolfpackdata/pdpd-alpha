# pdpd ↔ `pdpd-shopify-app` — role brief

> **Status:** **written** — 2026-07-31. **This file is the canonical copy.**
> [`wolfpackdata/pdpd-shopify-app`](https://github.com/wolfpackdata/pdpd-shopify-app) carries a
> short pointer stub (`docs/pdpd-role-brief.md`) that links here; the stub never restates a
> contract, only names it. **Edit here, then check the stub still reads true.**
> **Built from:** ADRs [0001](../decisions/0001-v1-platform-support.md) ·
> [0009](../decisions/0009-v1-application-stack.md); [spec 04 §2](../spec/04-platform-adapters.md) ·
> [spec 08 §8](../spec/08-security-and-compliance.md);
> [planning 01 §3](../planning/01-product-requirements.md).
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
**not** there to talk to Shopify on pdpd's behalf.

It exists because Shopify makes some things available only to a *registered Shopify app*:

- **The install and OAuth surface** a merchant actually clicks through.
- **A presence in Shopify admin** — merchants expect an installed app to be visible where they
  work.
- **App-specific webhooks**, declared in `shopify.app.toml` and delivered to the app's endpoints.
- **The distribution and billing rails** of the Shopify App Store, which
  [ADR 0001](../decisions/0001-v1-platform-support.md) names as a reason Shopify was chosen at
  all (see §7 — this is not settled).

`pdpd-shopify-app` is that registered app, and nothing more. It is **not a standalone product**,
and scope decisions in it are made in service of pdpd, never in service of the app standing on
its own.

## 3. The boundary — the app installs, the backend calls

**Decision (Ry, 2026-07-31).** The app owns install, OAuth, and webhook receipt. It hands the
offline access token to the pdpd backend over a trusted channel. **The pdpd backend makes every
Shopify Admin API read and write**, through its Python adapter.

**Billing (Ry, 2026-07-31).** Shopify-sourced merchants are billed through **Shopify's native
Billing API**, not Stripe — no friction from app review, and each platform gets its own billing
rail as its connector ships rather than Stripe being forced across all three. Stripe stays for
direct signups. This **supersedes the billing row of
[ADR 0009](../decisions/0009-v1-application-stack.md)** and needs its own ADR;
[#121](https://github.com/wolfpackdata/pdpd-alpha/issues/121) carries the work and the design
problems (chiefly: Shopify's merchant-approved usage cap vs. pdpd's own spend caps, which must
never disagree). Billing mutations are Admin GraphQL, so the **backend** makes them — but the
merchant approval redirect (`confirmationUrl`) is an **app-side** flow.

**Correction of record (Ry, 2026-07-31).** The app's earlier position — *"`write_*` — never… a
permanent property of the app"* (`docs/scopes.md`) — was misspoken and is **superseded**. pdpd
needs to **write to existing products** and will request `write_products` at a second consent.
What is permanent is the narrower and more important promise: **pdpd never creates a product or
a page** (§4). The app's scope docs have been corrected to match; the scope string itself has
not changed yet (§5).

```
  merchant
     │  installs, grants read scopes, later grants write scopes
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
| Merchant-facing install / OAuth consent | **app** |
| Shopify session of record (offline + refresh token) | **app** — its Prisma `Session` table, which the Shopify library requires; treated as credential storage, not ordinary state (see the app's `docs/database.md`) |
| The credential the backend uses to call the Admin API | **unspecified — see §7.** The handoff between the two is a security boundary nobody has written yet. |
| Webhook endpoint + HMAC verification | **app** (verify, then forward) |
| Acting on a webhook (index refresh, rule caches) | **backend** |
| Every Admin API read and write | **backend**, and only inside the adapter |
| Catalog, PDP content, versions, metrics, entitlements | **backend** |
| Embedded admin UI | **app** (thin — §5) |
| Read-scope list | **app** — `shopify.app.toml` + its `docs/scopes.md`, which carry the reasoning |
| Write-scope list (`write_products`) | **backend** — `SHOPIFY_WRITE_SCOPES` |
| Billing mutations (`appSubscriptionCreate`, usage records, one-time purchases) | **backend** — Admin GraphQL, so the adapter owns them |
| The merchant's billing approval redirect (`confirmationUrl`) | **app** |

**Why this way.** [Spec 04 §1](../spec/04-platform-adapters.md) is binding: *nothing outside an
adapter touches a platform API.* The write-back safety sequence (pre-read → conflict detection →
field-scoped write → read-back → version commit, spec 04 §5) is what keeps pdpd from breaking a
live store, and it must exist in exactly one implementation. Splitting Admin API calls across a
Python adapter and a Node app would mean two implementations of that sequence in two languages —
and the second one would be the one that eventually skipped a step.

## 4. What the app must never do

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
  backend adapter so it inherits the safety sequence.
- **The app never becomes a second source of truth.** No catalog copies, no PDP content, no
  version history in Prisma. Session data and nothing else.
- **No orders or customer data.** pdpd works on product content; buyer data stays out of pdpd's
  storage, logs, and prompts ([spec 08 §7](../spec/08-security-and-compliance.md)).

## 5. What the app does in v1.0.0

- **Install + read-scope OAuth**, returning the authenticating identity — pdpd requires the
  connection be authenticated by an **email associated with the official store account** before
  it will store it ([spec 04 §1](../spec/04-platform-adapters.md), the plagiarism gate).
  `shopify.app.toml` declares `read_products`, `read_content`, `read_reports`, `read_metaobjects`,
  `read_metaobject_definitions`; the reasoning — including why `read_customers` is deliberately
  avoided — lives in the app's `docs/scopes.md` and stays there.
- **The second, explicit write authorization**, requested only when a merchant upgrades to
  connected write — never bundled into the install consent. The scope is exactly
  **`write_products`**, and the authoritative list is `SHOPIFY_WRITE_SCOPES` in
  `backend/src/pdpd/adapters/shopify/adapter.py`. A scope declared in this app that isn't in that
  tuple is a bug. **`write_products` is not yet declared in `shopify.app.toml`** — declaring it
  is a real change (Shopify re-prompts every merchant to consent, and fires `app/scopes_update`),
  so it lands with the write path, not ahead of it. **No theme-write scope, ever** (hard
  constraint 3).
- **Webhook receipt** — verify HMAC, forward to the backend. Prefer app-specific subscriptions
  declared in `shopify.app.toml` over `afterAuth` registration.
- **A thin embedded home page** — connection status, granted scopes, last sync, and a deep link
  into pdpd.ai. **No PDP editing inside Shopify admin in v1.** The real workspace is the pdpd
  React SPA; a second editing surface is a second product to design, build, review, and keep
  truthful.

## 6. Facts the app must not contradict

| Fact | Where it's authoritative |
|---|---|
| Shopify Admin API version, pinned `2026-07` | `backend/src/pdpd/adapters/shopify/api_version.py` — the app's `shopify.app.toml` webhook `api_version` and `ApiVersion.July26` in `app/shopify.server.ts` currently agree; **keep them agreeing** |
| Write scope list (`write_products`, no theme scope) | `SHOPIFY_WRITE_SCOPES`, same package |
| Two-stage connection: read at connect, write at a second consent | [spec 04 §1](../spec/04-platform-adapters.md) |
| Write-back safety sequence | [spec 04 §5](../spec/04-platform-adapters.md) |
| Store-email identity check | [planning 01 §4 FR-1](../planning/01-product-requirements.md) |
| Backend stack, secrets, cloud | [ADR 0009](../decisions/0009-v1-application-stack.md) · [ADR 0006](../decisions/0006-azure-as-the-cloud.md) |

**Version pinning is a correctness requirement.** If the app ever needs to name an API version,
it reads it from the backend's pin rather than declaring its own — two pins drift, and the
round-trip fidelity tests only cover one of them.

## 7. Open — do not treat as decided

- **The token handoff channel.** The app already holds the offline and refresh tokens in its
  `Session` table, so the direction is app → backend — but the transport, mutual authentication,
  rotation, and revocation-on-uninstall are **not specified anywhere**. It is a security boundary
  and gets written before the first token crosses it, not after. Related: `app/uninstalled` is
  handled in the app today; the backend has to learn about it too.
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

## 8. Changing this document

This file is the canonical copy; the stub in `pdpd-shopify-app` links to it. When the boundary in
§3 or a constraint in §4 changes, it changes **here first**, and anything that rises to an
architectural choice gets an [ADR](../decisions/) — this brief records decisions, it does not make
them.
