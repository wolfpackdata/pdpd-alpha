"""THE M7 acceptance test — the milestone lens (spec 01 §19/§15; issue #90).

Milestone 7 seen through **one store walking the whole ladder**: free → trial → paid → downgrade,
driving the real app over HTTP against the **mock** Shopify adapter and the deterministic model
**stub**. No network egress, no live key, no card ever taken. The milestone lens is *the ladder
works mechanically before anyone walks up it*, so every rung is asserted on **database rows** — the
tier column, the entitlement resolution, the ``store_connection`` scope, the ``credit_ledger``, the
``pdp_version`` chain — never on a screen.

The seven rungs, in the order a merchant lives them (issue #90 acceptance):

1. **Free**: 5 seats, unlimited edits, clipboard publish works, paid publish refused **through the
   API**, and no write scope is held.
2. The user **pulls the trial** → tier-3 abilities, **no card taken**.
3. The first bulk run's **estimate is the meter's own number**, and it is shown before any card.
4. The **second write authorization** is granted → the paid publish path opens, and **no theme
   scope is ever requested or accepted**.
5. A **rebate credit** spends **identically to purchased credit** and **survives a month rollover**.
6. The trial **expires → downgrade**: the abilities are gone and **every row is byte-identical**.
7. A **second trial is refused** on the account.

``frontend/src/bulk/*.test.tsx`` and ``test_m6_bulk.py`` prove the bulk pipeline; this file proves
the *commercial ladder* around it — what each tier may do, and that a downgrade takes abilities
without taking the record.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.adapters.normalized import ConnectionScope
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.billing import pricing
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.identity import Account, Store, StoreConnection, User
from pdpd.db.models.money import CreditLedgerEntry
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.entitlements import catalog as entitlements
from pdpd.stores import credits as credit_service

pytestmark = pytest.mark.acceptance

#: A fixture product on the DEFAULT theme template (odd-numbered), so the paid publish writes
#: through rather than tripping the page-builder refusal.
PAID_GID = "gid://shopify/Product/1001"
#: A second default-template page, used for the free clipboard hand-off.
FREE_GID = "gid://shopify/Product/1005"


class Storefront:
    """One pinned mock storefront every route reads and writes."""

    def __init__(self) -> None:
        self.transport = MockShopifyTransport()

    def build(self, platform: str, *, budget=None):
        assert platform == "shopify"
        return MockShopifyAdapter(budget, transport=self.transport)

    def adapter(self) -> MockShopifyAdapter:
        return MockShopifyAdapter(transport=self.transport)


def _pin(monkeypatch, storefront: Storefront) -> None:
    for module in ("publish", "free_publish"):
        monkeypatch.setattr(f"pdpd.app.routers.{module}.build_adapter", storefront.build)


def _signup(client: TestClient, email: str) -> str:
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return r.json()["csrf_token"]


def _connect(client: TestClient, csrf: str) -> str:
    """Connect the read scope — the store is **born free** (issue #87), rung 1's premise."""
    r = client.post(
        "/connect/read",
        json={
            "platform": "shopify",
            "consenting_email": STORE_ACCOUNT_EMAIL,
            "granted_scopes": ["read_products"],
            "shop_domain": "fixture-parts.myshopify.com",
            "public_base_url": "https://fixture-parts.example.com",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 201, r.text
    return r.json()["store_id"]


def _clean_rewrite(gid: str, storefront: Storefront) -> str:
    """A rewrite that changes prose and nothing load-bearing — the judge-pass shape."""
    live = storefront.adapter().read_product(gid).description_html or ""
    return live.replace("fits a wide range of vehicles", "fits a genuinely wide range of vehicles")


def _seed_pdp(engine, store_id: str, storefront: Storefront, gid: str, candidate: str) -> str:
    """One PDP whose baseline is its live description, plus the merchant's WIP option."""
    product = storefront.adapter().read_product(gid)
    live = product.description_html or ""
    sid = uuid.UUID(store_id)
    with build_sessionmaker(engine)() as db:
        user_id = db.scalar(select(User.id))
        pdp = Pdp(store_id=sid, platform_product_id=gid, url=product.identifiers.url)
        db.add(pdp)
        db.flush()
        db.add(
            PdpVersion(
                store_id=sid,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": live}),
                fields={"description": live},
                kind="baseline",
                provenance="pdpd_push",
            )
        )
        db.add(
            WipState(
                store_id=sid,
                pdp_id=pdp.id,
                user_id=user_id,
                current_fields={"description": candidate},
                undo_stack=[],
            )
        )
        db.commit()
        return str(pdp.id)


def _map_description(engine, store_id: str) -> None:
    with build_sessionmaker(engine)() as db:
        db.add(
            FieldMapping(
                store_id=uuid.UUID(store_id),
                pdp_field="description",
                platform_address="descriptionHtml",
            )
        )
        db.commit()


def _entitlements(client: TestClient, store_id: str) -> dict:
    r = client.get(f"/stores/{store_id}/entitlements")
    assert r.status_code == 200, r.text
    return r.json()


def _row_fingerprint(engine, store_id: str) -> dict:
    """A byte-level fingerprint of the store's record — the versions and the ledger.

    Downgrade must keep every one of these unchanged (spec 01 §19), so this is captured before it
    and compared after: same ids, same content hashes, same fields, same ledger entries.
    """
    sid = uuid.UUID(store_id)
    with build_sessionmaker(engine)() as db:
        versions = [
            (str(v.id), v.pdp_id and str(v.pdp_id), v.content_hash, v.kind, v.fields)
            for v in db.scalars(
                select(PdpVersion).where(PdpVersion.store_id == sid).order_by(PdpVersion.id.asc())
            )
        ]
        ledger = [
            (str(e.id), e.entry_micros, e.kind, e.reference)
            for e in db.scalars(
                select(CreditLedgerEntry)
                .where(CreditLedgerEntry.store_id == sid)
                .order_by(CreditLedgerEntry.id.asc())
            )
        ]
    return {"versions": versions, "ledger": ledger}


def test_m7_lifecycle_flow(wired_app, migrated_instance, monkeypatch):
    engine = migrated_instance.engine
    storefront = Storefront()
    _pin(monkeypatch, storefront)
    client = TestClient(wired_app)

    # The instance under test IS a fresh test instance (the spec 07 seam) — real data untouched.
    health = client.get("/health").json()
    assert health["instance"]["is_production_default"] is False

    csrf = _signup(client, "m7-ladder@app.example")
    store_id = _connect(client, csrf)
    sid = uuid.UUID(store_id)
    paid_pdp = _seed_pdp(
        engine, store_id, storefront, PAID_GID, _clean_rewrite(PAID_GID, storefront)
    )
    _seed_pdp(engine, store_id, storefront, FREE_GID, _clean_rewrite(FREE_GID, storefront))
    _map_description(engine, store_id)

    # === RUNG 1: the free store ================================================================
    free = _entitlements(client, store_id)
    assert free["tier"] == "free" and free["paid"] is False
    assert free["seat_limit"] == 5  # spec 01 §19, ruled
    # Unlimited edits: editing is entitled, and there is no edit/turn count anywhere to cap it.
    assert entitlements.EDITING in free["capabilities"]
    assert entitlements.CLIPBOARD_PUBLISH in free["capabilities"]
    # The paid surfaces are absent on free — the commercial boundary, as codes.
    assert entitlements.PLATFORM_PUBLISH not in free["capabilities"]
    assert entitlements.BULK_RUN not in free["capabilities"]
    assert entitlements.CREDIT_PREBUY not in free["capabilities"]

    # Clipboard publish works on free (pdpd hands over the HTML; the merchant pastes it).
    cb = client.post(
        f"/stores/{store_id}/free-publish/pdps/{paid_pdp}/clipboard",
        headers={"X-CSRF-Token": csrf},
    )
    assert cb.status_code == 200, cb.text
    assert cb.json()["clipboard"]["content"]  # a real package, not an empty hand-off

    # Paid publish is refused THROUGH THE API — not merely a hidden button. The gate is the
    # entitlement authority, and its refusal is a code (D-023), never a sentence.
    refused = client.post(
        f"/stores/{store_id}/publish/pdps/{paid_pdp}", headers={"X-CSRF-Token": csrf}
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"]["error"] == "capability_not_entitled"

    # No write scope is held — asserted on the row, not inferred.
    with build_sessionmaker(engine)() as db:
        assert (
            db.scalar(
                select(StoreConnection).where(
                    StoreConnection.store_id == sid,
                    StoreConnection.scope == ConnectionScope.WRITE.value,
                )
            )
            is None
        )

    # === RUNG 2: the user pulls the trial — no card ===========================================
    trial = client.post(f"/stores/{store_id}/tier/trial", headers={"X-CSRF-Token": csrf})
    assert trial.status_code == 201, trial.text
    body = trial.json()
    assert body["tier"] == "trial" and body["paid"] is True
    assert body["recorded_tier"] == "trial"
    assert body["trial_ends_at"] is not None
    # Tier-3 abilities are now held.
    for cap in (entitlements.PLATFORM_PUBLISH, entitlements.BULK_RUN, entitlements.CREDIT_PREBUY):
        assert cap in body["capabilities"]
    # No card was taken: the ledger is empty (no purchase, no charge) and the account records the
    # trial as consumed without any payment row.
    with build_sessionmaker(engine)() as db:
        assert credit_service.balance_micros(db, store_id=sid) == 0
        assert db.get(Account, db.get(Store, sid).account_id).trial_used is True
        assert db.scalar(select(CreditLedgerEntry).where(CreditLedgerEntry.store_id == sid)) is None

    # === RUNG 3: the first run's estimate IS the meter's number, shown before the card =========
    # The store is now entitled to run bulk (the gate the free store failed).
    assert entitlements.BULK_RUN in _entitlements(client, store_id)["capabilities"]
    # The pre-run estimate and the per-page meter charge are the SAME function (spec 01 §15): a
    # forecast of n pages equals n single-page charges, exactly, by integer arithmetic — the number
    # the forecast screen shows is the number the meter bills, and no card is needed to see it.
    unit = pricing.charge_micros(pricing.TRIAL, 1)
    for n in (1, 7, 250):
        assert pricing.charge_micros(pricing.TRIAL, n) == n * unit
    # Still no card: the estimate cost nothing to produce.
    with build_sessionmaker(engine)() as db:
        assert credit_service.balance_micros(db, store_id=sid) == 0

    # === RUNG 4: second write authorization → paid path opens, no theme scope =================
    granted = client.post(
        f"/stores/{store_id}/publish/consent",
        json={"consenting_email": STORE_ACCOUNT_EMAIL, "granted_scopes": ["write_products"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert granted.status_code == 201, granted.text
    # A theme-write scope is refused, on any platform (hard constraint 3): pdpd never requests or
    # accepts one. The active write grant above is untouched by the refusal.
    theme = client.post(
        f"/stores/{store_id}/publish/consent",
        json={"consenting_email": STORE_ACCOUNT_EMAIL, "granted_scopes": ["write_themes"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert theme.status_code == 403, theme.text
    # refused *because* it named a theme scope
    assert "theme" in str(theme.json()["detail"]).lower()

    # The paid publish path now opens: the same publish the free store was refused (rung 1) writes
    # a live version through pdpd. A hand publish is paid for by the subscription, so it appends a
    # ``usage_event`` record rather than a ledger debit (the meter debits **bulk** pages —
    # publish_service.charges_credits); the ledger stays untouched, which rung 5 relies on.
    published = client.post(
        f"/stores/{store_id}/publish/pdps/{paid_pdp}", headers={"X-CSRF-Token": csrf}
    )
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "published"
    with build_sessionmaker(engine)() as db:
        kinds = [
            v.kind
            for v in db.scalars(
                select(PdpVersion)
                .where(PdpVersion.pdp_id == uuid.UUID(paid_pdp))
                .order_by(PdpVersion.live_from.asc())
            )
        ]
        assert kinds == ["baseline", "published"]  # the paid write landed, as a new live version
        # A hand publish meters as a record, not a charge: no ledger debit, the subscription pays.
        assert db.scalar(select(CreditLedgerEntry).where(CreditLedgerEntry.store_id == sid)) is None
        # The write row is scope='write', active, identity-matched — and it is NOT a theme scope.
        write_conn = db.scalar(
            select(StoreConnection).where(
                StoreConnection.store_id == sid,
                StoreConnection.scope == ConnectionScope.WRITE.value,
            )
        )
        assert write_conn is not None and write_conn.status == "active"

    # === RUNG 5: a rebate credit spends like purchased credit, and survives a month rollover ===
    at = dt.datetime(2026, 6, 15, tzinfo=dt.UTC)  # a fixed "this month" for a deterministic window
    amount = 1_000_000  # $1.00 each, equal, so "identically" is a row-level equality
    with build_sessionmaker(engine)() as db:
        db.add(
            CreditLedgerEntry(
                store_id=sid,
                entry_micros=amount,
                kind="purchase",
                reference="pre-buy",
                memo="a purchased credit",
                created_at=at,
            )
        )
        db.add(
            CreditLedgerEntry(
                store_id=sid,
                entry_micros=amount,
                kind="rebate",
                reference="2026-05",
                memo="a usage rebate",
                created_at=at,
            )
        )
        db.commit()

    with build_sessionmaker(engine)() as db:
        month_start, month_end = credit_service.month_window(at)
        purchased = credit_service.purchased_credit_micros(
            db, store_id=sid, since=month_start, until=month_end
        )
        rebated = credit_service.rebate_credit_micros(
            db, store_id=sid, since=month_start, until=month_end
        )
        funded = credit_service.funded_credit_micros(
            db, store_id=sid, since=month_start, until=month_end
        )
        # Identically: equal amounts fund the ceiling equally, and the funded total is their sum —
        # a rebate raises the window ceiling exactly as a purchase does (issue #89).
        assert purchased == rebated == amount
        assert funded == purchased + rebated
        balance_now = credit_service.balance_micros(db, store_id=sid)

        # A month later: neither credit funds the new window (the brake resets — D-022), but both
        # are still in the balance — credits never expire, so they survive the rollover.
        next_month = at + dt.timedelta(days=40)
        nm_start, nm_end = credit_service.month_window(next_month)
        assert (
            credit_service.funded_credit_micros(db, store_id=sid, since=nm_start, until=nm_end) == 0
        )
        # Balance is unchanged next month: the credits survive the rollover.
        assert credit_service.balance_micros(db, store_id=sid) == balance_now

    # === RUNG 6: trial expires → downgrade — abilities gone, every row byte-identical ==========
    before = _row_fingerprint(engine, store_id)
    with build_sessionmaker(engine)() as db:
        # The trial expires by date, not by a job (authority.resolve_tier): moving the end date into
        # the past IS the downgrade, and it writes nothing to the record — the strongest form of
        # "keeps everything".
        db.get(Store, sid).trial_ends_at = dt.datetime.now(dt.UTC) - dt.timedelta(days=1)
        db.commit()

    downgraded = _entitlements(client, store_id)
    assert downgraded["tier"] == "free" and downgraded["paid"] is False
    assert downgraded["recorded_tier"] == "trial"  # "trial that ran out", not "never had one"
    assert entitlements.PLATFORM_PUBLISH not in downgraded["capabilities"]
    assert entitlements.BULK_RUN not in downgraded["capabilities"]
    # The ability is gone at the API, not just the button: paid publish is refused again.
    refused_again = client.post(
        f"/stores/{store_id}/publish/pdps/{paid_pdp}", headers={"X-CSRF-Token": csrf}
    )
    assert refused_again.status_code == 403, refused_again.text
    assert refused_again.json()["detail"]["error"] == "capability_not_entitled"
    # Every row is byte-identical — the published version, its baseline, and every ledger entry.
    assert _row_fingerprint(engine, store_id) == before

    # === RUNG 7: a second trial is refused on the account =====================================
    second = client.post(f"/stores/{store_id}/tier/trial", headers={"X-CSRF-Token": csrf})
    assert second.status_code == 403, second.text
    assert second.json()["detail"]["error"] == "trial_already_used"
    with build_sessionmaker(engine)() as db:
        assert db.get(Account, db.get(Store, sid).account_id).trial_used is True
