# Observability & Operations

> **Status:** **written** — v1.0.0 spec batch, 2026-07-16. Assumptions are marked inline.
> **Built from:** summaries [01](../pre-planning/summaries/01-vision-and-core-concept.md) /
> [06](../pre-planning/summaries/06-build1-gating-rulings.md); ADRs
> [0002](../decisions/0002-version-control-storage.md) /
> [0006](../decisions/0006-azure-as-the-cloud.md) /
> [0009](../decisions/0009-v1-application-stack.md); [spec 02](02-technical-architecture.md).

## Purpose

Running pdpd: what we watch, what wakes us up, and what a merchant sees when something
breaks. v1.0.0 is single-tenant and operated by Ry — the bar is *legible and honest*, not a
NOC.

## 1. Metrics, logs, traces

**Stack [ASSUMPTION]:** Azure Monitor / Application Insights in the cloud; structured JSON
logs + a local metrics endpoint on local instances (nothing Azure-only on a required path —
ADR 0006).

The signals that matter, by what they protect:

| Protects | Signal |
|---|---|
| **The safety story** | Judge outcomes by tier (pass / soft / hard); **tier-2 escalation rate** (the D2 NFR watch-metric — the one number that silently breaks the economics); judge overrides (each is an event to read); **read-back failures** (each is a near-miss: platform mangled preserved content → auto-revert fired) |
| **Publishes** | Publish success/failure by cause; containment refusals by kind (builder vs. can't-verify); free-tier check pass/fail |
| **Bulk** | Queue depth + oldest-job age; runs by state; per-run published/skipped/failed by bucket; platform rate-budget consumption; resume events |
| **Money** | Token spend per operation/store (from `usage_event`); meter events vs. version commits (must be 1:1 — an invariant check, not a dashboard); cap-forecast doors taken; **billing-rail failures on both rails** — Stripe webhook failures *and* Shopify usage-record / subscription mutation failures ([ADR 0012](../decisions/0012-shopify-native-billing.md)), reported **per rail** so one rail's outage is never averaged away by the other's health; **`pdpd_cap <= shopify_capped_amount` violations** (an invariant, not a metric — a breach means metered work pdpd cannot bill) |
| **Platform edges** | Adapter API error/429 rates per platform + pinned version; webhook lag; ingest freshness |
| **The product's own metrics** | Metrics-sweep success per store; baseline-capture failures (**irreplaceable** — page on these, §3); report-fidelity mismatches |
| **Abuse** | Guardrail trips (bot-signup, concurrency, fair-use) — with Ry-editable thresholds alongside ([spec 06 §5](06-api-surface.md)) |

Traces **[ASSUMPTION]:** request-scoped tracing on the publish sequence and NL turns
(model gateway + adapter spans) — the two paths where latency NFRs live.

**Logs never contain:** platform tokens, passwords, customer/order data (which never enters
the system — spec 08 §7). Prompts are audit-log records, not log lines.

## 2. Per-merchant cost & usage visibility

Already a ruled product surface, not an ops afterthought (summary 01 §10.7): today's spend
on-screen; the settings Usage section (spend today / month-to-date vs. caps, bulk runs,
PDPs published, credits drawn); the pre-run estimate and the cap forecast fed by the same
`usage_event` stream ops reads — **one meter, two audiences**. The transparent-usage
pattern is also the market's lesson (research §10: hidden AI-cost pass-through breeds
distrust).

## 3. Alerting

**[ASSUMPTION — thresholds at build; the set is the spec]:** page-worthy — any read-back
failure/auto-revert; baseline-capture failure; judge hard-fail spike on a bulk run;
meter/version-commit mismatch; **billing-rail failures on either rail** — Stripe webhooks or
Shopify usage records ([ADR 0012](../decisions/0012-shopify-native-billing.md)), the latter
because an unrecorded usage charge is revenue that silently does not exist; watch-run failures
across stores;
queue stall (oldest job age); platform auth revocations. Notify-later — tier-2 escalation
rate above the D2 ceiling; adapter 429 pressure; cost-per-page drift; guardrail trip
clusters. Merchant-facing failures always speak in the two-register voice: what is safe
first, then what broke and the next step.

## 4. Runbook: a bad bulk write

The one emergency that matters most, pre-written:

1. **Stop:** halt the run (a state transition — between-bucket stops are the design;
   mid-bucket halt is clean because the meter/commit transaction is per page).
2. **Assess:** everything the run touched is grouped by `bulk_run_id` (ADR 0002's
   first-class grouping); the report shows published/skipped/failed by bucket; read-back
   near-misses are already flagged.
3. **Revert:** a **bulk run reverts in full, at no credit cost** — the same revert the
   merchant has (the mobile emergency case is this exact runbook in the merchant's hands).
4. **Verify:** post-revert read-backs confirm the pages match the restored versions.
5. **Explain:** the audit log has who/what/when/prompt; the merchant-facing account of what
   happened leads with what is safe now.
6. **Learn:** every page that needed this is a judge/golden-set candidate — the corpus
   grows by incident.

## 5. Backup & restore

- **Cloud:** Azure Database for PostgreSQL PITR (**[ASSUMPTION]** 14-day window) + daily
  blob-store snapshots; restore drills at milestone gates ([spec 09](09-testing-strategy.md)).
- **Local:** the data directory *is* the backup unit (spec 07) — a stopped instance's
  directory copies whole; documented in the end-user README voice.
- **Restore discipline:** restores land on a **test instance first**, verified, then
  promoted — never in place over production. The reset-to-fresh path is the test
  instance's only (spec 07 §5).
- **Retention interaction:** backup windows are stated in the terms alongside the 6-month
  purge (spec 08 §5) so "purged" is honest about recovery media.

## 6. Operational posture (v1.0.0)

Single-tenant, one operator (C1): deploys are container-image rolls with migrations
(Alembic) run explicitly; config changes (guardrail thresholds, model/prompt versions) are
tracked files, not console edits; the availability NFR (99.5% **[ASSUMPTION]**, planning 01
§5) is measured from the health endpoint; a public status page is **not** a v1.0.0
deliverable **[ASSUMPTION]** — merchant-facing failure copy carries the state instead.

## Open questions

- [ ] `[ASSUMPTION]` markers: monitoring stack shape, alert thresholds, PITR window, trace
  scope, status-page deferral — ratify at build.
