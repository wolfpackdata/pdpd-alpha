"""Component: the M0 migration applies cleanly on a fresh per-instance cluster.

Brings up a real instance on a throwaway data directory (the launcher's own sequence),
runs ``alembic upgrade head``, and asserts the schema landed: the ORM metadata matches the
tables in the database, no M1+ table leaked in, and the append-only triggers are installed.
"""

from __future__ import annotations

import pytest
from sqlalchemy import inspect, text

import pdpd.db.models  # noqa: F401 — registers every model on Base.metadata
from pdpd.db.base import Base

pytestmark = pytest.mark.component

# The full schema at migration head — the M0 core plus each landed M1/M2 table (spec 03).
EXPECTED_TABLES = {
    "account",
    "user",
    "store",
    "store_user",
    "store_connection",
    "pdp",
    "field_mapping",
    "pdp_version",
    "job",
    "audit_log",
    "session",
    "connect_session",
    # M1 unit 3 (ingest): the inbound-webhook idempotency/replay anchor (spec 06 §4).
    "webhook_receipt",
    # M1 unit 4 (style + dimensions): the editor's CSS and the catalog-dimensions store map.
    "css_template",
    "catalog_dimensions",
    # M2 unit 1 (context memory): the two context-memory layers (spec 03 §8).
    "store_context",
    "store_user_context",
    # M2 unit 2 (editor session): the ephemeral WIP PDP (spec 03 §3).
    "wip_state",
    # M2 unit 3 (draft lifecycle + media): pdpd-added media (spec 03 §3).
    "media_item",
    # M3 unit 1 (preservation judge): the persisted Preservation Report (spec 03 §3).
    "judge_report",
    # M3 unit 3 (judge tier 2): the metering stream + the unknown-entity triage cache
    # (spec 03 §5, spec 05 §6).
    "usage_event",
    "entity_triage",
    # M4 unit 2 (version store queries): tag semantics as a pointer table, because a version row
    # is immutable and a tag is not (spec 01 §10).
    "version_tag",
    # M5 unit 1 (report ingestion): the append-only mirror of the platform's own reports
    # (spec 03 §6).
    "metrics_observation",
    # M5 unit 2 (tracked-SKU population + baseline): the R8 membership intervals and the pre-edit
    # KPI t₀ snapshot (spec 03 §6).
    "tracked_sku",
    "metrics_baseline",
    # M5 unit 3 (trailing windows + Δ% vs baseline): the precomputed ROI cache (spec 03 §6, FR-7).
    "metrics_rollup",
    # M6 unit 1 (bulk setup + evidence gate + buckets): the saved setup, the run, its buckets and
    # their membership, and the per-page outcome anchor (spec 03 §4).
    "saved_bulk_action",
    "bulk_run",
    "bulk_bucket",
    "bulk_bucket_member",
    "bulk_page_outcome",
    # M6 unit 3 (meter, caps, credits): the append-only credit ledger, the store's brake, and
    # the credit pre-buy (spec 03 §5).
    "credit_ledger",
    "spend_cap",
    "credit_purchase",
    # M8 unit 1 (external-source ingest): the content-addressed, attested source record
    # (spec 01 §16, ADR 0004).
    "external_source",
    # M8 unit 2 (field binding): the confirmed source-fact → writable-PDP-field bindings, and the
    # binding "ask" cache — one model call per unseen question (spec 01 §16.3, ADR 0003 decision 2).
    "source_field_binding",
    "binding_ask_cache",
    # M8 unit 3 (flesh-out, watch, supersession, digest): which PDPs a source speaks for, the
    # fixed-preset watches, their runs, and the one-per-run digest (spec 01 §16.5, spec 03 §7/§9).
    "source_pdp_link",
    "source_watch",
    "watch_run",
    "notification",
    # M8 unit 4 (group rules, relevance cascade, add-on billing): the platform-neutral group
    # predicate, the cached relevance verdicts, the needs-review queue, and the per-store add-on
    # subscription (spec 01 §16.6, ADR 0003).
    "source_group_rule",
    "relevance_verdict",
    "relevance_review",
    "store_addon_subscription",
}

# Later-milestone tables that later migrations own — none may appear yet. Empty at the current
# head: every table the spec has reached is in EXPECTED_TABLES above.
FORBIDDEN_TABLES: set[str] = set()


def test_migration_applies_and_schema_matches_metadata(migrated_instance):
    inspector = inspect(migrated_instance.engine)
    tables = set(inspector.get_table_names())

    # alembic bookkeeping is expected; everything else must be exactly the M0 core.
    user_tables = tables - {"alembic_version"}
    assert user_tables == EXPECTED_TABLES
    assert not (tables & FORBIDDEN_TABLES), "an M1+ table leaked into the M0 migration"

    # The migration and the ORM metadata agree on the table set — the drift guard.
    assert set(Base.metadata.tables.keys()) == EXPECTED_TABLES

    # The version is stamped at head.
    with migrated_instance.engine.connect() as conn:
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    assert version == "0025_group_rules_relevance_addon"


def test_append_only_triggers_installed(migrated_instance):
    with migrated_instance.engine.connect() as conn:
        triggers = set(
            conn.execute(
                text(
                    "SELECT tgname FROM pg_trigger "
                    "WHERE NOT tgisinternal AND tgrelid IN ("
                    "  'pdp_version'::regclass, 'audit_log'::regclass)"
                )
            ).scalars()
        )
    assert {
        "trg_pdp_version_no_mutate",
        "trg_pdp_version_no_delete",
        "trg_audit_log_no_update",
        "trg_audit_log_no_delete",
    } <= triggers
