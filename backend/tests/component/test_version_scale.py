"""Component: the scale guard — the interactive version queries are index-shaped (issue #55).

ADR 0002's riskiest assumption is that GitHub-like semantics on Postgres serve pdpd's questions at
catalog scale. This module is where that assumption is *checked* rather than asserted: it seeds a
corpus of thousands of versions across thousands of PDPs, runs ``ANALYZE`` so the planner is
working from real statistics, and then reads the actual query plans.

The bar (spec 02 §4): **nothing O(catalog) or O(all-versions-in-store) on an interactive path.**
Concretely, no plan for history, "what was live at T", or bulk-run grouping may contain a
sequential scan of ``pdp_version``.

The planner is left entirely alone — no ``enable_seqscan = off``, no hints. A plan that only looks
good because the test disabled the alternative would prove nothing.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid

import pytest
from seed import seed_connected_store
from sqlalchemy import text

pytestmark = pytest.mark.component

# Enough rows that a sequential scan is genuinely the wrong plan, and small enough to seed in
# seconds via a set-returning insert rather than thousands of round trips.
PDP_COUNT = 2_000
VERSIONS_PER_PDP = 4  # one baseline + three published → 8,000 versions in one store
BULK_RUN_ID = uuid.UUID("11111111-2222-3333-4444-555555555555")
T0 = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)


@pytest.fixture
def seeded_corpus(migrated_instance):
    """Seed thousands of PDPs each with a full version chain, then ANALYZE.

    The chain per PDP is a realistic one: a baseline closed by the first publish, two closed
    published versions, and one still-live version with an open ``live_until``. Every third page
    is part of one bulk run, so the grouping query has a real needle-in-haystack to find.
    """
    store = seed_connected_store(migrated_instance.engine, email="scale@seed.example")

    with migrated_instance.engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO pdp (store_id, platform_product_id, url)
                SELECT :store_id, 'prod-' || g, 'https://scale.example/p/' || g
                FROM generate_series(1, :n) AS g
                """
            ),
            {"store_id": str(store.store_id), "n": PDP_COUNT},
        )
        # One version per (pdp, step). Step 0 is the baseline; the last step stays live.
        conn.execute(
            text(
                """
                INSERT INTO pdp_version (
                    store_id, pdp_id, content_hash, fields, kind, provenance,
                    live_from, live_until, bulk_run_id
                )
                SELECT
                    p.store_id,
                    p.id,
                    md5(p.id::text || step::text),
                    jsonb_build_object('description', 'body ' || step),
                    CASE WHEN step = 0 THEN 'baseline' ELSE 'published' END::pdp_version_kind,
                    'pdpd_push'::pdp_version_provenance,
                    CAST(:t0 AS timestamptz) + (step * interval '1 day'),
                    CASE WHEN step = :last THEN NULL
                         ELSE CAST(:t0 AS timestamptz) + ((step + 1) * interval '1 day') END,
                    CASE WHEN step = :last
                              AND right(p.platform_product_id, 1) IN ('0','3','6','9')
                         THEN CAST(:bulk_run_id AS uuid) ELSE NULL END
                FROM pdp p
                CROSS JOIN generate_series(0, :last) AS step
                WHERE p.store_id = :store_id
                """
            ),
            {
                "store_id": str(store.store_id),
                "t0": T0.isoformat(),
                "last": VERSIONS_PER_PDP - 1,
                "bulk_run_id": str(BULK_RUN_ID),
            },
        )
        conn.execute(text("ANALYZE pdp_version"))
        conn.execute(text("ANALYZE pdp"))

        total = conn.execute(
            text("SELECT count(*) FROM pdp_version WHERE store_id = :s"),
            {"s": str(store.store_id)},
        ).scalar_one()
        sample_pdp = conn.execute(
            text("SELECT id FROM pdp WHERE store_id = :s ORDER BY platform_product_id LIMIT 1"),
            {"s": str(store.store_id)},
        ).scalar_one()

    assert total == PDP_COUNT * VERSIONS_PER_PDP, "the corpus must actually be thousands of rows"
    return {"store_id": str(store.store_id), "pdp_id": str(sample_pdp), "total": total}


def _plan(engine, sql: str, params: dict) -> dict:
    """The planner's chosen plan for ``sql``, as JSON. No ANALYZE — we judge shape, not timing."""
    with engine.begin() as conn:
        raw = conn.execute(text(f"EXPLAIN (FORMAT JSON) {sql}"), params).scalar_one()
    plan = json.loads(raw) if isinstance(raw, str) else raw
    return plan[0]["Plan"]


def _node_types(node: dict) -> list[str]:
    types = [node.get("Node Type", "")]
    for child in node.get("Plans", []) or []:
        types.extend(_node_types(child))
    return types


def _relations_seq_scanned(node: dict) -> list[str]:
    """Every relation the plan reads with a sequential scan (the thing we forbid)."""
    hits = []
    if node.get("Node Type") == "Seq Scan":
        hits.append(node.get("Relation Name", "?"))
    for child in node.get("Plans", []) or []:
        hits.extend(_relations_seq_scanned(child))
    return hits


def _assert_index_shaped(plan: dict, label: str) -> None:
    seq = _relations_seq_scanned(plan)
    assert "pdp_version" not in seq, (
        f"{label} sequentially scans pdp_version — that is O(all-versions-in-store) "
        f"on an interactive path (plan nodes: {_node_types(plan)})"
    )
    assert any("Index" in t for t in _node_types(plan)), (
        f"{label} uses no index at all (plan nodes: {_node_types(plan)})"
    )


# --- the three interactive paths ---------------------------------------------------------------
def test_per_pdp_history_is_index_shaped(migrated_instance, seeded_corpus):
    """The Version Manager's dropdown: one page's versions out of thousands."""
    plan = _plan(
        migrated_instance.engine,
        """
        SELECT * FROM pdp_version
        WHERE store_id = :store_id AND pdp_id = :pdp_id
        ORDER BY live_from DESC, created_at DESC, id DESC
        LIMIT 100
        """,
        {"store_id": seeded_corpus["store_id"], "pdp_id": seeded_corpus["pdp_id"]},
    )

    _assert_index_shaped(plan, "per-PDP history")


def test_what_was_live_at_t_is_index_shaped(migrated_instance, seeded_corpus):
    """The temporal probe — the query metrics and (later) A/B lean on hardest."""
    plan = _plan(
        migrated_instance.engine,
        """
        SELECT * FROM pdp_version
        WHERE store_id = :store_id AND pdp_id = :pdp_id
          AND kind IN ('baseline', 'published')
          AND live_from <= :at
          AND (live_until IS NULL OR live_until > :at)
        ORDER BY live_from DESC, created_at DESC
        LIMIT 1
        """,
        {
            "store_id": seeded_corpus["store_id"],
            "pdp_id": seeded_corpus["pdp_id"],
            "at": (T0 + dt.timedelta(days=2, hours=3)).isoformat(),
        },
    )

    _assert_index_shaped(plan, "what-was-live-at-T")


def test_bulk_run_grouping_is_index_shaped(migrated_instance, seeded_corpus):
    """One run's versions out of the whole store — the query a full-run revert enumerates."""
    plan = _plan(
        migrated_instance.engine,
        """
        SELECT * FROM pdp_version
        WHERE store_id = :store_id AND bulk_run_id = :bulk_run_id
        ORDER BY pdp_id, live_from DESC
        """,
        {"store_id": seeded_corpus["store_id"], "bulk_run_id": str(BULK_RUN_ID)},
    )

    _assert_index_shaped(plan, "bulk-run grouping")


def test_the_baseline_lookup_is_index_shaped(migrated_instance, seeded_corpus):
    """Capture runs in front of every edit and publish path, so its fast path must be free."""
    plan = _plan(
        migrated_instance.engine,
        """
        SELECT * FROM pdp_version
        WHERE store_id = :store_id AND pdp_id = :pdp_id AND kind = 'baseline'
        """,
        {"store_id": seeded_corpus["store_id"], "pdp_id": seeded_corpus["pdp_id"]},
    )

    _assert_index_shaped(plan, "baseline lookup")


# --- the shapes actually return the right answers at scale --------------------------------------
def test_the_service_returns_correct_answers_over_the_seeded_corpus(
    migrated_instance, seeded_corpus
):
    """A fast plan that returns the wrong rows is worse than a slow one — check both together."""
    from pdpd.db.session import build_sessionmaker
    from pdpd.stores import versions as version_service

    store_id = uuid.UUID(seeded_corpus["store_id"])
    pdp_id = uuid.UUID(seeded_corpus["pdp_id"])
    db = build_sessionmaker(migrated_instance.engine)()
    try:
        history = version_service.pdp_history(db, store_id=store_id, pdp_id=pdp_id)
        assert len(history) == VERSIONS_PER_PDP
        assert history[0].is_live, "the newest version is the live one"
        assert history[-1].kind == "baseline", "history bottoms out at the pristine original"

        # Day 2 + 3h falls inside the third link of the chain (live_from day 2, until day 3).
        at = T0 + dt.timedelta(days=2, hours=3)
        live = version_service.version_live_at(db, store_id=store_id, pdp_id=pdp_id, at=at)
        assert live is not None
        assert live.live_from <= at and (live.live_until is None or live.live_until > at)

        run = version_service.bulk_run_summary(db, store_id=store_id, bulk_run_id=BULK_RUN_ID)
        assert 0 < run.version_count < seeded_corpus["total"], "a real subset, not everything"
        assert run.pdp_count == run.version_count, "one version per page in this run"
    finally:
        db.close()


# --- the guard is not vacuous --------------------------------------------------------------------
def test_the_guard_actually_catches_a_scan(migrated_instance, seeded_corpus):
    """A negative control: on this same corpus, an unindexed predicate DOES seq-scan.

    Without this, every assertion above could be passing because the corpus is too small for the
    planner to care, or because ``_assert_index_shaped`` is incapable of failing. ``provenance``
    is deliberately unindexed and low-cardinality, so filtering on it alone must read the table.
    """
    plan = _plan(
        migrated_instance.engine,
        "SELECT count(*) FROM pdp_version WHERE provenance = 'pdpd_push'",
        {},
    )

    assert "pdp_version" in _relations_seq_scanned(plan), (
        "the corpus is too small (or the plan reader is broken) for the scale guard to mean "
        f"anything — nodes: {_node_types(plan)}"
    )
    with pytest.raises(AssertionError):
        _assert_index_shaped(plan, "negative control")
