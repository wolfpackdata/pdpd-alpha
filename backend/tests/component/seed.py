"""Direct-ORM seeding helpers for the ingest/worker component tests.

The connect flow (unit 2) already has end-to-end coverage; the worker tests need a connected
store to exist, not to re-exercise the wizard. These helpers seed the minimal identity/tenancy
rows a store-scoped ingest needs: an account, a user, the store, the admin seat, and an active
read connection (the plagiarism gate that makes ingestion legitimate).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import Engine

from pdpd.db.models.identity import Account, Store, StoreConnection, StoreUser, User
from pdpd.db.session import build_sessionmaker


@dataclass(frozen=True)
class SeededStore:
    store_id: uuid.UUID
    user_id: uuid.UUID
    account_id: uuid.UUID


def seed_connected_store(
    engine: Engine, *, platform: str = "shopify", email: str = "owner@seed.example"
) -> SeededStore:
    """Create account → user → store → admin seat → active read connection; return their ids."""
    maker = build_sessionmaker(engine)
    with maker() as db:
        account = Account()
        db.add(account)
        db.flush()

        user = User(account_id=account.id, email=email, password_hash="seeded-not-a-real-hash")
        db.add(user)
        db.flush()

        store = Store(
            account_id=account.id,
            platform=platform,
            name="Seed Store",
            public_base_url="https://seed.example",
        )
        db.add(store)
        db.flush()

        db.add(StoreUser(store_id=store.id, user_id=user.id, role="admin"))
        db.add(
            StoreConnection(
                store_id=store.id,
                scope="read",
                platform_identity_email=email,
                token_ref=f"store/{store.id}/connection/read/token",
                granted_by=user.id,
                status="active",
            )
        )
        db.commit()
        return SeededStore(store_id=store.id, user_id=user.id, account_id=account.id)
