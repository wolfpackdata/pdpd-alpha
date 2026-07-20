"""Component: the write-consent flow — the second, explicit authorization (D-013; spec 08 §1-2).

Over a real cluster: ``connect_write`` against the mock, the same-store-email identity rule, the
theme-write refusal, the ``store_connection`` (``scope='write'``) row, and idempotency.
"""

from __future__ import annotations

import uuid

import pytest
from seed import seed_connected_store

from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.identity import StoreConnection, User
from pdpd.db.session import build_sessionmaker
from pdpd.stores import publish_consent as consent

pytestmark = pytest.mark.component


def _user(db, user_id: uuid.UUID) -> User:
    return db.get(User, user_id)


def test_grant_write_connection_writes_the_scope_write_row(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)

    with build_sessionmaker(engine)() as db:
        result = consent.grant_write_connection(
            db,
            migrated_instance.seams.secrets,
            store_id=seeded.store_id,
            user=_user(db, seeded.user_id),
            adapter=MockShopifyAdapter(),
            consenting_email=STORE_ACCOUNT_EMAIL,
            granted_scopes=("write_products",),
        )
        db.commit()
        assert result.created is True
        assert result.connection.scope == "write"

    with build_sessionmaker(engine)() as db:
        rows = list(
            db.query(StoreConnection).filter(StoreConnection.store_id == seeded.store_id).all()
        )
        scopes = {r.scope for r in rows}
        assert scopes == {"read", "write"}  # exactly the two consents (spec 03 §1)
        write_row = next(r for r in rows if r.scope == "write")
        assert write_row.platform_identity_email == STORE_ACCOUNT_EMAIL
        assert write_row.status == "active"
        # The token is stored by reference, never inlined (spec 08 §1).
        assert write_row.token_ref
        assert "token" in write_row.token_ref and STORE_ACCOUNT_EMAIL not in write_row.token_ref
    # ...and the token itself lives in the secrets seam under that ref.
    assert migrated_instance.seams.secrets.get(write_row.token_ref) is not None


def test_write_consent_refuses_an_unaffiliated_identity(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)

    with build_sessionmaker(engine)() as db:
        with pytest.raises(consent.WriteConsentRefused):
            consent.grant_write_connection(
                db,
                migrated_instance.seams.secrets,
                store_id=seeded.store_id,
                user=_user(db, seeded.user_id),
                adapter=MockShopifyAdapter(),
                consenting_email="stranger@not-the-store.example",
                granted_scopes=("write_products",),
            )
        db.rollback()

    with build_sessionmaker(engine)() as db:
        # Nothing stored: still only the read connection (spec 08 §1).
        rows = db.query(StoreConnection).filter(StoreConnection.store_id == seeded.store_id).all()
        assert {r.scope for r in rows} == {"read"}


def test_write_consent_requires_the_same_identity_as_the_read_connection(migrated_instance):
    engine = migrated_instance.engine
    # The read connection authenticated as a *different* store-account email than the write attempt.
    seeded = seed_connected_store(engine, email="other-admin@fixture-parts.example.com")

    with build_sessionmaker(engine)() as db:
        with pytest.raises(consent.WriteConsentRefused, match="same store account identity"):
            consent.grant_write_connection(
                db,
                migrated_instance.seams.secrets,
                store_id=seeded.store_id,
                user=_user(db, seeded.user_id),
                adapter=MockShopifyAdapter(),
                consenting_email=STORE_ACCOUNT_EMAIL,  # recognized by the mock, but not the read id
                granted_scopes=("write_products",),
            )
        db.rollback()


def test_write_consent_refuses_a_theme_write_scope(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)

    with build_sessionmaker(engine)() as db:
        with pytest.raises(consent.WriteConsentRefused, match="never holds"):
            consent.grant_write_connection(
                db,
                migrated_instance.seams.secrets,
                store_id=seeded.store_id,
                user=_user(db, seeded.user_id),
                adapter=MockShopifyAdapter(),
                consenting_email=STORE_ACCOUNT_EMAIL,
                granted_scopes=("write_products", "write_themes"),  # never a theme-write scope
            )
        db.rollback()


def test_write_consent_is_idempotent_one_row_per_scope(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)

    for expected_created in (True, False):
        with build_sessionmaker(engine)() as db:
            result = consent.grant_write_connection(
                db,
                migrated_instance.seams.secrets,
                store_id=seeded.store_id,
                user=_user(db, seeded.user_id),
                adapter=MockShopifyAdapter(),
                consenting_email=STORE_ACCOUNT_EMAIL,
                granted_scopes=("write_products",),
            )
            db.commit()
            assert result.created is expected_created

    with build_sessionmaker(engine)() as db:
        writes = (
            db.query(StoreConnection)
            .filter(
                StoreConnection.store_id == seeded.store_id,
                StoreConnection.scope == "write",
            )
            .all()
        )
        assert len(writes) == 1  # the (store_id, scope) unique constraint holds
