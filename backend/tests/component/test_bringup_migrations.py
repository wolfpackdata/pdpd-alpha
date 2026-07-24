"""Component: bring-up migrates a factory-fresh instance — the launcher path (issue #20).

The regression this guards: ``bin/pdpd`` / ``bin/pdpd-test`` boot a factory-fresh instance
through :func:`pdpd.runtime.bring_up`, which must apply ``alembic upgrade head`` before the
app serves. These tests call ``bring_up`` **directly** on a throwaway data dir — deliberately
*not* the ``migrated_instance`` fixture — so the assertion is that bring-up itself migrates,
not the test harness. A schema-backed signup then round-trips end to end.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from conftest import bring_up_free_ports
from pdpd.app.factory import create_app
from pdpd.auth.dependencies import SESSION_COOKIE
from pdpd.runtime import tear_down

pytestmark = pytest.mark.component

# These call bring-up directly (not the ``migrated_instance`` fixture) to assert bring-up *itself*
# migrates. ``bring_up_free_ports`` is still bring-up — it wraps it with the issue-#108 port-retry
# so a concurrent pytest instance can't flake this on a taken port — so the assertion is unchanged.


def test_bringup_applies_migrations_and_schema_is_usable(temp_config):
    # Factory-fresh: nothing exists under the data dir yet — bring-up must build it all.
    assert not temp_config.pgdata.exists()

    runtime = bring_up_free_ports(temp_config)
    try:
        inspector = inspect(runtime.engine)
        tables = set(inspector.get_table_names())

        # Alembic bookkeeping landed and is stamped at head — the cluster is migrated.
        assert "alembic_version" in tables
        with runtime.engine.connect() as conn:
            version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert version == "0025_group_rules_relevance_addon"

        # Core tables exist (they would be absent on the unmigrated cluster of the bug).
        assert {"account", "user", "session"} <= tables

        # A schema-backed operation round-trips: signup writes account+user+session rows.
        app = create_app(temp_config, engine=runtime.engine, seams=runtime.seams)
        with TestClient(app) as client:
            resp = client.post(
                "/auth/signup",
                json={"email": "bringup@example.com", "password": "hunter2pw"},
            )
            assert resp.status_code == 201, resp.text
            assert resp.json()["email"] == "bringup@example.com"
            assert SESSION_COOKIE in client.cookies
    finally:
        tear_down(runtime)


def test_bringup_migration_is_idempotent_across_reboots(temp_config):
    # First boot migrates from scratch.
    runtime = bring_up_free_ports(temp_config)
    tear_down(runtime)

    # Second boot against the same data dir re-runs ``upgrade head`` as a no-op and still serves.
    runtime = bring_up_free_ports(temp_config)
    try:
        with runtime.engine.connect() as conn:
            version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert version == "0025_group_rules_relevance_addon"

        app = create_app(temp_config, engine=runtime.engine, seams=runtime.seams)
        with TestClient(app) as client:
            resp = client.post(
                "/auth/signup",
                json={"email": "reboot@example.com", "password": "hunter2pw"},
            )
            assert resp.status_code == 201, resp.text
    finally:
        tear_down(runtime)
