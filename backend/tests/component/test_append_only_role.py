"""Least privilege over the append-only version store, proven at the database (D-008).

``pdp_version`` and ``audit_log`` are append-only, enforced by ``BEFORE UPDATE``/``BEFORE DELETE``
row triggers. ``TRUNCATE`` fires no row trigger, so a role that could truncate them would erase the
history the triggers exist to protect. The mitigation is least privilege: request-serving connects
as a ``NOSUPERUSER`` runtime role (:data:`pdpd.db.roles.APP_ROLE`) that owns nothing and was never
granted ``TRUNCATE`` — so Postgres refuses the truncate *by privilege*, live.

Two facts, each pinned so a mutation goes red (D-025):

* The app engine really serves as the runtime role, not the superuser. Counterfactual: point
  ``make_engine`` back at the superuser and ``current_user`` is no longer ``pdpd_app`` (and it is a
  superuser) — the first test fails.
* That role's ``TRUNCATE`` on each version table is refused. Counterfactual: make the role a
  superuser, or ``GRANT TRUNCATE`` in ``provision_app_role``, and the truncate succeeds — the
  ``raises`` fails.
"""

from __future__ import annotations

import psycopg
import pytest
from sqlalchemy import text

from pdpd.db.roles import APP_ROLE, app_role_password

pytestmark = pytest.mark.component


def _app_connection(migrated_instance):
    """A raw connection opened *as the runtime role*, so the refusal is proven by name."""
    config = migrated_instance.config
    return psycopg.connect(
        host=config.host,
        port=config.db_port,
        user=APP_ROLE,
        password=app_role_password(migrated_instance.seams.secrets),
        dbname=config.db_name,
        autocommit=True,
        connect_timeout=5,
    )


def test_app_engine_serves_as_the_least_privilege_role(migrated_instance):
    """The engine the app serves requests on is the non-superuser runtime role."""
    with migrated_instance.engine.connect() as conn:
        who = conn.execute(text("SELECT current_user")).scalar_one()
        is_super = conn.execute(
            text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
        ).scalar_one()
    assert who == APP_ROLE
    assert is_super is False


@pytest.mark.parametrize("table", ["pdp_version", "audit_log"])
def test_app_role_cannot_truncate_the_append_only_tables(migrated_instance, table):
    """As ``pdpd_app``, ``TRUNCATE`` on a version table is refused for lack of privilege."""
    with _app_connection(migrated_instance) as conn:
        assert conn.execute("SELECT current_user").fetchone()[0] == APP_ROLE
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(f"TRUNCATE {table}")


def test_app_role_can_still_read_the_version_table(migrated_instance):
    """Least privilege is *scoped*: the role still holds the DML it needs (a plain SELECT works)."""
    with _app_connection(migrated_instance) as conn:
        # No exception — the role is restricted from TRUNCATE, not locked out of the table.
        conn.execute("SELECT count(*) FROM pdp_version").fetchone()
