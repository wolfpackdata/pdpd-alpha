"""Component: the monthly usage rebate — measured, funding, once, never expiring (issue #89).

The rebate is the only writer of a ``rebate`` ledger row in pdpd, so its guarantees are asserted
against a real Postgres:

* it **measures** a closed month's metered spend and credits the ladder's rate — a number Ry set,
  never the spec's placeholder;
* the credit **funds the live window's ceiling exactly as a purchased credit does**, and a rebate
  and a purchase are **indistinguishable in spend behaviour** and both **outlive a month rollover**;
* it credits **exactly once** — the database refuses a second award for the same store and month;
* with **no ladder configured** the API states no rate at all (D-023).
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient
from seed import seed_connected_store
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.billing import pricing
from pdpd.billing import rebate_config as rc
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.identity import Store, User
from pdpd.db.models.money import CreditLedgerEntry
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.stores import credits as credit_service
from pdpd.stores import rebate as rebate_service
from pdpd.workers import rebate as rebate_worker

pytestmark = pytest.mark.component

# A fixed clock so "the month that just closed" never depends on when the suite runs.
_MARCH = dt.datetime(2026, 3, 10, 12, 0, tzinfo=dt.UTC)
_FEB_START = dt.datetime(2026, 2, 1, 0, 0, tzinfo=dt.UTC)


def _store_on_tier(engine, tier: str, *, email: str) -> uuid.UUID:
    seeded = seed_connected_store(engine, email=email)
    with build_sessionmaker(engine)() as db:
        db.get(Store, seeded.store_id).tier = tier
        db.commit()
    return seeded.store_id


def _seed_metered_spend(engine, store_id: uuid.UUID, *, pages: int, tier: str, at: dt.datetime):
    """Write ``pages`` worth of metered spend, dated ``at`` — a real debit against a real version."""  # noqa: E501
    unit = pricing.unit_price_micros(tier)
    with build_sessionmaker(engine)() as db:
        pdp = Pdp(store_id=store_id, platform_product_id=f"gid://x/{uuid.uuid4()}", url="https://x")
        db.add(pdp)
        db.flush()
        version = PdpVersion(
            store_id=store_id,
            pdp_id=pdp.id,
            content_hash=content_hash({"d": str(uuid.uuid4())}),
            fields={"d": "x"},
            kind="published",
            provenance="pdpd_push",
            live_from=at,
        )
        db.add(version)
        db.flush()
        db.add(
            CreditLedgerEntry(
                store_id=store_id,
                entry_micros=-pages * unit,
                kind="meter_debit",
                unit_price_micros=unit,
                quantity=pages,
                version_id=version.id,
                created_at=at,
            )
        )
        db.commit()
    return pages * unit


# --- the mechanism: measure, rate, credit, once -------------------------------------------------
def test_the_monthly_rebate_measures_a_closed_month_and_funds_the_live_window(migrated_instance):
    """A configured ladder pays back a rate of the closed month's spend, funding the live window.

    Ten pages published in February earn a 10% rebate, credited in March: the credit is a positive
    ``rebate`` row whose ``reference`` names February, and — dated at the award moment — it **funds
    March's ceiling exactly as a purchased credit would** (issue #89). February's measured spend is
    untouched by the credit.

    **Counterfactual:** date the rebate in the closed month it rewards (``created_at`` in February)
    rather than now, and ``funded_micros`` in March reads 0 — the earned credit would fund a window
    nobody is spending against, buying the merchant no room. Measured: moving the row's date into
    February fails the March ``funded_micros`` assertion below.
    """
    engine = migrated_instance.engine
    store_id = _store_on_tier(engine, pricing.TIER_1, email=STORE_ACCOUNT_EMAIL)
    unit = pricing.unit_price_micros(pricing.TIER_1)
    feb_spend = _seed_metered_spend(engine, store_id, pages=10, tier=pricing.TIER_1, at=_FEB_START)

    ladders = rc.BillingLadders(usage_rebate=(rc.Rung(0, 1000),))  # 10%, Ry-set
    with build_sessionmaker(engine)() as db:
        # Awarded in March (the live month) for February (the closed month it rewards).
        award = rebate_service.award_monthly_rebate(
            db, store_id=store_id, ladders=ladders, month_start=_FEB_START, now=_MARCH
        )
        db.commit()

    assert award.status == rebate_service.AWARD_CREDITED
    assert award.month == "2026-02"
    assert award.measured_spend_micros == feb_spend == 10 * unit
    assert award.rate_bps == 1000
    assert award.rebate_micros == feb_spend // 10  # 10% of ten pages = one page's worth

    with build_sessionmaker(engine)() as db:
        # The row is a positive rebate carrying February's reference.
        row = db.scalar(
            select(CreditLedgerEntry).where(
                CreditLedgerEntry.store_id == store_id, CreditLedgerEntry.kind == "rebate"
            )
        )
        assert row.entry_micros == award.rebate_micros
        assert row.reference == "usage-rebate:2026-02"
        assert row.bulk_run_id is None

        # In MARCH the rebate funds the ceiling exactly like a purchase, and Feb's spend is intact.
        march = credit_service.store_spend(db, store_id=store_id, now=_MARCH)
        assert march.monthly.funded_micros == award.rebate_micros
        assert march.monthly.ceiling_micros == march.monthly.cap_micros + award.rebate_micros
        feb_start, feb_end = credit_service.month_window(_FEB_START)
        assert (
            credit_service.metered_spend_micros(
                db, store_id=store_id, since=feb_start, until=feb_end
            )
            == feb_spend
        ), "the rebate did not net February's real published spend away"


def test_the_rebate_is_credited_exactly_once_across_a_re_run(migrated_instance):
    """A second award for the same store and month credits nothing — the balance is unchanged.

    **Counterfactual:** remove the pre-check *and* the ``uq_credit_ledger_store_month_rebate`` index
    and a re-run doubles the rebate; with the index alone the second award raises instead of
    returning ``duplicate``. Both the graceful pre-check and the hard DB guard are asserted (the
    latter directly in ``test_the_database_refuses_a_second_store_month_rebate``).
    """
    engine = migrated_instance.engine
    store_id = _store_on_tier(engine, pricing.TIER_1, email=STORE_ACCOUNT_EMAIL)
    _seed_metered_spend(engine, store_id, pages=10, tier=pricing.TIER_1, at=_FEB_START)
    ladders = rc.BillingLadders(usage_rebate=(rc.Rung(0, 1000),))

    with build_sessionmaker(engine)() as db:
        first = rebate_service.award_monthly_rebate(
            db, store_id=store_id, ladders=ladders, month_start=_FEB_START
        )
        db.commit()
    with build_sessionmaker(engine)() as db:
        balance_after_first = credit_service.balance_micros(db, store_id=store_id)
        second = rebate_service.award_monthly_rebate(
            db, store_id=store_id, ladders=ladders, month_start=_FEB_START
        )
        db.commit()

    assert first.status == rebate_service.AWARD_CREDITED
    assert second.status == rebate_service.AWARD_DUPLICATE
    with build_sessionmaker(engine)() as db:
        assert credit_service.balance_micros(db, store_id=store_id) == balance_after_first
        rebate_rows = db.scalar(
            select(func.count())
            .select_from(CreditLedgerEntry)
            .where(CreditLedgerEntry.store_id == store_id, CreditLedgerEntry.kind == "rebate")
        )
        assert rebate_rows == 1, "exactly one rebate row for the month — never two"


def test_the_database_refuses_a_second_store_month_rebate(migrated_instance):
    """``uq_credit_ledger_store_month_rebate`` is the hard *never two* guard (migration 0020).

    **Counterfactual:** drop the index and the second insert below succeeds — two rebates for one
    store-month, i.e. a merchant paid their loyalty credit twice by a job that ran twice.
    """
    engine = migrated_instance.engine
    store_id = _store_on_tier(engine, pricing.TIER_1, email=STORE_ACCOUNT_EMAIL)
    with build_sessionmaker(engine)() as db:
        credit_service.record_rebate_credit(
            db, store_id=store_id, credit_micros=5_000, reference="usage-rebate:2026-02", memo="a"
        )
        db.commit()
    with build_sessionmaker(engine)() as db:
        with pytest.raises(IntegrityError):
            credit_service.record_rebate_credit(
                db,
                store_id=store_id,
                credit_micros=5_000,
                reference="usage-rebate:2026-02",
                memo="b",
            )
            db.commit()


def test_an_unconfigured_ladder_credits_nothing_and_states_no_rate(migrated_instance):
    """No ladder means no rate applies — the award is ``not_configured`` and pays nothing.

    **Counterfactual:** seed the ladder with the spec's placeholder rung and this store, which Ry
    configured nothing for, would be paid against a rate no one decided.
    """
    engine = migrated_instance.engine
    store_id = _store_on_tier(engine, pricing.TIER_1, email=STORE_ACCOUNT_EMAIL)
    _seed_metered_spend(engine, store_id, pages=10, tier=pricing.TIER_1, at=_FEB_START)

    with build_sessionmaker(engine)() as db:
        award = rebate_service.award_monthly_rebate(
            db, store_id=store_id, ladders=rc.BillingLadders(), month_start=_FEB_START
        )
        db.commit()
    assert award.status == rebate_service.AWARD_NOT_CONFIGURED
    assert award.rebate_micros == 0
    # The measured spend is still reported (that is a fact), but no rate appears on the wire.
    assert award.measured_spend_micros == 10 * pricing.unit_price_micros(pricing.TIER_1)
    assert "rate_bps" not in award.payload()

    with build_sessionmaker(engine)() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(CreditLedgerEntry)
                .where(CreditLedgerEntry.store_id == store_id, CreditLedgerEntry.kind == "rebate")
            )
            == 0
        )


# --- acceptance criterion 3: rebate ≡ purchase, both outlive a window boundary -------------------
def test_a_rebate_and_a_purchase_are_indistinguishable_and_survive_a_month_rollover(
    migrated_instance,
):
    """A rebate credit and a purchased credit spend the same and neither expires (issue #89).

    Two stores are given the same-sized credit — one a ``rebate``, one a ``purchase`` — in the same
    window. In that window both fund the ceiling by exactly the credit (indistinguishable in spend
    behaviour); a month later both balances are **unchanged** (credits never expire) and both
    ceilings are back to the merchant's own cap (the per-window brake, D-022) — again identically.

    **Counterfactual:** give ``credit_ledger`` an ``expires_at`` and sweep it at month end, or leave
    ``rebate`` out of :data:`~pdpd.stores.credits._FUNDING_KINDS`, and the two stores diverge — the
    rebate store's balance drops at rollover, or its funded window ceiling never rose. Either breaks
    the "indistinguishable" claim this test is named for.
    """
    engine = migrated_instance.engine
    rebate_store = _store_on_tier(engine, pricing.TIER_1, email=STORE_ACCOUNT_EMAIL)
    purchase_store = _store_on_tier(engine, pricing.TIER_1, email="buyer@seed.example")
    amount = 5_000_000

    with build_sessionmaker(engine)() as db:
        # The rebate credit, dated in March (the window under test).
        db.add(
            CreditLedgerEntry(
                store_id=rebate_store,
                entry_micros=amount,
                kind="rebate",
                reference="usage-rebate:2026-02",
                created_at=_MARCH,
            )
        )
        # The purchased credit, same size, same window.
        db.add(
            CreditLedgerEntry(
                store_id=purchase_store,
                entry_micros=amount,
                kind="purchase",
                reference="evt_march",
                created_at=_MARCH,
            )
        )
        db.commit()

    with build_sessionmaker(engine)() as db:
        r_march = credit_service.store_spend(db, store_id=rebate_store, now=_MARCH)
        p_march = credit_service.store_spend(db, store_id=purchase_store, now=_MARCH)
        # Indistinguishable in the window: same balance, same funding of the ceiling.
        assert r_march.balance_micros == p_march.balance_micros == amount
        assert r_march.monthly.funded_micros == p_march.monthly.funded_micros == amount
        assert r_march.monthly.ceiling_micros == p_march.monthly.ceiling_micros

    # DRIVE THE ROLLOVER: read both a full month later.
    april = _MARCH + dt.timedelta(days=31)
    with build_sessionmaker(engine)() as db:
        r_apr = credit_service.store_spend(db, store_id=rebate_store, now=april)
        p_apr = credit_service.store_spend(db, store_id=purchase_store, now=april)
        # Balance UNCHANGED for both — neither credit expired at the boundary.
        assert r_apr.balance_micros == p_apr.balance_micros == amount
        # And the per-window brake is back to the merchant's own cap for both, identically.
        assert r_apr.monthly.funded_micros == p_apr.monthly.funded_micros == 0
        assert r_apr.monthly.ceiling_micros == r_apr.monthly.cap_micros
        assert p_apr.monthly.ceiling_micros == p_apr.monthly.cap_micros


# --- the batch driver ---------------------------------------------------------------------------
def test_the_rebate_batch_awards_every_store_and_is_idempotent(migrated_instance):
    """The month-close batch pays each store once and a re-run pays no one twice.

    **Counterfactual:** have the batch remember its own cursor and skip stores instead of relying on
    the DB guard, and a crash mid-batch would either double-pay the stores it already did or never
    finish the rest. The idempotency living in the database is what makes a bare re-run safe.
    """
    engine = migrated_instance.engine
    a = _store_on_tier(engine, pricing.TIER_1, email=STORE_ACCOUNT_EMAIL)
    b = _store_on_tier(engine, pricing.TIER_3, email="second@seed.example")
    _seed_metered_spend(engine, a, pages=10, tier=pricing.TIER_1, at=_FEB_START)
    _seed_metered_spend(engine, b, pages=20, tier=pricing.TIER_3, at=_FEB_START)
    ladders = rc.BillingLadders(usage_rebate=(rc.Rung(0, 1000),))
    session_factory = build_sessionmaker(engine)

    first = rebate_worker.run_monthly_rebate_batch(session_factory, ladders=ladders, now=_MARCH)
    assert first.month == "2026-02"
    assert first.credited == 2
    assert first.total_credited_micros > 0

    with build_sessionmaker(engine)() as db:
        balances = {s: credit_service.balance_micros(db, store_id=s) for s in (a, b)}

    second = rebate_worker.run_monthly_rebate_batch(session_factory, ladders=ladders, now=_MARCH)
    assert second.credited == 0
    assert second.duplicate == 2
    assert second.total_credited_micros == 0
    with build_sessionmaker(engine)() as db:
        for s in (a, b):
            assert credit_service.balance_micros(db, store_id=s) == balances[s]


# --- the API honesty gate (D-023) ---------------------------------------------------------------
def _signup_store(wired_app, engine) -> tuple[TestClient, str, str]:
    client = TestClient(wired_app)
    r = client.post(
        "/auth/signup", json={"email": "rebate-api@example.com", "password": "hunter2pw"}
    )
    assert r.status_code == 201, r.text
    csrf = r.json()["csrf_token"]
    with build_sessionmaker(engine)() as db:
        user = db.scalar(select(User).where(User.email == "rebate-api@example.com"))
        store = Store(account_id=user.account_id, platform="shopify", name="S", tier=pricing.TIER_1)
        db.add(store)
        db.flush()
        from pdpd.db.models.identity import StoreUser

        db.add(StoreUser(store_id=store.id, user_id=user.id, role="admin"))
        db.commit()
        return client, csrf, str(store.id)


def test_the_rebate_endpoint_never_renders_a_placeholder_rate(wired_app, migrated_instance):
    """Unconfigured → ``configured: false`` and **no rate**; configured → Ry's decided rate.

    **Counterfactual:** have :func:`read_rebate` fall back to the spec's placeholder when no ladder
    is set and the first response below carries a ``rate_bps`` — a number no one decided, rendered
    to a merchant as their rebate rate. That is exactly the D-023 boundary this asserts.
    """
    engine = migrated_instance.engine
    client, _csrf, store_id = _signup_store(wired_app, engine)

    # Default instance: no billing.json, so no rebate program.
    unconfigured = client.get(f"/stores/{store_id}/billing/rebate")
    assert unconfigured.status_code == 200, unconfigured.text
    body = unconfigured.json()
    assert body["configured"] is False
    assert body["rate_bps"] is None
    assert body["projected_rebate_micros"] is None
    # The measured spend is still an honest fact, and it is a number pdpd actually summed.
    assert body["measured_spend_micros"] == 0

    # Ry configures a ladder on this instance — now a decided rate may be shown.
    wired_app.state.billing_ladders = rc.BillingLadders(usage_rebate=(rc.Rung(0, 750),))
    configured = client.get(f"/stores/{store_id}/billing/rebate").json()
    assert configured["configured"] is True
    assert configured["rate_bps"] == 750
    assert configured["projected_rebate_micros"] == 0  # measured zero spend, a real number
