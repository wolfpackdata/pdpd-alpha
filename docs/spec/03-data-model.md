# Data Model

> **Status:** **written** — v1.0.0 spec batch, 2026-07-16. Schema-level (entities, key
> fields, invariants) — DDL is build work. Assumptions are marked inline.
> **Built from:** ADR [0002](../decisions/0002-version-control-storage.md) (the four fixed
> properties) · summaries [01](../pre-planning/summaries/01-vision-and-core-concept.md) /
> [02](../pre-planning/summaries/02-external-source-context.md) /
> [04](../pre-planning/summaries/04-store-context-memory.md) /
> [06](../pre-planning/summaries/06-build1-gating-rulings.md) · ADR
> [0003](../decisions/0003-external-source-group-rules-and-field-access.md).

## Purpose

The normalized product/PDP schema — deliberately independent of any single platform's
object model, so platform support stays a plugin decision (ADR 0001's binding requirement).
Everything lives in **Postgres** (C3); binary blobs live in object storage addressed by
content hash, metadata here (the one argued deviation, ADR 0009).

## 0. Fixed invariants (expensive to retrofit — from ADR 0002)

1. **Append-only, content-addressed versions** — a version row is never mutated.
2. **Temporal validity** (`live_from` / `live_until`) on every version.
3. **`bulk_run_id`** as a first-class grouping — a bulk run is one revertable unit.
4. **The store — not the account — is the tenant boundary.** Every store-scoped table
   carries `store_id`, enforced by FK + row-level convention even while the deployment is
   single-tenant.

## 1. Identity & tenancy

| Entity | Key fields | Notes |
|---|---|---|
| **account** | id, created_at | The thin identity layer — exists for store switching only (B1). Carries the **billing-rail reference** and the once-ever trial flag. **Two rails exist** ([ADR 0012](../decisions/0012-shopify-native-billing.md)): a Stripe customer reference **[ASSUMPTION: customer per account, subscription per store]** for direct signups, and, for Shopify-sourced stores, a **Shopify subscription reference that hangs off the *store*, not the account** — Shopify bills a shop, so an account with stores on both rails is a supported shape and neither reference may be assumed present. |
| **user** | id, account_id, email, auth (argon2 hash \| google_oidc_subject), created_at | pdpd login (B2). No global roles — roles are per store. |
| **store** | id, account_id, platform (`shopify` \| `bigcommerce` \| `woocommerce`-reserved), name, public_base_url, **tier**, trial/tier dates, settings | The tenant. Tier, seats, caps, settings all hang here (B1). |
| **store_user** | store_id, user_id, **role** (`admin` \| `regular`), metrics_visibility (bool, default false for regular), created_at | The seat. Seat-band enforcement counts these per store. |
| **store_connection** | store_id, scope (`read` \| `write`), platform identity (store-email), token_ref (encrypted; Key Vault/keyring pointer), granted_by user, granted_at, status | Two rows max — read (mandatory, the plagiarism gate) and write. **The two rows are the model on every platform; what varies is *when* the write row appears** — at a second consent on BigCommerce/WooCommerce, at install on Shopify, where both scopes are granted together ([ADR 0013](../decisions/0013-paid-first-and-write-at-install.md)) and the two rows are written from one grant. A connection whose identity check failed is never stored. |

## 2. Catalog & PDP

| Entity | Key fields | Notes |
|---|---|---|
| **pdp** | id, store_id, platform_product_id, platform_variant_id?, **identifiers** (sku, upc, parent_id, title, url — the omnibox index), template_ref, tracked (bool), created_at | The normalized page identity. `title` is whichever store field the user mapped as Title. |
| **catalog_dimensions** | store_id, taxonomy (tags, collections, product_types, vendors/brands), template inventory, **proposed_buckets** (from URL/tags/brand), learned_at | The catalog-dimensions agent's output; input to bulk buckets and CSS-consistency checks. |
| **css_template** | id, store_id, source (`api` \| `upload`), content_hash → blob, variant signature, fetched_at | One loaded per editing session; bulk verifies target-vs-loaded consistency. Never written back. |
| **field_mapping** | store_id, pdp_field (`description` \| `bullets` \| `seo_description` \| `tags` \| `media` \| `title_readonly`), platform field/metafield address, mapped_by, mapped_at | **No row = pdpd does not read or write that field.** No defaults, ever (R7 Q15). Title mapping is read-only by construction. |

## 3. Versions & editing

| Entity | Key fields | Notes |
|---|---|---|
| **pdp_version** | id, store_id, pdp_id, **content_hash** (body over threshold → blob pointer), field payloads (mapped fields only), **kind** (`baseline` \| `published` \| `draft`), provenance (`pdpd_push` \| `verified_paste` \| `revert_of` version_id), **live_from / live_until**, **bulk_run_id?**, created_by, judge_report_ref, diff_ref, created_at | Append-only. `baseline` = the pristine original, kept forever. `published` rows are undeletable. `draft` rows are the **draft PDPs** — deletable, lifetime-managed (30 d saved). NL iterations are never rows. A revert appends a new row (`revert_of`). |
| **wip_state** | store_id, pdp_id, user_id, current body, undo stack (last N turns **[ASSUMPTION]**), loaded_version_id?, updated_at | The **WIP PDP** — ephemeral by design; 3-day abandoned lifetime; never enters version history. |
| **media_item** | id, store_id, pdp_id?, blob hash, kind (`image` \| `youtube_link`), **added_by_pdpd** (bool, from day one — the provenance flag), state (`draft` \| `published` \| `greyed_out` \| `confirmed_removed`), position (never primary for pdpd-added), lifetimes follow the owning draft | The Published Assets Library = `published` items per store (pdpd-published only). The greyed-out reconciliation states live here. |
| **judge_report** | id, version_id, tier reached, manifest delta, outcome (`pass` \| `soft_fail` \| `hard_fail`), overrides (typed, per-product, logged), created_at | The Preservation Report's data. |

## 4. Bulk

| Entity | Key fields | Notes |
|---|---|---|
| **saved_bulk_action** | id, store_id, label, status (`autosave` \| `named`), **exemplar_version_id** (a reference, never a copy), **selection_rule** (kind: catalog/collection/url_pattern/title_pattern + params), resolved set snapshot, cost_estimate_at_save, saved_at, created_by | The saved bulk setup (E4's name). The **rule re-resolves at run time** — a saved intention, not a work order. There is always exactly one `autosave` row per store/user. |
| **bulk_run** | id, store_id, saved_bulk_action_id, evidence (exemplar version + user approval + verified-at), state (`pending_evidence` \| `approved` \| `running` \| `paused_between_buckets` \| `stopped_at_cap` \| `done`), totals, created_at | The `bulk_run_id` every touched version carries. Revertable in full. |
| **bulk_bucket** | id, bulk_run_id, derivation (collection/tag/url/type/vendor/template \| `size_fallback` — announced), user_order, state, counts (published/skipped/failed) | pdpd-defined, user-ordered. Buckets are disjoint and non-empty by construction. Also the confidence sample's stratification key. |
| **bulk_page_outcome** | bulk_run_id, bucket_id, pdp_id, outcome (`published` \| `flagged_skipped` \| `css_mismatch` \| `judge_failed` \| `error`), version_id?, sampled (bool) | Per-page idempotency anchor — a resumed run consults this before touching a page. Only `published` rows meter. |

## 5. Money & usage

| Entity | Key fields | Notes |
|---|---|---|
| **credit_ledger** | store_id, entry (signed), kind (`purchase` \| `allotment` \| `meter_debit` \| `rebate` \| `adjustment`), unit price, bulk_run_id? / version_id?, created_at | Append-only ledger; balance = sum. **Credits never expire** — no expiry column exists on purpose. The meter debit and the version commit are one transaction. |
| **spend_cap** | store_id, daily, monthly (defaults per tier ⚠️ placeholders; never null — removal is an explicit flag) | The user's brake, never modeled as a revenue ceiling. |
| **usage_event** | store_id, user_id?, kind (model call / platform call / publish / judge), cost attribution, job_id?, created_at | Feeds the Usage dashboard, the cap forecast, the D2/D3 NFR measurements, and the 3× telemetry loop (hours-in-tool vs. pages published). |

## 6. Metrics

| Entity | Key fields | Notes |
|---|---|---|
| **tracked_sku** | store_id, pdp_id, reason (`sold_window` \| `pdpd_published`), since | Population per R8: free = sale in trailing 30 d; paid = trailing 2 y; pdpd-published always. |
| **metrics_baseline** | pdp_id, captured_at (= first edit, every tier), KPI snapshot (trailing 30/90/365 at t₀) | Irreplaceable — captured before anything publishes. |
| **metrics_observation** | pdp_id, observed_at, source (platform report id), KPI values (kv — the event model must keep the paid KPI list cheap to change, R2) | Read from the platform's reports; never our own tracking. Version join is temporal: `live_from`/`live_until` answers "which version earned this." |

## 7. External sources (add-on)

Per ADR 0003's shapes:

| Entity | Key fields | Notes |
|---|---|---|
| **external_source** | id, store_id, kind (`url` \| `spreadsheet` \| `pdf`), address/blob, **is_manufacturer**, attestation (user, at), usability verdict, content_hash | Exact attested URL only; blocklist enforced at create. |
| **source_binding** | source_id, pdp_id, bound fields (part_number / fit / spec metadata / user-designated metafields — **default none**) | The field-to-source relations; one or two at a time by design intent. |
| **source_group_rule** | id, store_id, source_id, predicate (brand/vendor, tag, title/url contains, type, identifier), per-platform resolver params, created_at | Platform-neutral dynamic rule pdpd owns; re-evaluated against the platform filter API; new matches auto-inherit. |
| **relevance_verdict** | (source content_hash, product content_hash) **cache key**, outcome (`linked` \| `excluded` \| `needs_review`), stage reached (identifier / lexical / model), at | The heuristics-cascade cache — unchanged pairs never re-judge. `needs_review` feeds the review queue. |
| **watch** | source_id (or rule_id), preset (`monthly` \| `q` \| `semi`) + day/month-set, enabled | Fixed presets only. |
| **watch_run** | watch_id, ran_at, detections, **digest notification id** | One digest per run, never per page. |

## 8. Context memory

| Entity | Key fields | Notes |
|---|---|---|
| **store_context** | store_id (unique), text (≤ 2,000 chars, enforced), updated_by (admin), updated_at | Admin layer — injected into every AI surface. Admin-only edit (with all AI settings). |
| **store_user_context** | (store_id, user_id) unique, text (≤ 2,000 chars), updated_at | User layer — that user's sessions only; persists; non-blank drives the session reminder. Admin wins on conflict (precedence is prompt-assembly order + instruction, not schema). |

## 9. Jobs, notifications, audit

| Entity | Key fields | Notes |
|---|---|---|
| **job** | id, store_id, kind (ingest / bulk / watch / metrics / digest), state, progress, payload, per-item cursor, attempts, created_at | The Postgres queue row (`SKIP LOCKED`). Everything long-running is one of these; the mobile jobs/activity view reads this + audit. |
| **notification** | id, store_id, user scope, kind, digest payload, read_at, email_sent? | In-app always; email optional per user setting. |
| **audit_log** | id, store_id, user_id?, action, subject (pdp/version/run/setting), **prompt text where applicable**, at | Who changed which page, when, via which prompt ([spec 08](08-security-and-compliance.md)). Append-only. |

## 10. Per-platform mapping — what is lossy, and what we do about it

The normalized model is the only currency; each adapter documents its lossy edges
([spec 04](04-platform-adapters.md)):

| Concern | Shopify | BigCommerce | Policy |
|---|---|---|---|
| Description body | `descriptionHtml` or a user-mapped metafield | product `description` or custom field | The user maps it — never assumed (field_mapping). |
| Metafields | namespaced metafields (+ definitions for discovery) | custom fields + metafields (cross-app `permission_set` gaps) | Discovery offers; **read/write only user-designated** (ADR 0003). Gaps only matter for designated fields → narrow manual fallback. |
| Templates | `template_suffix` | theme/layout signals | Feeds css_template variants + builder detection. |
| Media | media API, position semantics | image API | Additive-only enforced by pdpd regardless of platform semantics; primary slot never written. |
| Reports/KPIs | rich (90-day revenue proof) | thinner → F2 fallback ladder | metrics_observation records the source; fidelity beats completeness. |
| Round-trip fidelity | admin editor may strip elements the API accepts | verify at build | Read-back manifest check after every write is the universal answer. |

**Deletion/retention:** on store disconnect or account deletion, all store-scoped rows and
blobs enter a **6-month retention hold, then purge**; purge-on-request honored (not
offered). Mechanics in [spec 08 §5](08-security-and-compliance.md).

## Open questions

- [x] ~~Stripe object topology (customer per account, subscription per store)~~ — **default
  accepted by Ry 2026-07-17**; verify against Stripe's model at build.
- [x] ~~Blob-vs-inline threshold (ADR 0002 calls it "a Tuesday")~~ — **accepted 2026-07-17**; default ~256 KB, tune at
  build.
