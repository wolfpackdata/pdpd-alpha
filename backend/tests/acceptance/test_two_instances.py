"""THE acceptance test for the milestone's riskiest assumption (spec 07 §3, spec 09 §6).

Two instances — two data directories, two port sets — run **simultaneously**; each sees only
its own data; and resetting one provably cannot touch the other. The product's own isolation
seam is the fixture: if the seam breaks, this test is the first thing that notices.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from pdpd.app.factory import create_app
from pdpd.reset import ResetRefused, reset_instance
from pdpd.runtime import tear_down

pytestmark = pytest.mark.acceptance


def _make_probe_table(engine, value: str) -> None:
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE isolation_probe (v text)"))
        conn.execute(text("INSERT INTO isolation_probe VALUES (:v)"), {"v": value})


def _probe_value(engine) -> str:
    with engine.connect() as conn:
        return conn.execute(text("SELECT v FROM isolation_probe")).scalar_one()


def _table_exists(engine) -> bool:
    with engine.connect() as conn:
        return bool(conn.execute(text("SELECT to_regclass('public.isolation_probe')")).scalar())


def test_two_instances_are_isolated_and_reset_is_scoped(tmp_path, config_factory, instance_factory):
    config_a = config_factory(tmp_path / "A")
    config_b = config_factory(tmp_path / "B")
    assert config_a.data_dir != config_b.data_dir
    assert config_a.db_port != config_b.db_port
    assert config_a.app_port != config_b.app_port

    # ``instance_factory`` (bring_up_free_ports) retries on a port collision (issue #108) — the two
    # concurrent clusters this test stands up are exactly the scenario the race showed up under.
    runtime_a = instance_factory(config_a)
    runtime_b = None
    try:
        runtime_b = instance_factory(config_b)

        # --- both instances are up AT THE SAME TIME ---
        assert runtime_a.cluster.is_running()
        assert runtime_b.cluster.is_running()

        # distinct identities reported by each health surface
        with TestClient(create_app(config_a, engine=runtime_a.engine, seams=runtime_a.seams)) as ca:
            id_a = ca.get("/health").json()["instance"]
        with TestClient(create_app(config_b, engine=runtime_b.engine, seams=runtime_b.seams)) as cb:
            id_b = cb.get("/health").json()["instance"]
        assert id_a["data_dir"] != id_b["data_dir"]
        assert id_a["db_port"] != id_b["db_port"]

        # --- each sees ONLY its own data ---
        _make_probe_table(runtime_a.engine, "A-only")
        _make_probe_table(runtime_b.engine, "B-only")
        assert _probe_value(runtime_a.engine) == "A-only"
        assert _probe_value(runtime_b.engine) == "B-only"

        digest_a = runtime_a.seams.blobs.put(b"data-belonging-to-A")
        assert runtime_a.seams.blobs.exists(digest_a)
        assert not runtime_b.seams.blobs.exists(digest_a)  # B cannot see A's blob

        # --- reset refuses while the instance is running (rail 4) ---
        with pytest.raises(ResetRefused, match="running"):
            reset_instance(config_a)

        # --- stop A, then reset A; B stays untouched ---
        tear_down(runtime_a)
        runtime_a_down = True
        reset_instance(config_a)

        # A is factory-fresh
        assert not config_a.marker_path.exists()
        assert not config_a.pgdata.exists()
        assert not config_a.blobs_dir.exists()

        # B is completely unaffected: still running, still holds its own data
        assert runtime_b.cluster.is_running()
        assert _probe_value(runtime_b.engine) == "B-only"
        assert config_b.marker_path.exists()
        assert config_b.pgdata.exists()
        assert _table_exists(runtime_b.engine)
    finally:
        if runtime_b is not None:
            tear_down(runtime_b)
        # A may already be down; tear_down is best-effort/idempotent
        if not locals().get("runtime_a_down"):
            tear_down(runtime_a)
