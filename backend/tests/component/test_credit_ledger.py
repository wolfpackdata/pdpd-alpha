"""Component: the credit ledger's structural guarantees, against a real Postgres (issue #77).

These are the properties spec 03 §5 states about *the data*, so they are asserted against the
database rather than against the code that usually writes it. Each one is a thing an application
bug, a retried job, or a hand-written ``UPDATE`` must not be able to do.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from seed import seed_connected_store
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.billing import pricing
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.money import CreditLedgerEntry
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.stores import credits as credit_service

pytestmark = pytest.mark.component


def _store_with_version(engine) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """A connected store with one page and one published version to hang a debit on."""
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)
    with build_sessionmaker(engine)() as db:
        pdp = Pdp(
            store_id=seeded.store_id,
            platform_product_id="gid://shopify/Product/1001",
            url="https://example.test/p/1001",
            title="A page",
            sku="1001",
        )
        db.add(pdp)
        db.flush()
        version = PdpVersion(
            store_id=seeded.store_id,
            pdp_id=pdp.id,
            content_hash=content_hash({"description": "<p>hi</p>"}),
            fields={"description": "<p>hi</p>"},
            kind="published",
            provenance="pdpd_push",
            live_from=dt.datetime.now(dt.UTC),
        )
        db.add(version)
        db.commit()
        return seeded.store_id, pdp.id, version.id


def test_the_ledger_is_append_only_at_the_database(migrated_instance):
    """``UPDATE`` and ``DELETE`` on ``credit_ledger`` raise — a balance is only ever re-summed.

    **Counterfactual:** drop the ``credit_ledger_is_append_only`` trigger from migration 0018 and
    both statements below succeed silently. A ledger that can be edited is a ledger whose history
    proves nothing, and every guarantee in this milestone — one debit per page, the window a
    purchase funds, the reconciliation — is only as good as the rows staying put.
    """
    engine = migrated_instance.engine
    store_id, pdp_id, version_id = _store_with_version(engine)
    with build_sessionmaker(engine)() as db:
        entry = credit_service.record_meter_debit(
            db,
            store_id=store_id,
            version_id=version_id,
            bulk_run_id=None,
            tier=pricing.TIER_1,
            pdp_id=pdp_id,
        )
        db.commit()
        entry_id = entry.id

    with build_sessionmaker(engine)() as db:
        with pytest.raises(DBAPIError, match="append-only"):
            db.execute(
                text("UPDATE credit_ledger SET entry_micros = -1 WHERE id = :id"),
                {"id": entry_id},
            )
        db.rollback()
        with pytest.raises(DBAPIError, match="append-only"):
            db.execute(text("DELETE FROM credit_ledger WHERE id = :id"), {"id": entry_id})
        db.rollback()
        assert db.get(CreditLedgerEntry, entry_id) is not None


def test_credits_never_expire_because_there_is_nowhere_to_write_an_expiry(migrated_instance):
    """No expiry column exists on ``credit_ledger`` — deliberately (spec 03 §5, planning 05 §4).

    **Counterfactual:** add an ``expires_at`` column in a future migration and this fails. That is
    the point: *"credits never expire"* is a ruled promise on the pricing page, and the cheapest
    way to keep it is to have no place to record an expiry and a test that notices one appearing.
    """
    columns = {c["name"] for c in inspect(migrated_instance.engine).get_columns("credit_ledger")}
    offenders = {c for c in columns if "expir" in c or c in ("valid_until", "lapses_at")}
    assert not offenders, f"credit_ledger grew an expiry column: {offenders}"


def test_a_published_version_can_be_debited_only_once(migrated_instance):
    """The partial unique index is the "never two" half of the money invariant.

    **Counterfactual:** drop ``uq_credit_ledger_meter_version`` and the second insert below
    succeeds — the merchant is billed twice for one published page, and every code path that
    prevents it today is the only thing standing in the way.
    """
    engine = migrated_instance.engine
    store_id, pdp_id, version_id = _store_with_version(engine)
    with build_sessionmaker(engine)() as db:
        credit_service.record_meter_debit(
            db,
            store_id=store_id,
            version_id=version_id,
            bulk_run_id=None,
            tier=pricing.TIER_1,
            pdp_id=pdp_id,
        )
        db.commit()
    with build_sessionmaker(engine)() as db:
        with pytest.raises(IntegrityError):
            credit_service.record_meter_debit(
                db,
                store_id=store_id,
                version_id=version_id,
                bulk_run_id=None,
                tier=pricing.TIER_1,
                pdp_id=pdp_id,
            )
            db.commit()
    with build_sessionmaker(engine)() as db:
        assert (
            db.scalar(select(CreditLedgerEntry).where(CreditLedgerEntry.version_id == version_id))
            is not None
        )
        assert credit_service.balance_micros(db, store_id=store_id) == -pricing.unit_price_micros(
            pricing.TIER_1
        )


def test_a_meter_debit_cannot_be_positive_or_unattributed(migrated_instance):
    """A debit is negative and names its version — both halves are CHECKs.

    **Counterfactual:** drop ``ck_credit_ledger_meter_debit_shape`` and a "debit" could be a
    refund hiding in the meter, or a charge no merchant could trace to a published page.
    """
    engine = migrated_instance.engine
    store_id, _pdp_id, version_id = _store_with_version(engine)
    with build_sessionmaker(engine)() as db:
        with pytest.raises(IntegrityError):
            db.add(
                CreditLedgerEntry(
                    store_id=store_id,
                    entry_micros=10_000,
                    kind="meter_debit",
                    version_id=version_id,
                )
            )
            db.commit()
    with build_sessionmaker(engine)() as db:
        with pytest.raises(IntegrityError):
            db.add(CreditLedgerEntry(store_id=store_id, entry_micros=-10_000, kind="meter_debit"))
            db.commit()


def test_caps_are_seeded_from_the_tier_and_are_never_zero(migrated_instance):
    """The row appears on first read, from the tier defaults; zero is refused twice over.

    **Counterfactual:** let :func:`spend_cap_for` return ``None`` when no row exists and the
    worker's cap check silently stops checking — a store that never opened settings would have no
    brake at all. And drop the ``> 0`` CHECK and a merchant could type ``0``, which is not "stop
    everything" but a cap that cannot be represented.
    """
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)
    with build_sessionmaker(engine)() as db:
        cap = credit_service.spend_cap_for(db, store_id=seeded.store_id)
        db.commit()
        assert cap.daily_micros == pricing.pricing_for(None).default_daily_cap_micros
        assert cap.monthly_micros > 0
        assert cap.caps_removed is False
        # Idempotent: a second read is the same row, not a second cap.
        assert credit_service.spend_cap_for(db, store_id=seeded.store_id).id == cap.id

    with build_sessionmaker(engine)() as db:
        with pytest.raises(credit_service.CapError):
            credit_service.set_spend_caps(db, store_id=seeded.store_id, daily_micros=0)
        db.rollback()
        with pytest.raises(credit_service.CapError):
            credit_service.set_spend_caps(
                db, store_id=seeded.store_id, daily_micros=100, monthly_micros=50
            )
        db.rollback()

    with build_sessionmaker(engine)() as db:
        with pytest.raises(IntegrityError):
            db.execute(
                text("UPDATE spend_cap SET daily_micros = 0 WHERE store_id = :s"),
                {"s": seeded.store_id},
            )
            db.commit()


def test_removing_the_caps_is_a_recorded_deliberate_act(migrated_instance):
    """``caps_removed`` with who and when — never a null cap, never a zero cap (spec 03 §5).

    **Counterfactual:** model removal as ``daily_micros = NULL`` and the CHECK stops you; model it
    as a huge number and the merchant is told they have a cap they do not. The flag says the true
    thing: this store's brake is off, and here is who took it off.
    """
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)
    with build_sessionmaker(engine)() as db:
        cap = credit_service.remove_spend_caps(db, store_id=seeded.store_id, user_id=seeded.user_id)
        db.commit()
        assert cap.caps_removed is True
        assert cap.removed_by == seeded.user_id
        assert cap.removed_at is not None
        assert cap.daily_micros > 0, "removal never nulls or zeroes the cap it recorded"

        spend = credit_service.store_spend(db, store_id=seeded.store_id)
        assert spend.headroom_micros is None
        assert spend.pages_affordable() is None, "no cap means no number to state, not a big one"

    # …and setting caps again gives the brake back, with the removal cleared.
    with build_sessionmaker(engine)() as db:
        cap = credit_service.set_spend_caps(
            db, store_id=seeded.store_id, daily_micros=1_000_000, user_id=seeded.user_id
        )
        db.commit()
        assert cap.caps_removed is False and cap.removed_at is None


def test_a_rebate_funds_the_ceiling_exactly_like_a_purchase(migrated_instance):
    """A ``rebate`` funds a window's ceiling exactly as a purchased credit does (issue #89).

    M7 unit 3 makes the rebate the *earned* half of funding: it is **not** netted out of "spent"
    (that would understate what the merchant published and could read negative when a credit
    outweighed a light month), it **raises the ceiling** in the window it lands, and it is gone from
    the ceiling the next window while remaining balance forever. This is the funding classification
    the issue rules — ``metered_spend`` counts ``meter_debit`` alone, and ``rebate`` joins
    ``purchase`` in :func:`funded_credit_micros`.

    **Counterfactual:** leave ``rebate`` in ``_SPEND_KINDS`` (the M6 netting) and the first two
    assertions flip — ``spent`` reads ``0`` and ``funded`` reads ``0`` — so the rebate no longer
    *funds* anything; move it to neither set and ``funded`` stays ``0`` and the headroom never
    rises, i.e. the earned credit buys the merchant no room against their cap.
    """
    engine = migrated_instance.engine
    store_id, pdp_id, version_id = _store_with_version(engine)
    unit = pricing.unit_price_micros(pricing.TIER_1)
    with build_sessionmaker(engine)() as db:
        credit_service.record_meter_debit(
            db,
            store_id=store_id,
            version_id=version_id,
            bulk_run_id=None,
            tier=pricing.TIER_1,
            pdp_id=pdp_id,
        )
        db.commit()
        start, _end = credit_service.day_window()
        assert credit_service.metered_spend_micros(db, store_id=store_id, since=start) == unit

    with build_sessionmaker(engine)() as db:
        # A monthly usage rebate, written the way the real awarder writes it: positive, kind
        # ``rebate``, carrying the month it was earned for in ``reference``.
        credit_service.record_rebate_credit(
            db,
            store_id=store_id,
            credit_micros=unit,
            reference="usage-rebate:2099-01",
            memo="a usage rebate",
        )
        db.commit()

        spend = credit_service.store_spend(db, store_id=store_id)
        # Spent is UNCHANGED — the rebate did not net the merchant's real published charge away.
        assert spend.daily.spent_micros == unit
        # The rebate funds the ceiling, exactly as a purchase would: same field, same effect.
        assert spend.daily.funded_micros == unit
        assert credit_service.rebate_credit_micros(db, store_id=store_id, since=start) == unit
        assert spend.daily.ceiling_micros == spend.daily.cap_micros + unit
        # The headroom the merchant can publish into rose by exactly the rebate.
        assert spend.daily.headroom_micros == spend.daily.cap_micros
        # And the balance records both movements — the debit and the earned credit net to zero.
        assert credit_service.balance_micros(db, store_id=store_id) == 0
        assert (
            db.scalar(
                select(func.count())
                .select_from(CreditLedgerEntry)
                .where(CreditLedgerEntry.store_id == store_id)
            )
            == 2
        )


def test_pre_bought_credit_funds_only_the_window_it_was_bought_in(migrated_instance):
    """A purchase lifts *its own* window's ceiling and no later one — ADR 0010's whole stated cost.

    The pre-buy door raises the ceiling to ``cap + funded`` so a merchant can pay past their own
    brake for the run in front of them. The thing that keeps that from being a permanent, unbounded
    removal of the brake is the window predicate in ``purchased_credit_micros``: credit bought
    today funds today's daily ceiling and this month's monthly ceiling, and **tomorrow the daily
    headroom is ``cap − spent`` again**.

    **Counterfactual (run):** delete the ``created_at >= since`` / ``< until`` predicates from
    ``purchased_credit_micros`` — i.e. make one pre-buy raise every future daily and monthly cap
    forever — and the three ``funded_micros == 0`` assertions below fail. Without this test that
    one-line change is invisible to the suite.
    """
    engine = migrated_instance.engine
    store_id, _pdp_id, version_id = _store_with_version(engine)
    unit = pricing.unit_price_micros(pricing.TIER_1)

    # Fixed anchors so "yesterday" can never wander into another month than "today".
    today = dt.datetime(2026, 3, 15, 12, 0, tzinfo=dt.UTC)
    tomorrow = today + dt.timedelta(days=1)

    with build_sessionmaker(engine)() as db:
        db.add_all(
            [
                # Bought today: funds today's daily window and March's monthly window.
                CreditLedgerEntry(
                    store_id=store_id,
                    entry_micros=5 * unit,
                    kind="purchase",
                    reference="evt_today",
                    created_at=today - dt.timedelta(hours=1),
                ),
                # Bought yesterday: same month, a different day.
                CreditLedgerEntry(
                    store_id=store_id,
                    entry_micros=7 * unit,
                    kind="purchase",
                    reference="evt_yesterday",
                    created_at=today - dt.timedelta(days=1),
                ),
                # Bought last month: neither window.
                CreditLedgerEntry(
                    store_id=store_id,
                    entry_micros=11 * unit,
                    kind="purchase",
                    reference="evt_last_month",
                    created_at=dt.datetime(2026, 2, 20, 9, 0, tzinfo=dt.UTC),
                ),
                # One page published tomorrow, so tomorrow's daily window has real spend in it.
                CreditLedgerEntry(
                    store_id=store_id,
                    entry_micros=-unit,
                    kind="meter_debit",
                    unit_price_micros=unit,
                    quantity=1,
                    version_id=version_id,
                    created_at=tomorrow - dt.timedelta(hours=2),
                ),
            ]
        )
        db.commit()

        day_start, day_end = credit_service.day_window(today)
        assert (
            credit_service.purchased_credit_micros(
                db, store_id=store_id, since=day_start, until=day_end
            )
            == 5 * unit
        ), "today's daily window is funded by today's purchase alone"

        month_start, month_end = credit_service.month_window(today)
        assert (
            credit_service.purchased_credit_micros(
                db, store_id=store_id, since=month_start, until=month_end
            )
            == 12 * unit
        ), "the monthly window is funded by March's two purchases, never February's"

        # Today: the ceiling is genuinely lifted, which is what the door sells.
        now_spend = credit_service.store_spend(db, store_id=store_id, now=today)
        assert now_spend.daily.funded_micros == 5 * unit
        assert now_spend.daily.ceiling_micros == now_spend.daily.cap_micros + 5 * unit
        assert now_spend.monthly.funded_micros == 12 * unit

        # Tomorrow: the daily brake is back at the merchant's own number, and the day's headroom
        # is cap − spent again. This is the sentence ADR 0010 and CapStatus both make.
        next_spend = credit_service.store_spend(db, store_id=store_id, now=tomorrow)
        assert next_spend.daily.funded_micros == 0, "a pre-buy does not fund a later day"
        assert next_spend.daily.ceiling_micros == next_spend.daily.cap_micros
        assert next_spend.daily.spent_micros == unit
        assert next_spend.daily.headroom_micros == next_spend.daily.cap_micros - unit

        # And a later month is funded by none of it, however much was bought before.
        later = dt.datetime(2026, 4, 2, 12, 0, tzinfo=dt.UTC)
        later_spend = credit_service.store_spend(db, store_id=store_id, now=later)
        assert later_spend.daily.funded_micros == 0
        assert later_spend.monthly.funded_micros == 0, "a pre-buy does not fund a later month"
        assert later_spend.monthly.headroom_micros == later_spend.monthly.cap_micros

        # The credit itself never expired — it is still balance, drawn down by every later debit.
        assert credit_service.balance_micros(db, store_id=store_id) == 23 * unit - unit
