"""Bring an instance up and tear it down — the sequence both the CLI and the tests use.

There is no special "test mode": automated tests bring an instance up exactly the way the
launcher does (spec 07 §6). This module *is* that shared sequence.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import Engine, create_engine

from pdpd.config import InstanceConfig
from pdpd.db.cluster import PgCluster
from pdpd.db.migrate import upgrade_to_head
from pdpd.db.roles import APP_ROLE, app_role_password, provision_app_role
from pdpd.layout import first_init
from pdpd.lockfile import InstanceLock
from pdpd.seams import Seams, build_seams


def make_engine(config: InstanceConfig, seams: Seams) -> Engine:
    """Build a SQLAlchemy engine that serves requests as the **least-privilege runtime role**.

    Request-serving connects as :data:`pdpd.db.roles.APP_ROLE` (``NOSUPERUSER``), never the
    bootstrap superuser, so the application cannot ``TRUNCATE`` the append-only version tables (the
    D-008 mitigation). The role is provisioned in :func:`bring_up` right after migrations; its
    password lives in the same keyring as the superuser's.
    """
    password = app_role_password(seams.secrets)
    return create_engine(config.database_url(password, user=APP_ROLE), pool_pre_ping=True)


@dataclass
class Runtime:
    """A brought-up instance: its config, seams, cluster, lock, and DB engine."""

    config: InstanceConfig
    seams: Seams
    cluster: PgCluster
    lock: InstanceLock
    engine: Engine


def bring_up(config: InstanceConfig) -> Runtime:
    """Acquire the lock, init the data dir, start the cluster, migrate, and open an engine.

    Migrations are applied through :func:`pdpd.db.migrate.upgrade_to_head` *after* the
    cluster starts and *before* the engine (and any app) serves, so an instance is never
    exposed against a half-migrated cluster (issue #20). ``upgrade head`` is idempotent, so
    this is a no-op on every boot after the first.

    Raises :class:`pdpd.lockfile.InstanceAlreadyRunning` if another live process already
    owns this data directory, or :class:`pdpd.db.migrate.MigrationError` if migrations fail
    (boot is aborted and the cluster stopped in that case).
    """
    lock = InstanceLock(config.lock_path)
    # ensure the dir exists so the lockfile has a home, then guard, then finish init.
    config.data_dir.mkdir(parents=True, exist_ok=True)
    lock.acquire()
    cluster: PgCluster | None = None
    engine: Engine | None = None
    try:
        first_init(config)
        seams = build_seams(config)
        cluster = PgCluster(config, seams.secrets)
        cluster.start()
        password = seams.secrets.get_or_create("pg_superuser_password")
        # Bring the schema to head before anything reads or writes it — never serve unmigrated.
        upgrade_to_head(config, password)
        # Provision the least-privilege runtime role *after* migrations, so it can be granted DML
        # over the full schema (D-008). The app engine below connects as that role, not the
        # superuser, so request-serving cannot TRUNCATE the append-only version tables.
        provision_app_role(config, password, seams.secrets)
        engine = make_engine(config, seams)
        return Runtime(config=config, seams=seams, cluster=cluster, lock=lock, engine=engine)
    except Exception:
        # Unwind anything already started so a failed boot leaves no running cluster behind.
        if engine is not None:
            engine.dispose()
        if cluster is not None:
            try:
                cluster.stop()
            except Exception:  # noqa: BLE001 — best-effort cleanup; surface the original error
                pass
        lock.release()
        raise


def tear_down(runtime: Runtime) -> None:
    """Dispose the engine, stop the cluster, and release the lock. Best-effort, ordered."""
    try:
        runtime.engine.dispose()
    finally:
        try:
            runtime.cluster.stop()
        finally:
            runtime.lock.release()
