# API Surface

> **Status:** **written** — v1.0.0 spec batch, 2026-07-16. Resource-level contract; exact
> paths/payloads are generated from code (FastAPI/OpenAPI, ADR 0009) and this document
> governs their semantics. Assumptions are marked inline.
> **Built from:** summary [06 E1/E2/B1/B2](../pre-planning/summaries/06-build1-gating-rulings.md) ·
> [spec 01](01-functional-specification.md) · ADRs
> [0005](../decisions/0005-mobile-support.md) / [0009](../decisions/0009-v1-application-stack.md).

## Purpose

The contract between pdpd's own frontend and backend. **v1.0.0's API is the internal
frontend↔backend contract only — a public integrator API is later** (summary 06 E1). That
ruling shapes everything here: no third-party auth story, no external versioning promises,
and the OpenAPI schema the backend generates *is* the reference — this document defines the
semantics that schema must express.

## 1. Authentication & tenancy

- **Sessions:** server-side sessions in Postgres, secure http-only cookies. Login:
  email+password (argon2) or Google OIDC (summary 06 B2). CSRF protection on mutating
  routes. **[ASSUMPTION]** Session lifetime 30 days rolling; mobile sessions identical
  (returning login only — no signup/connect routes exist on the mobile surface).
- **Store scoping:** every store-scoped route carries the store id; authorization =
  membership (`store_user`) + role. **Users and seats are store-scoped** (B1); the account
  layer only enumerates stores for switching. Admin-only routes: AI settings incl. the
  store-level context, metrics-visibility grants, team settings, guardrail-relevant
  settings.
- **The store connection's identity is separate** from app auth — connection routes drive
  the platform OAuth flows and enforce the store-email identity check
  ([spec 04 §1](04-platform-adapters.md)). **On Shopify the connection routes no longer drive
  the flow** — the merchant installs the registered app and the grant arrives from it
  ([ADR 0011](../decisions/0011-the-shopify-app-installs-the-backend-calls.md); the surface is
  §3a below). The identity check's source under that path is unresolved
  ([#123](https://github.com/wolfpackdata/pdpd-alpha/issues/123)).

## 2. Core endpoints by resource

Semantics per [spec 01](01-functional-specification.md); the families:

| Resource family | Operations | Notes |
|---|---|---|
| **account / session** | login, logout, signup, OAuth callback, list stores (the switcher) | Signup is desktop-only. |
| **stores** | create (wizard), connection status, read/write OAuth flows, settings, team (seats/roles — admin), context memory (admin layer admin-only; user layer self-only) | The wizard's proof step returns the best-seller payload (F2 ladder). |
| **catalog** | omnibox resolve (URL → PDP) & identifier search; ingestion status | Resolve refuses URLs outside connected stores (plagiarism gate). |
| **editor** | load PDP (versions, CSS, context, greyed-media state); NL turn (→ WIP PDP); undo; save-as-draft-PDP; drafts list/delete; asset upload + placement; on-request text diff | NL turns stream **[ASSUMPTION: SSE]**. WIP state is server-held (spec 03 §3). |
| **publish** | judge preview; publish (paid); clipboard package + "I pasted, now check" (free); field-mapping CRUD | Publish returns the judge report on refusal — the Preservation Report's data. |
| **versions** | Version Manager list (pdpd-changed only); per-PDP version dropdown; preview link; revert (single / bulk-run); load-version-into-editor | Revert bills nothing; bulk revert returns a job. |
| **bulk** | saved bulk actions CRUD (+ the always-present autosave); evidence submit/approve; bucket list + reorder; cost forecast (the three doors); run start/stop/continue-next-bucket; run status; confidence-sample fetch; review-bucket list | Forecast and meter are the same numbers. |
| **metrics** | tracker table (sort/filter/window params); per-SKU detail + baseline; hot filters | Population per R8; visibility per admin grants. |
| **sources** (add-on) | source CRUD + attestation; usability verdict; bindings; "look for changes now" (single/bulk); watches CRUD; watch-run digests; needs-review queue actions | Blocklist enforced at create. |
| **jobs & activity** | job list/status; activity log | Same endpoints back the mobile jobs view. |
| **notifications** | list, mark read; email preference | Digest-shaped for watch runs. |
| **usage & billing** | usage dashboard (today / month-to-date vs. caps); caps CRUD; credit balance/ledger; pre-buy and tier change **on the store's rail** — Stripe checkout for direct signups, Shopify Billing confirmation redirect for Shopify-sourced stores ([ADR 0012](../decisions/0012-shopify-native-billing.md)); rail webhooks; trial pull | Card is demanded at first bulk run, not before — **and never on the Shopify path**, where there is no card and no external checkout, only a Shopify approval. **A caps write must reject `pdpd_cap > shopify_capped_amount`** rather than accept a cap the outer ceiling will not honour. |

**Mobile scope:** the PWA-lite consumes: session login, stores list, metrics read, team
settings (admin write), version browse/read, jobs/activity read, notifications read, and
**revert** — enforced server-side as a scope on the session route group, not by UI absence
(ADR 0005). **[ASSUMPTION]** Same endpoints, mobile-scoped, rather than a parallel API.

## 3. Long-running operations

Ingestion, bulk runs, watch runs, bulk reverts, metrics sweeps: **202 + job id**; progress
via job status polling **[ASSUMPTION: polling in v1.0.0; SSE where the editor already
streams]**. Jobs expose per-item outcomes (the review bucket, sample, failures). Stop is a
state transition (`paused_between_buckets`, `stopped_at_cap`) — never data loss; a stopped
run's remainder materializes as a saved bulk action.

## 3a. The app-facing surface (Shopify) — **specified, not yet designed**

[ADR 0011](../decisions/0011-the-shopify-app-installs-the-backend-calls.md) puts a second
process in front of Shopify: the merchant installs
[`pdpd-shopify-app`](https://github.com/wolfpackdata/pdpd-shopify-app), and that app has things
to tell the backend. **This surface does not exist yet**
([#125](https://github.com/wolfpackdata/pdpd-alpha/issues/125)); it is named here so it is
designed rather than accreted.

It is a **distinct trust domain** from everything else in this document. The routes above are
called by a browser carrying a user session; these are called by a *server* carrying an app
credential, and they must refuse anything they cannot attribute to **both** a known app instance
and a known pdpd account. **The store remains the tenant boundary on every one of them** — the
invariant [#102](https://github.com/wolfpackdata/pdpd-alpha/issues/102) was filed for violating.

| Arrival | What it carries | The open question |
|---|---|---|
| **Grant intake** | A completed install: shop domain + offline access token | Where merchant identity comes from, since the token carries none ([#123](https://github.com/wolfpackdata/pdpd-alpha/issues/123)). The token itself lands in the secrets seam, never an ordinary column. |
| **Forwarded webhook** | A Shopify event the app has already HMAC-verified | Whether the app forwards the **raw signed payload** so the backend verifies independently, or the backend authenticates *the app* instead. **Double verification is the safer default and costs almost nothing.** |
| **Connection status** | *"Is this account's store connected yet?"* | Consumed by the onboarding wizard on return from the install ([#126](https://github.com/wolfpackdata/pdpd-alpha/issues/126)); it is what makes resume-where-you-left-off possible. |

**How these authenticate is unspecified** and is the subject of
[#124](https://github.com/wolfpackdata/pdpd-alpha/issues/124). An unauthenticated grant-intake
endpoint is a store-takeover primitive — anyone who can reach it could attach a store they do not
own, or overwrite the token for one already connected — so the channel is specified **before the
first token crosses it**.

## 4. Webhooks & events

- **Inbound platform webhooks** (per adapter): catalog changes → identifier index + rule
  caches; signature-verified, idempotent, replay-safe. **On Shopify these arrive via the app**
  (§3a) rather than direct from the platform, because app-specific subscriptions are delivered
  to the app's endpoints.
- **`app/uninstalled` is not an ordinary catalog event.** It is the merchant revoking consent,
  and the backend must act on it — destroy the stored credential, mark the store disconnected,
  stop scheduled work — rather than continue calling a store that has removed pdpd
  ([#127](https://github.com/wolfpackdata/pdpd-alpha/issues/127)). Distinct from `shop/redact`,
  which is a GDPR deletion obligation with its own semantics ([spec 08 §8](08-security-and-compliance.md)).
- **Stripe webhooks:** payment/subscription lifecycle. **Shopify-sourced merchants bill through
  Shopify's Billing API instead** ([#121](https://github.com/wolfpackdata/pdpd-alpha/issues/121)),
  so its subscription lifecycle events land here too once that lands.
- **No outbound webhooks in v1.0.0** — that is public-API surface (E1, later).

## 5. Rate limits & quotas — the anti-abuse guardrails

Summary 06 E2: guardrails on free **and** all paid plans, sized so no honest human hits
them, as safety — never quota (free editing stays truly unlimited as product policy).

- **Bot-signup detection** on signup/connect flows.
- **Concurrency limits** per user/store (parallel NL turns, parallel jobs).
- **Extreme fair-use throttles** on sustained abnormal call volume.
- **All thresholds live in a config file / admin interface editable by Ry** — never
  hard-coded. 429s carry honest copy and never fire mid-publish in a way that could strand
  a half-applied write (the publish sequence is atomic per spec 04 §5).
- Distinct from these: **per-store platform rate budgets** (adapter seam) and **spend
  caps** (the user's own brake) — three different mechanisms, never conflated.

## 6. Versioning policy

The API is internal and ships in lockstep with its only client — **no compatibility window
and no public version contract in v1.0.0**. Discipline kept anyway: the OpenAPI schema is
CI-checked so unintentional breaking changes fail loudly, and the mobile route's scope is a
named group so the later public API (E1) can be carved out as a versioned, documented
subset rather than a rewrite.

## Open questions

- [x] ~~`[ASSUMPTION]` markers: session lifetime, SSE vs. polling split, mobile-scope
  mechanism~~ — **defaults accepted by Ry 2026-07-17**; build-time detail, no longer open.
