"""Component: ADR 0002's append-only guarantees are enforced at the DATABASE layer.

Every assertion here drives raw SQL against a real cluster and proves the trigger refuses —
not the ORM, not application code. This is the unit's acceptance: a user (or a bug) issuing
a bare UPDATE/DELETE cannot rewrite or erase the evidence of what pdpd did to a store.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

pytestmark = pytest.mark.component


# --- seeding helpers -------------------------------------------------------------------
def _seed_store_and_pdp(engine: Engine) -> tuple[str, str, str]:
    """Insert the FK prerequisites and return ``(store_id, pdp_id, user_id)``."""
    with engine.begin() as conn:
        account_id = conn.execute(
            text("INSERT INTO account DEFAULT VALUES RETURNING id")
        ).scalar_one()
        user_id = conn.execute(
            text(
                'INSERT INTO "user" (account_id, email, password_hash) '
                "VALUES (:a, :e, 'argon2hash') RETURNING id"
            ),
            {"a": account_id, "e": f"user-{uuid.uuid4()}@example.com"},
        ).scalar_one()
        store_id = conn.execute(
            text(
                "INSERT INTO store (account_id, platform, name) "
                "VALUES (:a, 'shopify', 'Test Store') RETURNING id"
            ),
            {"a": account_id},
        ).scalar_one()
        pdp_id = conn.execute(
            text(
                "INSERT INTO pdp (store_id, platform_product_id) VALUES (:s, 'prod-1') RETURNING id"
            ),
            {"s": store_id},
        ).scalar_one()
    return str(store_id), str(pdp_id), str(user_id)


def _insert_version(
    engine: Engine,
    store_id: str,
    pdp_id: str,
    kind: str,
    *,
    bulk_run_id: str | None = None,
) -> str:
    """Append one committed pdp_version row and return its id."""
    with engine.begin() as conn:
        return str(
            conn.execute(
                text(
                    "INSERT INTO pdp_version "
                    "(store_id, pdp_id, content_hash, kind, provenance, bulk_run_id) "
                    "VALUES (:s, :p, :h, :k, 'pdpd_push', :b) RETURNING id"
                ),
                {
                    "s": store_id,
                    "p": pdp_id,
                    "h": "0" * 64,
                    "k": kind,
                    "b": bulk_run_id,
                },
            ).scalar_one()
        )


# --- invariant 1: append-only (a version row is never mutated) -------------------------
def test_mutating_a_version_field_is_refused_at_db(migrated_instance):
    engine = migrated_instance.engine
    store_id, pdp_id, _ = _seed_store_and_pdp(engine)
    vid = _insert_version(engine, store_id, pdp_id, "published")

    with pytest.raises(DBAPIError) as exc:
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE pdp_version SET content_hash = :h WHERE id = :i"),
                {"h": "f" * 64, "i": vid},
            )
    assert "append-only" in str(exc.value).lower()

    # the row is untouched
    with engine.connect() as conn:
        stored = conn.execute(
            text("SELECT content_hash FROM pdp_version WHERE id = :i"), {"i": vid}
        ).scalar_one()
    assert stored == "0" * 64


# --- invariant 2: live_until closes exactly once ---------------------------------------
def test_live_until_closes_exactly_once(migrated_instance):
    engine = migrated_instance.engine
    store_id, pdp_id, _ = _seed_store_and_pdp(engine)
    vid = _insert_version(engine, store_id, pdp_id, "published")

    # first close: the one permitted mutation
    with engine.begin() as conn:
        conn.execute(text("UPDATE pdp_version SET live_until = now() WHERE id = :i"), {"i": vid})
    with engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT live_until FROM pdp_version WHERE id = :i"), {"i": vid}
            ).scalar_one()
            is not None
        )

    # second close: refused — live_until is already closed
    with pytest.raises(DBAPIError) as exc:
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE pdp_version SET live_until = now() WHERE id = :i"), {"i": vid}
            )
    assert "append-only" in str(exc.value).lower()


def test_update_that_reopens_live_until_is_refused(migrated_instance):
    engine = migrated_instance.engine
    store_id, pdp_id, _ = _seed_store_and_pdp(engine)
    vid = _insert_version(engine, store_id, pdp_id, "published")

    # setting live_until back to NULL is not "closing it once" — refused
    with pytest.raises(DBAPIError):
        with engine.begin() as conn:
            conn.execute(text("UPDATE pdp_version SET live_until = NULL WHERE id = :i"), {"i": vid})


# --- invariant 3: published/baseline permanent, draft deletable ------------------------
@pytest.mark.parametrize("kind", ["published", "baseline"])
def test_deleting_permanent_version_is_refused(migrated_instance, kind):
    engine = migrated_instance.engine
    store_id, pdp_id, _ = _seed_store_and_pdp(engine)
    vid = _insert_version(engine, store_id, pdp_id, kind)

    with pytest.raises(DBAPIError) as exc:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM pdp_version WHERE id = :i"), {"i": vid})
    assert "cannot be deleted" in str(exc.value).lower()

    with engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM pdp_version WHERE id = :i"), {"i": vid}
            ).scalar_one()
            == 1
        )


def test_deleting_a_draft_version_is_allowed(migrated_instance):
    engine = migrated_instance.engine
    store_id, pdp_id, _ = _seed_store_and_pdp(engine)
    vid = _insert_version(engine, store_id, pdp_id, "draft")

    with engine.begin() as conn:
        conn.execute(text("DELETE FROM pdp_version WHERE id = :i"), {"i": vid})

    with engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM pdp_version WHERE id = :i"), {"i": vid}
            ).scalar_one()
            == 0
        )


# --- invariant 4: bulk_run_id is a first-class grouping --------------------------------
def test_bulk_run_id_groups_versions(migrated_instance):
    engine = migrated_instance.engine
    store_id, pdp_id, _ = _seed_store_and_pdp(engine)
    run_id = str(uuid.uuid4())

    for _ in range(3):
        _insert_version(engine, store_id, pdp_id, "published", bulk_run_id=run_id)
    # a version outside the run must not be counted
    _insert_version(engine, store_id, pdp_id, "published")

    with engine.connect() as conn:
        count = conn.execute(
            text("SELECT count(*) FROM pdp_version WHERE bulk_run_id = :b"), {"b": run_id}
        ).scalar_one()
    assert count == 3


# --- audit_log is fully append-only ----------------------------------------------------
def _insert_audit(engine: Engine, store_id: str) -> str:
    with engine.begin() as conn:
        return str(
            conn.execute(
                text(
                    "INSERT INTO audit_log (store_id, action) VALUES (:s, 'publish') RETURNING id"
                ),
                {"s": store_id},
            ).scalar_one()
        )


def test_audit_log_update_is_refused(migrated_instance):
    engine = migrated_instance.engine
    store_id, _, _ = _seed_store_and_pdp(engine)
    aid = _insert_audit(engine, store_id)

    with pytest.raises(DBAPIError) as exc:
        with engine.begin() as conn:
            conn.execute(text("UPDATE audit_log SET action = 'tamper' WHERE id = :i"), {"i": aid})
    assert "append-only" in str(exc.value).lower()


def test_audit_log_delete_is_refused(migrated_instance):
    engine = migrated_instance.engine
    store_id, _, _ = _seed_store_and_pdp(engine)
    aid = _insert_audit(engine, store_id)

    with pytest.raises(DBAPIError) as exc:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM audit_log WHERE id = :i"), {"i": aid})
    assert "append-only" in str(exc.value).lower()

    with engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM audit_log WHERE id = :i"), {"i": aid}
            ).scalar_one()
            == 1
        )


# --- tenancy constraint: one connection per (store, scope) -----------------------------
def test_store_connection_unique_per_scope(migrated_instance):
    engine = migrated_instance.engine
    store_id, _, _ = _seed_store_and_pdp(engine)

    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO store_connection "
                "(store_id, scope, platform_identity_email, token_ref) "
                "VALUES (:s, 'read', 'owner@store.com', 'ref-1')"
            ),
            {"s": store_id},
        )
    # a second read connection for the same store is refused
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO store_connection "
                    "(store_id, scope, platform_identity_email, token_ref) "
                    "VALUES (:s, 'read', 'owner@store.com', 'ref-2')"
                ),
                {"s": store_id},
            )
