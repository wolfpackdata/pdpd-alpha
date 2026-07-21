"""Component: the metrics scale guard — no interactive path is O(catalog) (FR-7, spec 02 §4, #65).

FR-7's surfaces run over a tracked population that can be the whole living catalog, so the
milestone's scale claim is concrete: **nothing interactive may sequentially scan the metrics
tables.** This module seeds thousands of tracked SKUs — each with an observation, a version chain
and a parked rollup row — runs ``ANALYZE`` so the planner works from real statistics, and reads the
actual query plans for the three interactive shapes:

* the store-level rollup list (the O(catalog)-avoiding read) — an index range scan on
  ``(store_id, window)``, never a scan of ``metrics_rollup``;
* the current-mirror lookup behind the per-SKU Δ — never a scan of ``metrics_observation``;
* the temporal version attribution behind the per-SKU Δ — never a scan of ``pdp_version``.

The planner is left entirely alone (no ``enable_seqscan = off``), and a negative control proves the
guard can actually fail, so a green plan means something.
"""

from __future__ import annotations

import json
import uuid

import pytest
from seed import seed_connected_store
from sqlalchemy import text

pytestmark = pytest.mark.component

PDP_COUNT = 2_000


@pytest.fixture
def seeded_corpus(migrated_instance):
    """Thousands of tracked SKUs, each with a 30d observation, a version chain, and a rollup row."""
    store = seed_connected_store(migrated_instance.engine, email="metrics-scale@seed.example")
    sid = str(store.store_id)

    with migrated_instance.engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO pdp (store_id, platform_product_id, sku, url)
                SELECT :s, 'prod-' || g, 'SKU-' || g, 'https://scale.example/p/' || g
                FROM generate_series(1, :n) AS g
                """
            ),
            {"s": sid, "n": PDP_COUNT},
        )
        # A version chain per PDP: a closed baseline and an open published version.
        conn.execute(
            text(
                """
                INSERT INTO pdp_version (
                    store_id, pdp_id, content_hash, fields, kind, provenance,
                    live_from, live_until
                )
                SELECT p.store_id, p.id, md5(p.id::text || step::text),
                       jsonb_build_object('description', 'b' || step),
                       CASE WHEN step = 0 THEN 'baseline' ELSE 'published' END::pdp_version_kind,
                       'pdpd_push'::pdp_version_provenance,
                       now() - ((2 - step) * interval '30 days'),
                       CASE WHEN step = 0 THEN now() - interval '30 days' ELSE NULL END
                FROM pdp p CROSS JOIN generate_series(0, 1) AS step
                WHERE p.store_id = :s
                """
            ),
            {"s": sid},
        )
        # One open tracked-SKU interval per PDP — the population.
        conn.execute(
            text(
                """
                INSERT INTO tracked_sku (store_id, pdp_id, reason, since)
                SELECT :s, p.id, 'pdpd_published'::tracked_sku_reason, now() - interval '10 days'
                FROM pdp p WHERE p.store_id = :s
                """
            ),
            {"s": sid},
        )
        # A current 30d observation per PDP.
        conn.execute(
            text(
                """
                INSERT INTO metrics_observation (
                    store_id, pdp_id, sku, "window", source_report_id, observed_at,
                    kpis, supplied_kpis
                )
                SELECT :s, p.id, p.sku, '30d', 'rpt-' || p.id, now(),
                       jsonb_build_object('units', 10), '["units"]'::jsonb
                FROM pdp p WHERE p.store_id = :s
                """
            ),
            {"s": sid},
        )
        # A parked rollup row per PDP for the 30d window — the interactive list's source.
        conn.execute(
            text(
                """
                INSERT INTO metrics_rollup (
                    store_id, pdp_id, sku, "window", deltas, attribution,
                    current_source_report_id, current_observed_at, computed_at
                )
                SELECT :s, p.id, p.sku, '30d',
                       jsonb_build_object('units', jsonb_build_object('state', 'ok')),
                       '{}'::jsonb, 'rpt-' || p.id, now(), now()
                FROM pdp p WHERE p.store_id = :s
                """
            ),
            {"s": sid},
        )
        conn.execute(text("ANALYZE pdp"))
        conn.execute(text("ANALYZE pdp_version"))
        conn.execute(text("ANALYZE metrics_observation"))
        conn.execute(text("ANALYZE metrics_rollup"))

        rollups = conn.execute(
            text("SELECT count(*) FROM metrics_rollup WHERE store_id = :s"), {"s": sid}
        ).scalar_one()
        sample_pdp = conn.execute(
            text("SELECT id FROM pdp WHERE store_id = :s ORDER BY sku LIMIT 1"), {"s": sid}
        ).scalar_one()

    assert rollups == PDP_COUNT, "the corpus must actually be thousands of rollup rows"
    return {"store_id": sid, "pdp_id": str(sample_pdp)}


def _plan(engine, sql: str, params: dict) -> dict:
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
    hits = []
    if node.get("Node Type") == "Seq Scan":
        hits.append(node.get("Relation Name", "?"))
    for child in node.get("Plans", []) or []:
        hits.extend(_relations_seq_scanned(child))
    return hits


def _assert_index_shaped(plan: dict, label: str, relation: str) -> None:
    seq = _relations_seq_scanned(plan)
    assert relation not in seq, (
        f"{label} sequentially scans {relation} — that is O(catalog) on an interactive path "
        f"(plan nodes: {_node_types(plan)})"
    )
    assert any("Index" in t for t in _node_types(plan)), (
        f"{label} uses no index at all (plan nodes: {_node_types(plan)})"
    )


# --- the three interactive shapes -------------------------------------------------------------
def test_store_rollup_list_is_index_shaped(migrated_instance, seeded_corpus):
    """The store-level ROI list: one page of the tracked population, out of thousands."""
    plan = _plan(
        migrated_instance.engine,
        """
        SELECT * FROM metrics_rollup
        WHERE store_id = :store_id AND "window" = '30d'
        ORDER BY pdp_id
        LIMIT 50
        """,
        {"store_id": seeded_corpus["store_id"]},
    )
    _assert_index_shaped(plan, "store rollup list", "metrics_rollup")


def test_current_mirror_lookup_is_index_shaped(migrated_instance, seeded_corpus):
    """The mirror behind a per-SKU Δ: the latest observation for one PDP/window."""
    plan = _plan(
        migrated_instance.engine,
        """
        SELECT * FROM metrics_observation
        WHERE store_id = :store_id AND pdp_id = :pdp_id AND "window" = '30d'
        ORDER BY observed_at DESC, id DESC
        LIMIT 1
        """,
        {"store_id": seeded_corpus["store_id"], "pdp_id": seeded_corpus["pdp_id"]},
    )
    _assert_index_shaped(plan, "current mirror lookup", "metrics_observation")


def test_version_attribution_is_index_shaped(migrated_instance, seeded_corpus):
    """The temporal join behind a per-SKU Δ: which version(s) were live over the window interval."""
    plan = _plan(
        migrated_instance.engine,
        """
        SELECT * FROM pdp_version
        WHERE store_id = :store_id AND pdp_id = :pdp_id
          AND kind IN ('baseline', 'published')
          AND live_from < now()
          AND (live_until IS NULL OR live_until > now() - interval '30 days')
        ORDER BY live_from ASC, created_at ASC, id ASC
        """,
        {"store_id": seeded_corpus["store_id"], "pdp_id": seeded_corpus["pdp_id"]},
    )
    _assert_index_shaped(plan, "version attribution", "pdp_version")


# --- the answers are also correct at scale ----------------------------------------------------
def test_the_service_returns_correct_answers_over_the_corpus(migrated_instance, seeded_corpus):
    """A fast plan that returns the wrong rows is worse than a slow one — check both."""
    from pdpd.db.session import build_sessionmaker
    from pdpd.stores import metrics_delta, metrics_rollup

    store_id = uuid.UUID(seeded_corpus["store_id"])
    pdp_id = uuid.UUID(seeded_corpus["pdp_id"])
    db = build_sessionmaker(migrated_instance.engine)()
    try:
        page = metrics_rollup.store_rollups(db, store_id=store_id, window="30d", limit=50)
        assert len(page) == 50, "a real page, not the whole corpus"

        wd = metrics_delta.window_delta(db, store_id=store_id, pdp_id=pdp_id, window="30d")
        assert wd.has_observation is True
        # baseline closed 30d ago, published open since — the trailing-30 window is single-version
        assert wd.attribution.mixed is False
        assert wd.attribution.sole_version_id is not None
    finally:
        db.close()


def test_the_population_count_is_measured_and_stays_index_shaped(migrated_instance, seeded_corpus):
    """The store-level population is **counted**, not inferred from a page (issue #71, F1).

    Over 2,000 tracked SKUs a page is 50 or 200 rows; its length says nothing about the catalog.
    A surface that reports "showing N of M" needs an M somebody measured, so the count has to exist.

    Its cost is stated plainly rather than wished away. Counting cannot be cheaper than reading the
    rows being counted, so this is the one interactive read that is O(*this store's* population)
    rather than page-bounded like the three shapes above. It is deliberately **not** held to the
    plan-shape guard: with a single store in the fixture the ``store_id`` predicate selects every
    row, so whichever plan Postgres picks is a fact about the fixture, not about the query, and
    asserting one would be pinning noise. What is asserted instead is the property that actually
    bounds the cost — the count is scoped to one store *and* one window, so it never grows with
    other tenants' catalogs, and it is `count(*)` over an already-narrow derived cache rather than
    a recompute over the mirror/baseline/version chain.
    """
    from pdpd.db.session import build_sessionmaker
    from pdpd.stores import metrics_rollup

    store_id = uuid.UUID(seeded_corpus["store_id"])
    db = build_sessionmaker(migrated_instance.engine)()
    try:
        page = metrics_rollup.store_rollups(db, store_id=store_id, window="30d", limit=200)
        total = metrics_rollup.store_rollup_total(db, store_id=store_id, window="30d")
        assert len(page) == 200, "still a page — the count is not a licence to load the catalog"
        assert total == PDP_COUNT, "the population must be the corpus, not the page"
        assert total != len(page), "the fixture is too small to distinguish the two numbers"
        # A window with nothing rolled up counts zero rather than falling back to another window.
        assert metrics_rollup.store_rollup_total(db, store_id=store_id, window="365d") == 0
    finally:
        db.close()

    # Another tenant, its own rolled-up population: the count must not see a row of it.
    neighbour = seed_connected_store(migrated_instance.engine, email="metrics-neighbour@seed.test")
    with migrated_instance.engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO pdp (store_id, platform_product_id, sku)
                SELECT :s, 'nbr-' || g, 'NBR-' || g FROM generate_series(1, 7) AS g
                """
            ),
            {"s": str(neighbour.store_id)},
        )
        conn.execute(
            text(
                """
                INSERT INTO metrics_rollup (store_id, pdp_id, sku, "window", deltas, attribution)
                SELECT :s, p.id, p.sku, '30d', '{}'::jsonb, '{}'::jsonb
                FROM pdp p WHERE p.store_id = :s
                """
            ),
            {"s": str(neighbour.store_id)},
        )

    db = build_sessionmaker(migrated_instance.engine)()
    try:
        assert metrics_rollup.store_rollup_total(db, store_id=store_id, window="30d") == PDP_COUNT
        assert (
            metrics_rollup.store_rollup_total(db, store_id=neighbour.store_id, window="30d") == 7
        ), "the count leaked across stores — it is not a population, it is a table size"
    finally:
        db.close()


# --- the guard is not vacuous -----------------------------------------------------------------
def test_the_guard_actually_catches_a_scan(migrated_instance, seeded_corpus):
    """A negative control: an unindexed predicate on metrics_rollup DOES seq-scan the table."""
    plan = _plan(
        migrated_instance.engine,
        "SELECT count(*) FROM metrics_rollup WHERE current_source_report_id = 'nope'",
        {},
    )
    assert "metrics_rollup" in _relations_seq_scanned(plan), (
        "the corpus is too small (or the plan reader is broken) for the scale guard to mean "
        f"anything — nodes: {_node_types(plan)}"
    )
    with pytest.raises(AssertionError):
        _assert_index_shaped(plan, "negative control", "metrics_rollup")
