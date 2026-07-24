"""The least-privilege runtime database role (D-008).

The append-only guarantee on ``pdp_version`` and ``audit_log`` is enforced by ``BEFORE UPDATE`` /
``BEFORE DELETE`` row triggers (ADR 0002, migration 0001). **TRUNCATE fires no row trigger**, so a
role that can ``TRUNCATE`` those tables can erase version history the triggers are meant to make
un-erasable — bypassing the whole guarantee. A superuser (which is what ``initdb`` makes the
bootstrap ``pdpd`` role) can always ``TRUNCATE``, and ``REVOKE`` is powerless against a superuser.

The mitigation is least privilege: the application does not *serve requests* as the superuser. This
module provisions a separate **runtime role** (``pdpd_app``) that is ``NOSUPERUSER`` and owns
nothing, then grants it exactly the DML it needs — ``SELECT``/``INSERT``/``UPDATE``/``DELETE`` on
the schema's tables (append-only ``UPDATE``/``DELETE`` still bounce off the triggers) and sequence
usage. It is **never** granted ``TRUNCATE`` on anything, and because it is not the owner of any
table it cannot ``TRUNCATE`` them regardless — Postgres allows ``TRUNCATE`` only to the owner, a
superuser, or a role explicitly granted it. The superuser role stays for cluster bootstrap,
migrations (DDL), and administration; only request-serving drops to the runtime role.

The seam is unchanged: this is a Postgres-role decision inside one instance's own cluster, invisible
above :func:`pdpd.runtime.make_engine`.
"""

from __future__ import annotations

import psycopg
from psycopg import sql

from pdpd.config import InstanceConfig
from pdpd.seams.secrets import SecretStore

#: The non-superuser role the application uses to serve requests (D-008).
APP_ROLE = "pdpd_app"
#: The keyring slot holding ``pdpd_app``'s generated password (Key Vault in the cloud).
PG_APP_PASSWORD_KEY = "pg_app_password"


def app_role_password(secrets: SecretStore) -> str:
    """The runtime role's password, generated once and stored in the keyring."""
    return secrets.get_or_create(PG_APP_PASSWORD_KEY)


def provision_app_role(
    config: InstanceConfig, superuser_password: str, secrets: SecretStore
) -> str:
    """Create/refresh the least-privilege runtime role and grant it DML only. Returns its password.

    Idempotent, and run on every bring-up *after* migrations: it (re)creates the ``NOSUPERUSER``
    role, then re-grants DML over every current table and sequence, so tables added by a later
    migration are covered on the next boot. ``TRUNCATE`` and DDL on the version tables are never
    granted — the whole point (D-008). Connects as the bootstrap superuser to do so.
    """
    password = app_role_password(secrets)
    role = sql.Identifier(APP_ROLE)
    db_ident = sql.Identifier(config.db_name)
    pw = sql.Literal(password)

    with psycopg.connect(
        host=config.host,
        port=config.db_port,
        user=config.db_user,
        password=superuser_password,
        dbname=config.db_name,
        autocommit=True,
        connect_timeout=5,
    ) as conn:
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (APP_ROLE,)).fetchone()
        if exists is None:
            conn.execute(
                sql.SQL(
                    "CREATE ROLE {role} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {pw}"
                ).format(role=role, pw=pw)
            )
        else:
            conn.execute(
                sql.SQL(
                    "ALTER ROLE {role} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {pw}"
                ).format(role=role, pw=pw)
            )

        # Connect + schema access. CREATE on the schema is granted so incidental table creation
        # (e.g. the isolation-probe acceptance test) still works — it does NOT confer TRUNCATE on
        # tables the role does not own, which is the guarantee that matters here.
        for stmt in (
            sql.SQL("GRANT CONNECT ON DATABASE {db} TO {role}").format(db=db_ident, role=role),
            sql.SQL("GRANT USAGE, CREATE ON SCHEMA public TO {role}").format(role=role),
            # DML on every existing table — but NOT TRUNCATE (append-only history stays safe).
            sql.SQL(
                "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}"
            ).format(role=role),
            sql.SQL(
                "GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO {role}"
            ).format(role=role),
            # Future tables/sequences the superuser creates (later migrations) inherit the same DML,
            # again without TRUNCATE.
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
                "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {role}"
            ).format(role=role),
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
                "GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO {role}"
            ).format(role=role),
        ):
            conn.execute(stmt)

    return password
