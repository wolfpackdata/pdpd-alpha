# Technical Architecture

> **Status:** **written** — v1.0.0 spec batch, 2026-07-16. The stack decision is pinned in
> [ADR 0009](../decisions/0009-v1-application-stack.md) (Python ruled by Ry; the rest
> Claude's picks under the C2 delegation). Assumptions are marked inline.
> **Built from:** summaries [01](../pre-planning/summaries/01-vision-and-core-concept.md) /
> [06](../pre-planning/summaries/06-build1-gating-rulings.md), ADRs
> [0002](../decisions/0002-version-control-storage.md) ·
> [0005](../decisions/0005-mobile-support.md) ·
> [0006](../decisions/0006-azure-as-the-cloud.md) ·
> [0009](../decisions/0009-v1-application-stack.md).

## Purpose

How the system is put together: services, boundaries, and the flow of a change from
natural-language request to live page.

## 1. System diagram

```
                        ┌────────────────────────────────────────────────┐
                        │                 React SPA (Vite)               │
                        │   desktop app          mobile PWA-lite route   │
                        └───────────────┬────────────────────────────────┘
                                        │ internal API (spec 06)
                        ┌───────────────▼────────────────────────────────┐
                        │            FastAPI application                 │
                        │  auth/sessions · stores · editor · publish     │
                        │  versions · bulk · metrics · sources · billing │
                        └──┬─────────────┬─────────────┬─────────────────┘
                           │             │             │
              ┌────────────▼──┐   ┌──────▼──────┐   ┌──▼──────────────┐
              │ Postgres 16   │   │ Job workers │   │ Model gateway   │
              │ everything:   │◄──┤ (queue ON   │──►│ Claude on Azure │
              │ accounts,     │   │  Postgres,  │   │ AI Foundry ·    │
              │ version store,│   │ SKIP LOCKED)│   │ Anthropic API   │
              │ metrics, jobs │   └──────┬──────┘   │ fallback        │
              └───────┬───────┘          │          └─────────────────┘
                      │            ┌─────▼──────────────────────────┐
              ┌───────▼───────┐    │ Platform adapters (plugins)    │
              │ Object storage│    │ Shopify · BigCommerce ·        │
              │ (blobs only:  │    │ (WooCommerce: interface now,   │
              │ media, page   │    │  implementation later — ADR    │
              │ snapshots)    │    │  0007)                         │
              └───────────────┘    └─────┬──────────────────────────┘
                                         │ REST · GraphQL Admin API
                                   ┌─────▼───────────┐
                                   │ Merchant stores │
                                   └─────▲───────────┘
                                         │ install · OAuth consent · webhooks
                        ┌────────────────┴───────────────────────────────┐
                        │  pdpd-shopify-app — Node · React Router 7       │
                        │  SEPARATE DEPLOYABLE · separate repo (ADR 0011) │
                        │  install/OAuth · webhook receipt                │
                        │  thin embedded admin UI · Prisma sessions       │
                        └────────────────┬───────────────────────────────┘
                                         │ offline access token + forwarded
                                         ╵ webhooks → the FastAPI app above
                                           (channel unspecified — #124)
```

**One deployable for pdpd itself** — the **workers are the same codebase** run in worker mode,
which is what keeps the local/self-contained requirement (§6) honest.

**Shopify adds a second, separately-deployed process** that pdpd owns but does not run in the
same image: the registered app
[`pdpd-shopify-app`](https://github.com/wolfpackdata/pdpd-shopify-app). It exists because
Shopify grants install/OAuth surfaces, app-specific webhooks, and App Store distribution only to
a registered app. **It never calls the Admin API and never writes to a store** — it installs,
receives, and hands off; the adapter does the rest
([ADR 0011](../decisions/0011-the-shopify-app-installs-the-backend-calls.md), full contract in
the [role brief](../integrations/shopify-app.md)).

Two consequences worth stating where the topology is drawn, because they are properties of the
*boundary* rather than of either process:

- **A credential crosses a process boundary on every install.** The direction is app → backend;
  the transport, mutual authentication, rotation, and revocation are **unspecified**
  ([#124](https://github.com/wolfpackdata/pdpd-alpha/issues/124)). Until they are, the arrow in
  the diagram is a decision, not a design.
- **The local/self-contained requirement now has an edge.** A factory-fresh pdpd on a laptop can
  run everything in this diagram *except* a real Shopify install, which needs a publicly
  reachable HTTPS origin Shopify can redirect to and POST webhooks at. Local development uses
  the Shopify CLI's dev tunnel; **[spec 07](07-test-instance.md)'s guarantee is untouched** —
  the test instance still runs beside production against mock transports.

## 2. Components and boundaries

| Component | Responsibility | Boundary rule |
|---|---|---|
| **SPA** | Desktop app + the mobile PWA-lite route (own manifest, standalone display, online-only). | Talks only to the internal API. The mobile route reaches only read APIs + the revert and team-settings writes (ADR 0005). |
| **API service** | Auth/sessions, request handling, the editor loop's orchestration, enqueueing jobs. | Stateless; all state in Postgres/objects. |
| **Job workers** | Ingest, bulk runs, watch runs, metrics sweeps, notification digests. | Pull from the Postgres queue (`FOR UPDATE SKIP LOCKED`); every job idempotent per item; per-store rate budgets enforced here. |
| **Platform adapters** | Auth, ingestion, write-back, reports, webhooks — one per platform behind one interface ([spec 04](04-platform-adapters.md)). | Nothing outside an adapter touches a platform API. The normalized model (spec 03) is the only currency crossing the boundary. |
| **`pdpd-shopify-app`** (separate repo + deployable) | Shopify install and OAuth consent, webhook receipt and HMAC verification, the thin embedded admin page. Holds the Shopify session of record in Prisma. | **Never calls the Admin API; never writes to a store; never becomes a second source of truth** — no catalog, PDP content, or version history in Prisma (ADR 0011). Acting on a webhook is the backend's job; the app verifies and forwards. |
| **Model gateway** | One internal interface over Claude on Azure AI Foundry, with the Anthropic API (from Azure compute) as the version-lag fallback (ADR 0006). | Nothing outside the gateway calls a model. Token accounting hangs here. |
| **Judge & containment** | Deterministic tier-1 extractors + the containment primitive; tier-2 escalation goes through the model gateway. | The publish veto is deterministic code — a model result can never pass a page (judge research). |
| **Postgres** | Accounts, stores, versions (ADR 0002's four fixed properties), metrics events, credits/usage, jobs, audit log. | The sole primary datastore (C3). |
| **Object storage** | Binary blobs only: uploaded media, page-read snapshots. Azure Blob in cloud; files under the data directory locally. | Metadata always in Postgres; blobs addressed by content hash. The one argued C3 deviation (ADR 0009). |

## 3. A single request, end to end

*"Make this conversational and put the part numbers in a table"* → published:

1. **Load:** omnibox URL paste → API resolves the PDP from the identifier index → loads the
   pristine/live version, its template's CSS, and injects context memory (admin layer +
   this user's layer).
2. **Generate:** API composes the prompt (page fragment **fence-and-masked** — load-bearing
   entities tokenized before the model ever sees the page), calls the model gateway →
   renders the WIP PDP in the loaded CSS → SPA shows the carousel.
3. **Iterate:** each turn overwrites the WIP PDP (undo kept client- and server-side
   **[ASSUMPTION: last N turns server-side]**); "save as draft PDP" persists a fork.
4. **Approve → publish:** API re-reads the live page whole (snapshot to object storage) →
   judge tier 1 (tier 2 only on unclassifiables) → adapter pushes the mapped fields →
   read-back → containment + manifest re-check → version row committed (`live_from` now,
   predecessor's `live_until` closed) → diff filed → response.
5. **After:** metrics baseline exists from first edit; the SKU joins the tracked population;
   the audit log has who/what/when/prompt.

A **bulk run** is this same pipeline fanned out by a worker over a bucket list, with the
evidence gate in front, the meter/cap check in-line, and read-back per page.

## 4. Scale strategy (million-page catalogs)

The rulings make scale an architecture property, not a feature (summary 01 §9, R4):

- **Nothing O(catalog)** on an interactive path; catalog work is jobs + the identifier
  index.
- **The judge's economics:** tier 1 deterministic on 100% of pages; **template clustering**
  (structural signature per page → tens of clusters per catalog) bounds anything expensive;
  verdict caches key on content hashes so unchanged pairs never re-judge.
- **Bulk fan-out** is a queue with: per-store **platform rate budgets**, partial-failure
  semantics (bucket, don't stall), resumability (a run interrupted anywhere continues
  without double-publish/double-bill — the meter event and the version commit are one
  transaction), and **staged rollout** as the human-scale instrument.
- **Version storage** is the largest thing pdpd owns at scale: content-addressed rows
  dedupe identical bodies; large bodies over a threshold **[ASSUMPTION: ~256 KB]** go to
  object storage by hash with the row keeping the pointer.
- **Metrics** is an append-only event/snapshot model designed so the paid KPI list can
  change cheaply (post-build-1 experiment, R2).

## 5. Deployment topology & environments

| Environment | Shape | Notes |
|---|---|---|
| **Production** | Azure: Container Apps (API + workers) · Azure Database for PostgreSQL Flexible Server · Blob Storage · Key Vault (platform tokens, Stripe keys) · Azure Monitor | Single-tenant is acceptable for v1.0.0 (C1). |
| **Local production-adjacent / dev** | The same containers (or bare processes) on a workstation; Postgres local; blobs on the filesystem under the data directory | The full stack **must** run locally, self-contained (C1) — no Azure-only service on any required code path. |
| **Test instance** | A second local instance with its own data directory + ports, running **simultaneously** with any other instance | [`spec/07`](07-test-instance.md) — the SOP seam; also the automated-test harness. |

**Configuration seam:** every mutable-state location resolves from **one data directory**
(`PDPD_DATA_DIR`) and every listener from one port set (`PDPD_PORT` et al.), overridable
**per-process only** — this is the architectural decision spec 07 exists to protect, and it
is made here, before the first line of storage code.

## 6. The mobile delivery surface

One SPA, a dedicated `/m` route family (**[ASSUMPTION]** on the path shape): its own web
manifest (home-screen icon, `display: standalone`), online-only, phone-breakpoint layouts
only. The API exposes the mobile surface as the read endpoints plus exactly two writes
(revert, team settings) — enforced server-side by scope, not merely by UI absence
([spec 06](06-api-surface.md)). Auth issues mobile sessions for accounts onboarded on
desktop; no signup or store-connect flows exist on the route.

## 7. Cross-cutting concerns

- **Identity:** app login (email+password / Google OIDC) is distinct from store identity
  (store-email OAuth); both modeled in [spec 03](03-data-model.md). **Write scope is a second
  consent on BigCommerce/WooCommerce, but is granted at install on Shopify**
  ([ADR 0013](../decisions/0013-paid-first-and-write-at-install.md)). Store identity
  itself is unresolved on the Shopify install path — the offline token carries none
  ([#123](https://github.com/wolfpackdata/pdpd-alpha/issues/123)).
- **Tenancy:** the store is the tenant boundary in every table (ADR 0002) even while the
  deployment is single-tenant — the isolation the data model enforces is what makes
  multi-tenant later a deployment change, not a redesign.
- **Secrets:** platform tokens encrypted at rest, keys in Key Vault (cloud) / the data
  directory's keyring (local) ([spec 08](08-security-and-compliance.md)).
- **Cost accounting:** every model call and platform call is attributed (store, user,
  operation, job) at the gateway/adapter seam — the source for spend caps, the usage
  dashboard, and the D2 judge-efficiency NFR measurements.
- **Observability:** [spec 10](10-observability-and-ops.md); the job queue, judge
  escalation rate, and read-back failures are first-class metrics.

## Open questions

- [x] ~~The `[ASSUMPTION]` markers (server-side undo depth, blob threshold, mobile route
  shape)~~ — **defaults accepted by Ry 2026-07-17**; build-time detail, no longer open.
- [ ] html5lib performance at bulk scale — benchmark; parse5 sidecar is the named fallback
  (ADR 0009).
