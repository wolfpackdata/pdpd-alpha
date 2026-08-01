# Security & Compliance

> **Status:** **written** — v1.0.0 spec batch, 2026-07-16. Assumptions are marked inline.
> **Built from:** summaries [01](../pre-planning/summaries/01-vision-and-core-concept.md) /
> [04](../pre-planning/summaries/04-store-context-memory.md) /
> [06 (E2/E3/C1)](../pre-planning/summaries/06-build1-gating-rulings.md); ADRs
> [0004](../decisions/0004-external-source-ingestion-and-legal-posture.md) /
> [0006](../decisions/0006-azure-as-the-cloud.md).
> **Amended 2026-07-31:** [ADR 0011](../decisions/0011-the-shopify-app-installs-the-backend-calls.md)
> adds an unwritten credential boundary (§1a) and [ADR 0013](../decisions/0013-paid-first-and-write-at-install.md)
> removes the staged write grant on Shopify (§1). **Two items in §1 are open blockers, not
> polish:** the token hand-off channel ([#124](https://github.com/wolfpackdata/pdpd-alpha/issues/124))
> and the store-email identity source ([#123](https://github.com/wolfpackdata/pdpd-alpha/issues/123)).

## Purpose

pdpd holds write credentials to live storefronts. That is the entire security story in one
sentence, and it sets the bar for everything below.

## 1. Credentials & tokens

- Platform tokens (read and write connections) are **encrypted at rest**; keys live in
  **Azure Key Vault** in the cloud and the data-directory keyring locally (ADR 0009 /
  spec 07). Tokens are referenced (`token_ref`), never inlined in app tables, logs, or
  prompts.
- **Two connections — and, on most platforms, two consents:** the read connection is mandatory
  (the plagiarism gate); **write is a separate, explicit authorization**, requested at first
  publish — never at signup. Both must authenticate as an **email associated with the official
  store account**; a token from an unaffiliated identity is rejected and never stored.
  > **Shopify is the exception.** `write_products` is granted **at install, together with the
  > read scopes** ([ADR 0013](../decisions/0013-paid-first-and-write-at-install.md)) —
  > adding a scope to a live app re-prompts every installed merchant, so the scope set is
  > settled at declaration time. **The security properties are unchanged and now rest entirely
  > on pdpd's own enforcement**: never create or delete, mapped fields only, no theme scope,
  > explicit per-change approval. The staged grant used to be an externally visible proof of
  > that restraint; on Shopify it no longer is, which raises rather than lowers the bar on the
  > enforcement itself.
  > ⚠️ **Unresolved on Shopify.** Under
  > [ADR 0011](../decisions/0011-the-shopify-app-installs-the-backend-calls.md) the merchant
  > authorizes by installing the registered app, and Shopify's **offline access token is
  > shop-scoped — it carries no user identity and no email**. The requirement above is
  > therefore **stated but unenforceable on the Shopify path today**. It is not softened here;
  > it is resolved by [#123](https://github.com/wolfpackdata/pdpd-alpha/issues/123), which must
  > either supply a real identity source or restate the requirement. Shipping the connect path
  > without settling it would mean pdpd claiming a check it does not perform.

- Stripe keys and webhook secrets: Key Vault; webhook signatures verified.
- App passwords: argon2; Google OIDC as the alternative. No password ever logged.
  **[ASSUMPTION]** Standard lockout/rate-limits on auth endpoints, under the E2 guardrail
  config.

### 1a. The app → backend token hand-off (Shopify) — **an unwritten security boundary**

[ADR 0011](../decisions/0011-the-shopify-app-installs-the-backend-calls.md) means every Shopify
install ends with the **Node app holding a credential the Python backend needs**. That credential
crosses a network boundary between two processes, in two languages, in two repos.

**The direction is settled (app → backend); the mechanism is not**
([#124](https://github.com/wolfpackdata/pdpd-alpha/issues/124)). What has to be decided, and
why each matters:

- **Transport.** Push from the app, pull by the backend, or via a shared secret store. Not
  equivalent: the pull model gives the backend standing credentials on the app's session
  database, which is the concentration of access this boundary exists to avoid.
- **Mutual authentication, both directions.** An endpoint that accepts *"here is a shop domain
  and a token"* without proving the caller is **a store-takeover primitive** — it would let
  anyone who can reach it attach a store they do not own, or overwrite the token for one already
  connected. This is the single highest-risk item in this document.
- **Rotation.** Re-installs and scope changes issue new tokens; the backend must converge on the
  current one with no human in the loop.
- **Revocation.** Uninstall must destroy the backend's copy
  ([#127](https://github.com/wolfpackdata/pdpd-alpha/issues/127)) — a credential that outlives
  the merchant's consent is the failure this boundary is meant to prevent.
- **Storage on arrival.** The token is credential material: it lands in the secrets seam behind
  a `token_ref` like any other platform token, never an ordinary column.

**The specification lands before the first token crosses**, not during integration. The app's own
Prisma `Session` table is likewise credential storage, not ordinary state, and is treated as such
in that repo.

## 2. Least-privilege scopes, per platform

- **Read scopes at connect; write scopes only for the designated write surfaces** —
  products/fields/media as mapped, reports for metrics.
- **No theme-write scope, on any platform, ever** — hard constraint #3's cheapest proof to
  an app reviewer. Theme-**read** (for CSS) is requested only if the platform's posture
  makes it reasonable; the CSS upload path is the fallback (build-time verification,
  spec 04 §2).
- Scope lists are pinned per adapter and reviewed on every platform API version bump.

## 3. Tenancy isolation

**The store is the tenant boundary** (ADR 0002), enforced in the data model even while the
v1.0.0 deployment is single-tenant (summary 06 C1):

- Every store-scoped row carries `store_id`; every query path is store-scoped by
  construction; cross-store reads exist only at the account layer (the store switcher's
  list).
- One merchant's catalog, versions, media, metrics, and context memory can never reach
  another's — including through prompts: a model call's grounding is assembled from one
  store's data only.
- The single-tenant allowance is a **deployment** simplification, not a data-model one —
  which is what keeps multi-tenant later a deployment change (planning 08 A9).

## 4. Audit log

Append-only ([spec 03 §9](03-data-model.md)): **who changed which page, when, and via which
prompt** — every publish, revert, bulk approval, judge override (typed, attributed),
settings change, connection grant, and cap/credit event. The activity log surface (desktop
+ mobile) reads from it; **the mobile jobs/activity view exists partly as a security
requirement** (summary 03 §3.5). Retention: life of the store + the §5 window.

## 5. Data retention & deletion (ruled — summary 06 E3)

- On **store disconnect or account deletion**: all store-scoped data enters a **retention
  hold of up to 6 months** — kept purely so a customer can retrieve lost data — then
  **purged**.
- A **purge-on-request is honored but not openly offered.**
- **Public copy states data is "automatically purged" without stating a date; the actual
  period lives in the terms.**
- Mechanics **[ASSUMPTION]:** disconnect stamps `disconnected_at`; a scheduled job purges
  rows + blobs at +6 months; purge is verified (blob store swept by store prefix); backups
  age out on the backup schedule (spec 10 §5) so purged data leaves recovery media within
  the backup retention window — stated in the terms alongside the period.

## 6. Permission model inside a store

- Roles: **admin** and **regular**, per store (seats are store-scoped, B1).
- **All AI settings in admin settings — including the admin store-level context — are
  admin-only.** The **store-user-level context is the deliberate exception**: any user
  edits their own, inside their own session (summary 04 §5).
- Metrics/ROI: admin by default; per-user enablement by an admin (R7 Q25).
- Team settings: admin; editable remotely from the mobile view (the on-the-road unblock).
- Write-affecting acts (publish approval, bulk approval, judge override, revert) —
  **[ASSUMPTION]** available to any seat, since the evidence/approval gates are the
  control; per-role publish restriction is a post-v1.0.0 candidate if real teams ask.

## 7. Content & ingestion compliance

- **External sources:** ADR 0004's posture is the compliance boundary — user-provided
  sources only, Terms attestation, single exact URL fetched directly, no crawling, never
  log in / never evade, source blocklist (social, search, marketplaces), self-rate-limited.
  ⚖️ **Counsel must review the ingestion design and attestation/indemnity language before
  operating** — tracked as [#8](https://github.com/wolfpackdata/pdpd-alpha/issues/8);
  build-1 ships placeholders.
- **Customer data minimization:** pdpd works on product content; **orders and customers
  stay out of pdpd's logs and prompts** — ingestion touches the catalog, not the buyers.
  Platform report reads are aggregate KPIs per SKU.
- **Prompts are records:** the audit log stores them (§4), so the same minimization applies
  at capture time.

## 8. Marketplace compliance

- **Shopify:** build-1 requires **developer approval** (the app working for the test store);
  the App Store listing — and its full review (scope justifications, data-use disclosures,
  GDPR webhooks **[ASSUMPTION — verify at listing time]**) — is post-build-1 (D5a). The
  security story above (separate write consent, no theme scope, field-scoped writes,
  additive-only media) is written to be the answer an app reviewer wants. The **registered app
  is `pdpd-shopify-app`** and the merchant installs it as part of onboarding
  ([ADR 0011](../decisions/0011-the-shopify-app-installs-the-backend-calls.md)); its mandatory
  compliance webhooks (`customers/data_request`, `customers/redact`, `shop/redact`) are
  subscribed and return 2xx today. **`customers/redact` no-ops, which is correct only while pdpd
  holds no customer data** — adding `read_orders` or `read_customers` would make that handler a
  live obligation.
- **Shopify billing:** Shopify-sourced merchants are billed through **Shopify's native Billing
  API**, not Stripe ([#121](https://github.com/wolfpackdata/pdpd-alpha/issues/121)), which
  *simplifies* the PCI story on that path — charges land on the merchant's own Shopify invoice
  and pdpd sees no payment instrument at all. A Shopify-sourced merchant must never be sent to
  an external checkout; reviewers reject that.
- **BigCommerce:** marketplace requirements deferred with the listing; API-credential
  operation until then (spec 04 §3).
- **Stripe:** PCI stays Stripe's — pdpd never touches card numbers (Checkout/Elements).

## 9. Anti-abuse (summary 06 E2)

Guardrails on free and all paid plans — bot-signup detection, concurrency limits, extreme
fair-use throttles — sized so no honest human hits them, **editable by Ry in a config file
or admin interface**, and distinct from spend caps (the user's brake) and platform rate
budgets (the adapters'). Details: [spec 06 §5](06-api-surface.md).

## Open questions

- [ ] Counsel review of ingestion attestation/indemnity ([#8](https://github.com/wolfpackdata/pdpd-alpha/issues/8)) — required before operating.
- [ ] `[ASSUMPTION]` markers: purge mechanics vs. backup windows (§5), per-role publish
  rights (§6), listing-time compliance items (§8).
