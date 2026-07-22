"""Shared fixtures.

The product's own isolation seam *is* the test fixture (spec 07 §6): every test that needs
a live instance brings one up on a throwaway data directory with free ports — exactly what
the launcher does. No test ever touches the real platform-default directory.
"""

from __future__ import annotations

import shutil
import socket
from collections.abc import Iterator
from pathlib import Path

import pytest

from pdpd.config import InstanceConfig, resolve_config


@pytest.fixture(autouse=True)
def _reclaim_tmp_path(tmp_path: Path) -> Iterator[None]:
    """Delete each test's throwaway directory the instant the test finishes.

    Every live instance roots its Postgres cluster's data directory under the test's own
    ``tmp_path`` (spec 07 §6). pytest, however, keeps each session's ``tmp_path`` trees on
    disk until *subsequent* sessions prune them — so across a full suite of hundreds of
    tests the per-test clusters (~40 MB each after ``initdb``) accumulate and exhaust a CI
    runner's disk mid-run. Reclaiming here caps peak usage at the one or two clusters live
    at once instead of letting them pile up for the whole session.

    As an autouse fixture this is set up *first* and therefore finalized *last* — after every
    instance fixture (and every direct ``bring_up``/``tear_down``) has already stopped its
    cluster — so the removal only ever touches stopped clusters. Best-effort: a lingering
    file handle must never turn a passing test red.
    """
    yield
    shutil.rmtree(tmp_path, ignore_errors=True)


def apply_migrations(config: InstanceConfig, password: str) -> None:
    """Run ``alembic upgrade head`` against ``config``'s running cluster.

    Delegates to the product's own single upgrade path (:func:`pdpd.db.migrate.upgrade_to_head`)
    — the very code the launcher runs on bring-up (issue #20) — so a fresh per-instance
    cluster (the spec 07 seam) is proven against exactly the migration path production uses.
    """
    from pdpd.db.migrate import upgrade_to_head

    upgrade_to_head(config, password)


def set_store_tier(engine, store_id, tier: str) -> None:
    """Put a store on ``tier`` directly (M7 unit 1, issue #87).

    Every store is born on **free** (:func:`pdpd.stores.connect.complete_read_connection`), and free
    does not entitle the platform-publish, bulk or credit-pre-buy surfaces. A test that exercises
    one of those is testing a *paid* store, so it says so — here, in one line, rather than by
    accident. Tests use the ORM rather than the tier endpoint on purpose: the endpoint has its own
    dedicated coverage, and a test of publishing should not fail because tier-setting broke.
    """
    import uuid as _uuid

    from pdpd.db.models.identity import Store
    from pdpd.db.session import build_sessionmaker

    sid = store_id if isinstance(store_id, _uuid.UUID) else _uuid.UUID(str(store_id))
    with build_sessionmaker(engine)() as db:
        db.get(Store, sid).tier = tier
        db.commit()


def free_port() -> int:
    """Grab a currently-free localhost TCP port (races are vanishingly unlikely in tests)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_config(data_dir: Path) -> InstanceConfig:
    """Resolve a config pinned to ``data_dir`` with fresh free ports (flag layer only)."""
    app_port = free_port()
    db_port = free_port()
    return resolve_config(data_dir=data_dir, port=app_port, db_port=db_port)


@pytest.fixture
def config_factory():
    """Return the :func:`make_config` helper for tests that need several configs."""
    return make_config


@pytest.fixture
def temp_config(tmp_path: Path) -> InstanceConfig:
    """A config on a throwaway data directory — never the real default."""
    return make_config(tmp_path / "instance")


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Strip any ``PDPD_*`` vars so resolution tests see a known environment."""
    for var in ("PDPD_DATA_DIR", "PDPD_PORT", "PDPD_DB_PORT", "PDPD_HOST", "PDPD_PG_BIN"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def live_instance(temp_config: InstanceConfig) -> Iterator:
    """Bring up a real instance (cluster + engine) and tear it down after the test."""
    from pdpd.runtime import bring_up, tear_down

    runtime = bring_up(temp_config)
    try:
        yield runtime
    finally:
        tear_down(runtime)


@pytest.fixture
def migrated_instance(temp_config: InstanceConfig) -> Iterator:
    """A live instance with ``alembic upgrade head`` already applied to its fresh cluster."""
    from pdpd.runtime import bring_up, tear_down

    runtime = bring_up(temp_config)
    try:
        password = runtime.seams.secrets.get_or_create("pg_superuser_password")
        apply_migrations(temp_config, password)
        yield runtime
    finally:
        tear_down(runtime)


@pytest.fixture
def wired_app(migrated_instance):
    """The full FastAPI app wired to a migrated instance (engine + seams + auth)."""
    from pdpd.app.factory import create_app

    return create_app(
        migrated_instance.config,
        engine=migrated_instance.engine,
        seams=migrated_instance.seams,
    )


@pytest.fixture
def app_client(wired_app) -> Iterator:
    """A ``TestClient`` over the wired app — cookies persist across calls like a browser."""
    from fastapi.testclient import TestClient

    with TestClient(wired_app) as client:
        yield client


@pytest.fixture
def db_session(migrated_instance) -> Iterator:
    """A short-lived ORM session against the migrated instance, for seeding test data."""
    from pdpd.db.session import build_sessionmaker

    maker = build_sessionmaker(migrated_instance.engine)
    session = maker()
    try:
        yield session
    finally:
        session.close()
