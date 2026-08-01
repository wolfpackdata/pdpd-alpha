# 0009 — v1.0.0 application stack: Python/FastAPI + Postgres + React, queue-on-Postgres

| | |
|---|---|
| **Status** | **accepted** — Python is Ry's ruling; the delegated picks were **ratified by Ry 2026-07-17** (Pre-Development Questions, A1) |
| **Date** | 2026-07-16 |
| **Deciders** | Ry (backend language) · Claude under delegation (the rest) |
| **Source** | [summary 06, C2/C3](../pre-planning/summaries/06-build1-gating-rulings.md) · [`spec/02-technical-architecture.md`](../spec/02-technical-architecture.md) |

## Context

Ry ruled the backend language and delegated the rest: *"python backend, the rest up to your
decision. choose a stack that is known to play nice with shopify and e-commerce in general."*
Standing constraints the stack must satisfy: **Postgres is the sole primary datastore** —
accounts, version store, metrics events, job queue — unless the spec argues otherwise
(C3, consistent with [ADR 0002](0002-version-control-storage.md)); the cloud is **Azure**
([ADR 0006](0006-azure-as-the-cloud.md)); v1.0.0 may be **single-tenant** and the full stack
must run **locally, self-contained**, with one overridable data directory and port
([`spec/07`](../spec/07-test-instance.md), C1); the metrics tracker is already ruled as *"a
React sortable + filterable table"* (design sketches, 2026-07-16); and the judge needs a
browser-faithful HTML parse (judge research).

## Decision

| Layer | Pick | Why |
|---|---|---|
| **Backend** | **Python 3.12+ · FastAPI · Pydantic v2 · SQLAlchemy 2 + Alembic** | Python is ruled. FastAPI gives async I/O (the workload is API-call-heavy: platform APIs + model calls), typed request/response models, and a generated OpenAPI schema that *is* the internal contract [`spec/06`](../spec/06-api-surface.md) documents. |
| **Datastore** | **PostgreSQL 16** — one database for accounts, version store, metrics, **and the job queue** | C3. The queue runs on Postgres (`SELECT … FOR UPDATE SKIP LOCKED` via **Procrastinate** or an equivalent thin library) — no Redis/RabbitMQ. One datastore = one backup story, one local-run story, one test seam. |
| **The one argued deviation** | **Binary media in Azure Blob Storage; metadata/state in Postgres** (locally: files under the instance data directory) | Uploaded assets and page snapshots are blobs; storing them as bytes in Postgres bloats backups and PITR. This is the spec "arguing otherwise" narrowly: *state* stays in Postgres, *bytes* go to object storage behind a storage interface with a filesystem implementation for local runs. |
| **Frontend** | **React + TypeScript + Vite**; TanStack Table for grids; styling from the [design-system tokens](../design/03-design-system.md) (CSS custom properties), bespoke components | The metrics-tracker ruling already names React. SPA served by the backend; the mobile PWA-lite is a route of the same app with its own manifest ([ADR 0005](0005-mobile-support.md)). |
| **Platform adapters** | Thin first-party clients over **httpx** (Shopify GraphQL Admin API + OAuth; BigCommerce REST), not vendor SDK dependence | "Plays nice with Shopify" is better served by pinned API versions we control than by third-party SDK staleness; Shopify's own Python library is used where it genuinely helps (OAuth/session). **Build-time verification:** confirm current library fitness — this market moves. |
| **HTML parsing (judge)** | **html5lib** for the spec-compliant parse the judge's guarantees require; lxml only where browser-parity doesn't matter | The judge must reproduce what a browser does (foster-parenting, unbalanced tags — judge research §3). html5lib is the Python parser with WHATWG parity; its slowness is mitigated by fence-and-mask running on fragments, with caching. **Build-time verification:** benchmark at bulk scale; a parse5 sidecar is the named fallback if Python parsing can't hold the judge's latency budget. |
| **Model access** | **Anthropic-compatible client behind one internal interface**: Azure AI Foundry primary, Anthropic API from Azure compute as fallback | ADR 0006's rule, expressed in code as one seam. |
| **Auth** | Session cookies (server-side sessions in Postgres); Google OAuth via OIDC (authlib); email+password with argon2 | Summary 06 B2. Boring on purpose — no Azure AD B2C dependency, or the local run breaks. |
| **Billing** | ~~**Stripe** official Python SDK + webhooks~~ — **superseded by [ADR 0012](0012-shopify-native-billing.md)**: Stripe is the **direct-signup** rail; **Shopify-sourced merchants bill through Shopify's native Billing API** | Summary 06 B3 picked one rail before the App Store listing's requirements were examined. A listed app must charge through Shopify. |
| **Azure shape** | Container Apps (API + workers), Azure Database for PostgreSQL Flexible Server, Blob Storage, Key Vault, Azure Monitor | Managed everything, container-portable everything — nothing that can't be substituted locally. Detail in [`spec/02`](../spec/02-technical-architecture.md). |

## Alternatives considered

| Option | Why not |
|---|---|
| Django (+ DRF) | Batteries pdpd doesn't need (admin, its ORM) and a sync-first core where the workload is async API orchestration; FastAPI's typed contract generation serves spec 06 directly. |
| Celery + Redis for the queue | Violates C3 for no v1.0.0 gain: queue depth is bounded by platform rate limits, not broker throughput. Postgres SKIP LOCKED queues are proven at far beyond pdpd's v1.0.0 scale, and one datastore keeps the test instance one-directory. |
| Node/TypeScript backend | Would unify judge parsing on parse5 — but the backend language is ruled: Python. The parse5 sidecar remains the escape hatch for that one component. |
| Next.js / server-rendered frontend | pdpd is an authenticated tool, not a content site; no SEO need. An SPA + API keeps the mobile PWA-lite and the desktop app on one delivery mechanism. |
| Vendor e-commerce SDKs everywhere | Staleness risk we'd wear on every platform API version bump; thin pinned clients are the adapter pattern's own discipline. |

## Consequences

**What this buys us.** One language backend, one datastore, one deployable shape that runs
identically on a laptop and on Azure; a typed internal API contract for free; the ruled
React surface built on the ruled tokens.

**What it costs us.** We own thin platform clients (maintenance on API version bumps);
html5lib's speed has to be engineered around; queue-on-Postgres means we forgo a broker's
tooling.

**What it makes harder to change later.** The seams are deliberately the cheap-to-swap kind:
storage interface (Blob ↔ filesystem), model client (Foundry ↔ Anthropic), queue library
(behind job semantics), parser (behind the judge's extractor). The genuinely binding choices
— Python, Postgres, append-only versions, store tenancy — were already ruled elsewhere.

## Revisit when

A benchmark shows Python parsing can't meet the judge's bulk latency budget (→ parse5
sidecar); queue volume outgrows Postgres semantics (→ broker, post-v1.0.0);
multi-tenant SaaS work re-opens the deployment shape; or Ry overrules any delegated pick.
