"""Shared fixtures.

The product's own isolation seam *is* the test fixture (spec 07 §6): every test that needs
a live instance brings one up on a throwaway data directory with free ports — exactly what
the launcher does. No test ever touches the real platform-default directory.
"""

from __future__ import annotations

import socket
from collections.abc import Iterator
from pathlib import Path

import pytest

from pdpd.config import InstanceConfig, resolve_config

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def apply_migrations(config: InstanceConfig, password: str) -> None:
    """Run ``alembic upgrade head`` against ``config``'s running cluster.

    Migrations are applied exactly the way the launcher will apply them — through
    ``migrations/env.py``, pointed at this instance via the ``PDPD_DB_URL`` override — so a
    fresh per-instance cluster (the spec 07 seam) is what the schema is proven against.
    """
    import os

    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "src" / "pdpd" / "migrations"))
    previous = os.environ.get("PDPD_DB_URL")
    os.environ["PDPD_DB_URL"] = config.database_url(password)
    try:
        command.upgrade(cfg, "head")
    finally:
        if previous is None:
            os.environ.pop("PDPD_DB_URL", None)
        else:
            os.environ["PDPD_DB_URL"] = previous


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
