"""Alembic environment — targets whichever instance the environment selects.

The URL is resolved the same way the app resolves it: from the active instance's config
(data dir + derived DB port) and the keyring superuser password. Set ``PDPD_DB_URL`` to
override entirely (e.g. for offline autogenerate against an ad-hoc database).
"""

from __future__ import annotations

import os

from alembic import context
from sqlalchemy import engine_from_config, pool

# Importing the models package registers every table on Base.metadata — the autogenerate
# target. (Imported for its side effect; the names themselves are not used here.)
import pdpd.db.models  # noqa: E402,F401
from pdpd.config import resolve_config
from pdpd.db.base import Base
from pdpd.seams import build_seams

target_metadata = Base.metadata


def _database_url() -> str:
    override = os.environ.get("PDPD_DB_URL")
    if override:
        return override
    config = resolve_config()
    password = build_seams(config).secrets.get_or_create("pg_superuser_password")
    return config.database_url(password)


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = context.config.get_section(context.config.config_ini_section, {})
    section["sqlalchemy.url"] = _database_url()
    connectable = engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
