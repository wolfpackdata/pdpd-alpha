"""Component: the trial is once per account forever — through deletion and re-connection (#89).

Unit 1 landed the trial; issue #89 pins the load-bearing clause: *"once per account forever"* must
**survive store deletion, store re-connection, and a second store on the same account**. The flag
lives on the account (``account.trial_used``) and is never cleared, so:

* deleting the trialed store leaves the account's one-trial spent, and
* any later store on the account — a re-connection or a brand-new one — is refused a second trial.

Plus the acceptance sequence: pulled → consumed → expired → downgraded, **with zero rows
destroyed**, asserted on the database rather than the API.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from seed import seed_connected_store
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.billing import pricing
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.identity import Account, Store, StoreConnection, StoreUser
from pdpd.db.models.money import CreditLedgerEntry
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.entitlements import authority, catalog

pytestmark = pytest.mark.component


def _second_store(engine, account_id: uuid.UUID, user_id: uuid.UUID, name: str) -> uuid.UUID:
    with build_sessionmaker(engine)() as db:
        store = Store(account_id=account_id, platform="shopify", name=name, tier=catalog.FREE)
        db.add(store)
        db.flush()
        db.add(StoreUser(store_id=store.id, user_id=user_id, role="admin"))
        db.commit()
        return store.id


def test_the_trialed_store_cannot_be_deleted_to_reset_the_account_trial(migrated_instance):
    """There is no *delete the store, get a fresh trial* path — the trial is once per account (#89).

    "Survive store deletion" has a stronger form in this schema than a soft flag: the trial writes
    an ``audit_log`` row (append-only, ADR 0002), so the trialed store **cannot be hard-deleted at
    all** — its own indelible provenance holds it in place. And the once-ever fact lives on the
    account, so even after the store is disconnected (its connection and seat removed, the closest
    to "gone" the record allows) a new store on the account is refused a second trial.

    **Counterfactual:** move ``trial_used`` onto the store (or clear it on disconnect) and the new
    store below pulls a second trial — a fresh 30-day tier 3 on every reconnect, an endless supply.
    """
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)

    with build_sessionmaker(engine)() as db:
        authority.start_trial(db, store_id=seeded.store_id, user_id=seeded.user_id)
        db.commit()
        assert db.get(Account, seeded.account_id).trial_used is True

    # The store cannot be hard-deleted: its trial audit row (append-only) refuses to let it go, so
    # there is no route by which deleting the store could hand back the account's spent trial.
    with build_sessionmaker(engine)() as db:
        with pytest.raises(IntegrityError):
            db.execute(delete(Store).where(Store.id == seeded.store_id))
            db.commit()
        db.rollback()

    # Disconnect it instead (connection + seat gone) — the account still remembers its one trial.
    with build_sessionmaker(engine)() as db:
        db.execute(delete(StoreConnection).where(StoreConnection.store_id == seeded.store_id))
        db.execute(delete(StoreUser).where(StoreUser.store_id == seeded.store_id))
        db.commit()
        assert db.get(Account, seeded.account_id).trial_used is True

    # A new store on the same account (a re-connection) is refused a second trial.
    new_store = _second_store(engine, seeded.account_id, seeded.user_id, "Reconnected")
    with build_sessionmaker(engine)() as db:
        with pytest.raises(authority.EntitlementDenied) as exc:
            authority.start_trial(db, store_id=new_store, user_id=seeded.user_id)
        assert exc.value.code == authority.TRIAL_ALREADY_USED


def test_a_second_store_on_the_same_account_cannot_pull_its_own_trial(migrated_instance):
    """Two live stores, one account: the trial is the account's, not the store's (spec 01 §19).

    **Counterfactual:** as above — a store-scoped ``trial_used`` lets the second store trial while
    the first is still trialing, doubling the free tier-3 window per account.
    """
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)
    other = _second_store(engine, seeded.account_id, seeded.user_id, "Second")

    with build_sessionmaker(engine)() as db:
        authority.start_trial(db, store_id=seeded.store_id, user_id=seeded.user_id)
        db.commit()
    with build_sessionmaker(engine)() as db:
        with pytest.raises(authority.EntitlementDenied) as exc:
            authority.start_trial(db, store_id=other, user_id=seeded.user_id)
        assert exc.value.code == authority.TRIAL_ALREADY_USED
        # The trialed store is unaffected — it is on trial, the other is still free.
        assert authority.resolve_tier(db.get(Store, seeded.store_id)) == catalog.TRIAL
        assert authority.resolve_tier(db.get(Store, other)) == catalog.FREE


def _dump(engine, store_id: uuid.UUID) -> dict[str, list[tuple]]:
    dump: dict[str, list[tuple]] = {}
    with build_sessionmaker(engine)() as db:
        for table in ("pdp_version", "credit_ledger"):
            rows = db.execute(
                text(f"SELECT * FROM {table} WHERE store_id = :s ORDER BY id"),  # noqa: S608
                {"s": store_id},
            ).fetchall()
            dump[table] = [tuple(str(v) for v in row) for row in rows]
    return dump


def test_trial_pulled_consumed_expired_downgrades_and_destroys_no_row(migrated_instance):
    """Pull → consume → expire → downgrade, with **zero rows destroyed** (issue #89 acceptance 1).

    The trial store accumulates the three kinds of row a downgrade could be tempted to clean up —
    a version, a meter debit, and a **rebate** credit — then the trial expires (read-time, no job)
    and the store is explicitly downgraded to free. Every row is read out of Postgres before and
    after and compared value for value; what changes is only the effective tier and the abilities.

    **Counterfactual:** add any ``DELETE`` of the store's ledger or versions to
    :func:`pdpd.entitlements.authority.change_tier` and the dumps below diverge; the ledger's
    append-only trigger would also refuse it outright.
    """
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)

    with build_sessionmaker(engine)() as db:
        store = authority.start_trial(db, store_id=seeded.store_id, user_id=seeded.user_id)
        assert authority.resolve_tier(store) == catalog.TRIAL
        # Seed a version, a debit against it, and a rebate credit — the record a downgrade keeps.
        pdp = Pdp(store_id=seeded.store_id, platform_product_id="gid://x/1", url="https://x")
        db.add(pdp)
        db.flush()
        version = PdpVersion(
            store_id=seeded.store_id,
            pdp_id=pdp.id,
            content_hash=content_hash({"d": "x"}),
            fields={"d": "x"},
            kind="published",
            provenance="pdpd_push",
            live_from=dt.datetime.now(dt.UTC),
        )
        db.add(version)
        db.flush()
        db.add(
            CreditLedgerEntry(
                store_id=seeded.store_id,
                entry_micros=-pricing.unit_price_micros(pricing.TIER_3),
                kind="meter_debit",
                unit_price_micros=pricing.unit_price_micros(pricing.TIER_3),
                quantity=1,
                version_id=version.id,
            )
        )
        db.add(
            CreditLedgerEntry(
                store_id=seeded.store_id,
                entry_micros=250_000,
                kind="rebate",
                reference="usage-rebate:2026-01",
            )
        )
        db.commit()

    before = _dump(engine, seeded.store_id)
    assert before["pdp_version"] and len(before["credit_ledger"]) == 2

    # EXPIRE the trial (read-time downgrade), then make the downgrade explicit.
    with build_sessionmaker(engine)() as db:
        store = db.get(Store, seeded.store_id)
        store.trial_ends_at = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
        db.commit()
        assert authority.resolve_tier(db.get(Store, seeded.store_id)) == catalog.FREE

    with build_sessionmaker(engine)() as db:
        authority.change_tier(
            db, store_id=seeded.store_id, tier=catalog.FREE, user_id=seeded.user_id
        )
        db.commit()

    after = _dump(engine, seeded.store_id)
    assert after == before, "a downgrade moved a row — the record must survive the abilities"

    # The abilities are gone; the record is intact and still countable.
    with build_sessionmaker(engine)() as db:
        assert not authority.is_entitled(db, store_id=seeded.store_id, capability=catalog.BULK_RUN)
        assert (
            db.scalar(
                select(func.count())
                .select_from(CreditLedgerEntry)
                .where(CreditLedgerEntry.store_id == seeded.store_id)
            )
            == 2
        )
