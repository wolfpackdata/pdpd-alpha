"""Component: tiers, seats and the entitlement boundary, over the real app (issue #87, spec 01 §19).

The four things the issue asks to be *proved* rather than claimed, each with its own test:

1. **A free store cannot reach a paid capability through the API** — driven with hand-rolled
   requests, never through a client that might be doing the refusing itself.
2. **A downgrade destroys no row** — version, metric and ledger rows are read out of the database
   before and after and compared column for column.
3. **Two stores on one account sit on different tiers at once**, and neither leaks the other's
   entitlement.
4. **A seat limit refuses with a reason a merchant can act on** — and refuses *before* writing,
   so nothing is ever accepted-then-dropped.

Plus the trial (once per account, expiring by date) and the free tier's unlimited editing.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.billing import pricing
from pdpd.billing.pricing import TIER_1, TIER_3
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.identity import Store, StoreUser, User
from pdpd.db.models.metrics import MetricsObservation
from pdpd.db.models.money import CreditLedgerEntry
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.entitlements import authority, catalog
from pdpd.stores import tracked_sku
from pdpd.workers import metrics as metrics_worker

pytestmark = pytest.mark.component

BODY = '<p class="prose">A honest description of a real part.</p>'
STYLESHEET = ".prose{color:#111;line-height:1.6}"


# --- helpers ----------------------------------------------------------------------------------
def _signup(wired_app, email: str) -> tuple[TestClient, str]:
    client = TestClient(wired_app)
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return client, r.json()["csrf_token"]


def _make_store(db, *, account_id, admin_id, name: str, tier: str) -> uuid.UUID:
    store = Store(account_id=account_id, platform="shopify", name=name, tier=tier)
    db.add(store)
    db.flush()
    db.add(StoreUser(store_id=store.id, user_id=admin_id, role="admin"))
    db.commit()
    return store.id


def _seed_pdp(engine, store_id: uuid.UUID) -> uuid.UUID:
    with build_sessionmaker(engine)() as db:
        pdp = Pdp(store_id=store_id, platform_product_id="prod-87", url="https://x.example/p/87")
        db.add(pdp)
        db.flush()
        db.add(
            PdpVersion(
                store_id=store_id,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": BODY}),
                fields={"description": BODY},
                kind="baseline",
                provenance="pdpd_push",
            )
        )
        db.commit()
        return pdp.id


@pytest.fixture
def account(wired_app, migrated_instance):
    """One account, one admin, two stores — **one free and one paid, at the same time**."""
    engine = migrated_instance.engine
    client, csrf = _signup(wired_app, "tiers-admin@example.com")
    with build_sessionmaker(engine)() as db:
        admin = db.scalar(select(User).where(User.email == "tiers-admin@example.com"))
        free_id = _make_store(
            db, account_id=admin.account_id, admin_id=admin.id, name="Free", tier=catalog.FREE
        )
        paid_id = _make_store(
            db, account_id=admin.account_id, admin_id=admin.id, name="Paid", tier=TIER_3
        )
        account_id = admin.account_id
        admin_id = admin.id
    return {
        "client": client,
        "csrf": csrf,
        "engine": engine,
        "free": str(free_id),
        "paid": str(paid_id),
        "account_id": account_id,
        "admin_id": admin_id,
    }


def _headers(account) -> dict:
    return {"X-CSRF-Token": account["csrf"]}


# --- 1. the paid capabilities are unreachable from a free store ---------------------------------
def test_a_free_store_cannot_reach_a_paid_capability_through_the_api(account):
    """The commercial boundary is **server-side**, on the request, not in the client.

    Every call below is hand-rolled: a real session, a real CSRF token, and a URL typed out rather
    than obtained from a UI that could have hidden it. Each is refused 403 with the same coded
    shape, from the same authority.

    **Counterfactual:** delete the ``require_capability`` dependency from any one of these routes
    and that route answers on its merits (201 / 409 / 404) instead of 403 — verified by removing it
    from ``publish`` and watching this test fail on the consent call.
    """
    c, free = account["client"], account["free"]
    pdp_id = _seed_pdp(account["engine"], uuid.UUID(free))

    calls = [
        (
            "post",
            f"/stores/{free}/publish/consent",
            {"consenting_email": STORE_ACCOUNT_EMAIL, "granted_scopes": ["write_products"]},
            catalog.PLATFORM_PUBLISH,
        ),
        ("post", f"/stores/{free}/publish/pdps/{pdp_id}", {}, catalog.PLATFORM_PUBLISH),
        (
            "post",
            f"/stores/{free}/bulk-runs",
            {"saved_bulk_action_id": str(uuid.uuid4())},
            catalog.BULK_RUN,
        ),
        (
            "post",
            f"/stores/{free}/bulk-runs/{uuid.uuid4()}/start",
            {},
            catalog.BULK_RUN,
        ),
        (
            "post",
            f"/stores/{free}/billing/credits/checkout",
            {"credit_micros": 10_000_000},
            catalog.CREDIT_PREBUY,
        ),
    ]
    for method, url, body, capability in calls:
        r = getattr(c, method)(url, json=body, headers=_headers(account))
        assert r.status_code == 403, f"{url} -> {r.status_code} {r.text}"
        detail = r.json()["detail"]
        assert detail["error"] == authority.CAPABILITY_NOT_ENTITLED, url
        assert detail["capability"] == capability, url
        assert detail["tier"] == catalog.FREE
        # A refusal that names no way out is a dead end (spec 01 §19).
        assert authority.REMEDY_UPGRADE_TIER in detail["remedies"]
        # D-023: codes on the wire, never a sentence for a merchant to read verbatim.
        assert all(" " not in str(v) for v in detail["remedies"])


def test_the_free_store_keeps_everything_that_is_its_own(account):
    """Free is not a locked account: the record, the metrics and the merchant's own work stay open.

    **Counterfactual:** move ``VERSION_HISTORY`` out of ``FREE_CAPABILITIES`` and the version read
    below starts failing — the point being that the boundary is drawn around *pdpd writing to a
    store*, not around the merchant's data.
    """
    c, free = account["client"], account["free"]
    pdp_id = _seed_pdp(account["engine"], uuid.UUID(free))

    assert c.get(f"/stores/{free}/pdps/{pdp_id}/versions").status_code == 200
    assert c.get(f"/stores/{free}/metrics").status_code == 200
    assert c.get(f"/stores/{free}/billing/usage").status_code == 200


def test_the_entitlements_payload_describes_the_store_and_decides_nothing(account):
    """The client renders from this; the server still refuses the request either way.

    **Counterfactual:** a client that ignores ``capabilities`` entirely is exactly the hand-rolled
    caller of the first test, and it is refused all the same. This test asserts the *payload*; that
    one asserts that the payload is not what does the stopping.
    """
    c = account["client"]
    free = c.get(f"/stores/{account['free']}/entitlements").json()
    paid = c.get(f"/stores/{account['paid']}/entitlements").json()

    assert free["tier"] == catalog.FREE and free["paid"] is False
    assert catalog.PLATFORM_PUBLISH not in free["capabilities"]
    assert free["seat_limit"] == 5 and free["store_limit"] == 1
    assert paid["tier"] == TIER_3 and paid["paid"] is True
    assert catalog.BULK_RUN in paid["capabilities"]
    # No ruled seat band exists on a paid tier, so the payload says *nothing* rather than a number
    # pdpd would have had to invent (the honesty rule).
    assert paid["seat_limit"] is None and paid["store_limit"] is None


# --- 3. two stores, one account, different tiers ------------------------------------------------
def test_two_stores_on_one_account_sit_on_different_tiers_and_neither_leaks(account):
    """The tier is on the **store** (spec 01 §19), so one account can hold both at once.

    The paid store's bulk route gets past the entitlement gate and refuses on its own merits (no
    such saved action → 404); the free store's never gets that far. The difference between 404 and
    403 here *is* the boundary.

    **Counterfactual:** move the tier read to the account (``account.tier``) and the two stores
    would answer identically — the paid store's 404 and the free store's 403 could not both happen.
    """
    c = account["client"]
    paid_run = c.post(
        f"/stores/{account['paid']}/bulk-runs",
        json={"saved_bulk_action_id": str(uuid.uuid4())},
        headers=_headers(account),
    )
    free_run = c.post(
        f"/stores/{account['free']}/bulk-runs",
        json={"saved_bulk_action_id": str(uuid.uuid4())},
        headers=_headers(account),
    )
    assert paid_run.status_code == 404, paid_run.text  # entitled; the action simply does not exist
    assert free_run.status_code == 403
    assert free_run.json()["detail"]["error"] == authority.CAPABILITY_NOT_ENTITLED

    # And the reverse direction: upgrading one store does not upgrade the other.
    with build_sessionmaker(account["engine"])() as db:
        assert db.get(Store, uuid.UUID(account["free"])).tier == catalog.FREE
        assert db.get(Store, uuid.UUID(account["paid"])).tier == TIER_3


# --- 4. the seat band ---------------------------------------------------------------------------
def _seat(account, store_id: str, email: str):
    return account["client"].post(
        f"/stores/{store_id}/team",
        json={"email": email, "role": "regular"},
        headers=_headers(account),
    )


def test_the_free_seat_limit_refuses_with_a_reason_and_drops_nothing(wired_app, account):
    """Free is **5 seats** (spec 01 §19). The sixth is refused, with the numbers and the remedies.

    The refusal is checked *before* the row is written, so the seat count after the refusal is
    still five — "never a silent drop" means nothing was written and then discarded either.

    **Counterfactual:** make ``assert_seat_available`` compare ``seats <= limit`` instead of
    ``seats < limit`` and the sixth seat is accepted — this test fails on the 201, and the seat
    count assertion fails behind it.
    """
    free = account["free"]
    # The admin already holds seat 1; add four more to reach the band.
    for n in range(2, 6):
        email = f"seat{n}@example.com"
        _signup(wired_app, email)
        assert _seat(account, free, email).status_code == 201, email

    _signup(wired_app, "seat6@example.com")
    r = _seat(account, free, "seat6@example.com")
    assert r.status_code == 403, r.text
    detail = r.json()["detail"]
    assert detail["error"] == authority.SEAT_LIMIT_REACHED
    assert detail["limit"] == 5 and detail["current"] == 5
    assert detail["tier"] == catalog.FREE
    assert set(detail["remedies"]) == {
        authority.REMEDY_UPGRADE_TIER,
        authority.REMEDY_REMOVE_A_SEAT,
    }

    roster = account["client"].get(f"/stores/{free}/team").json()
    assert roster["seat_count"] == 5
    assert "seat6@example.com" not in {s["email"] for s in roster["seats"]}


def test_a_paid_store_is_held_to_no_seat_band(wired_app, account):
    """pdpd was never told what a paid seat band is, so it enforces none rather than invent one.

    **Counterfactual:** give the paid tiers ``seat_limit = 5`` and the sixth seat below is refused —
    by a number that appears in no spec, which is exactly the invention the honesty rule forbids.
    """
    paid = account["paid"]
    for n in range(2, 8):
        email = f"paid-seat{n}@example.com"
        _signup(wired_app, email)
        assert _seat(account, paid, email).status_code == 201, email
    assert account["client"].get(f"/stores/{paid}/team").json()["seat_count"] == 7


def test_seating_someone_who_already_has_a_seat_consumes_no_band(wired_app, account):
    """Idempotent, and checked before the band — a full store does not refuse a no-op."""
    free = account["free"]
    _signup(wired_app, "already@example.com")
    first = _seat(account, free, "already@example.com")
    assert first.status_code == 201
    again = _seat(account, free, "already@example.com")
    assert again.status_code == 201
    assert account["client"].get(f"/stores/{free}/team").json()["seat_count"] == 2


# --- 2. a downgrade destroys no row -------------------------------------------------------------
def _row_dump(engine, store_id: uuid.UUID) -> dict[str, list[tuple]]:
    """Every version, metric and ledger row for a store, column for column, ordered.

    Read as raw tuples rather than ORM objects so the comparison is of *stored values* — a column
    quietly rewritten to an equal-looking value would still show up.
    """
    dump: dict[str, list[tuple]] = {}
    with build_sessionmaker(engine)() as db:
        for table in ("pdp_version", "metrics_observation", "credit_ledger"):
            rows = db.execute(
                text(f"SELECT * FROM {table} WHERE store_id = :sid ORDER BY id"),  # noqa: S608
                {"sid": store_id},
            ).fetchall()
            dump[table] = [tuple(str(v) for v in row) for row in rows]
    return dump


def test_a_downgrade_keeps_every_row_byte_for_byte_and_removes_the_abilities(account):
    """*"Downgrade keeps everything: the record stays, the abilities go"* — asserted on the rows.

    A paid store is given the three kinds of row a downgrade could plausibly be tempted to clean up
    — a version, a metric observation and ledger entries — and every one of them is read out of
    Postgres before and after the downgrade and compared value for value. What changes is the
    capability set.

    **Counterfactual:** add a single ``DELETE FROM credit_ledger WHERE store_id = …`` to
    :func:`pdpd.entitlements.authority.change_tier` and this fails on the ledger dump — verified by
    doing exactly that. (It also fails at the database, because the ledger's append-only trigger
    refuses the DELETE outright: see the test below.)
    """
    c, paid = account["client"], account["paid"]
    engine = account["engine"]
    pdp_id = _seed_pdp(engine, uuid.UUID(paid))
    sid = uuid.UUID(paid)
    with build_sessionmaker(engine)() as db:
        version_id = db.scalar(select(PdpVersion.id).where(PdpVersion.store_id == sid))
        db.add(
            MetricsObservation(
                store_id=sid,
                pdp_id=pdp_id,
                sku="X-87",
                window="30d",
                source_report_id="report-87",
                kpis={"revenue": "12.50"},
                supplied_kpis=["revenue"],
            )
        )
        db.add(
            CreditLedgerEntry(
                store_id=sid, entry_micros=10_000_000, kind="purchase", reference="evt_87"
            )
        )
        db.add(
            CreditLedgerEntry(
                store_id=sid,
                entry_micros=-5_000,
                kind="meter_debit",
                version_id=version_id,
                unit_price_micros=5_000,
                quantity=1,
            )
        )
        db.commit()

    before = _row_dump(engine, sid)
    assert before["pdp_version"] and before["metrics_observation"] and before["credit_ledger"]

    r = c.post(f"/stores/{paid}/tier", json={"tier": catalog.FREE}, headers=_headers(account))
    assert r.status_code == 200, r.text
    assert r.json()["tier"] == catalog.FREE
    assert catalog.PLATFORM_PUBLISH not in r.json()["capabilities"]

    after = _row_dump(engine, sid)
    assert after == before  # not one row, not one column, moved

    # The abilities really are gone — the same request that worked a moment ago is now refused.
    refused = c.post(
        f"/stores/{paid}/bulk-runs",
        json={"saved_bulk_action_id": str(uuid.uuid4())},
        headers=_headers(account),
    )
    assert refused.status_code == 403
    # ...and the history is still readable, which is the half that makes the promise worth making.
    assert c.get(f"/stores/{paid}/pdps/{pdp_id}/versions").status_code == 200


def test_the_record_could_not_be_deleted_by_a_downgrade_even_if_one_tried(account):
    """The promise is **structural** (ADR 0002), not a property of today's ``change_tier``.

    Version rows and ledger rows refuse ``DELETE`` at the database, so no future tier-change code —
    however well-meaning — can turn a downgrade into a data loss.

    **Counterfactual:** drop ``trg_pdp_version_no_delete`` (migration ``0001``) or
    ``credit_ledger_is_append_only`` (``0018``) and the DELETEs below succeed instead of raising.
    """
    engine, paid = account["engine"], uuid.UUID(account["paid"])
    _seed_pdp(engine, paid)
    with build_sessionmaker(engine)() as db:
        db.add(CreditLedgerEntry(store_id=paid, entry_micros=1_000, kind="adjustment"))
        db.commit()

    # Each table's own refusal wording, so the assertion proves *that* trigger fired rather than
    # matching any error at all.
    for table, refusal in (("pdp_version", "cannot be deleted"), ("credit_ledger", "append-only")):
        with build_sessionmaker(engine)() as db:
            with pytest.raises(Exception) as exc:  # noqa: PT011 - the driver's error type varies
                db.execute(
                    text(f"DELETE FROM {table} WHERE store_id = :sid"),  # noqa: S608
                    {"sid": paid},
                )
                db.commit()
            assert refusal in str(exc.value).lower(), (table, str(exc.value))
            db.rollback()


def test_an_unknown_tier_cannot_be_assigned(account):
    """The catalog is closed: a tier nobody ruled is a 422, not a store in an undefined state.

    **Counterfactual:** let ``change_tier`` accept any string and a store lands on ``"enterprise"``
    — which the authority then resolves to *free*, silently downgrading a merchant who was told
    they had been upgraded.
    """
    r = account["client"].post(
        f"/stores/{account['free']}/tier", json={"tier": "enterprise"}, headers=_headers(account)
    )
    assert r.status_code == 422
    assert r.json()["detail"]["error"] == authority.UNKNOWN_TIER
    assert set(r.json()["detail"]["known_tiers"]) == set(catalog.KNOWN_TIERS)


# --- the trial ----------------------------------------------------------------------------------
def test_the_trial_entitles_the_paid_surfaces_and_is_once_per_account_forever(account):
    """One trial per **account**, spent on whichever store the merchant chooses (spec 01 §19).

    **Counterfactual:** move ``trial_used`` to the store and the second call below succeeds on the
    other store — a merchant would get one trial per store, i.e. an unlimited supply.
    """
    c = account["client"]
    r = c.post(f"/stores/{account['free']}/tier/trial", headers=_headers(account))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["tier"] == catalog.TRIAL and body["paid"] is True
    assert catalog.BULK_RUN in body["capabilities"]
    assert body["trial_ends_at"] is not None and body["trial_available"] is False

    # The same account's *other* store cannot pull a second one.
    second = c.post(f"/stores/{account['paid']}/tier/trial", headers=_headers(account))
    assert second.status_code == 403
    assert second.json()["detail"]["error"] == authority.TRIAL_ALREADY_USED


def test_a_trial_that_ran_out_reads_as_free_without_a_sweep_running(account):
    """Expiry is a **read-time** fact: no job flips the row, so nothing can lag behind the clock.

    **Counterfactual:** drop the ``_trial_expired`` branch from ``resolve_tier`` and an expired
    trial keeps publishing forever — the store row still says ``trial``, and nothing else in pdpd
    would notice.
    """
    c, free = account["client"], account["free"]
    assert c.post(f"/stores/{free}/tier/trial", headers=_headers(account)).status_code == 201
    with build_sessionmaker(account["engine"])() as db:
        store = db.get(Store, uuid.UUID(free))
        store.trial_ends_at = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
        db.commit()

    view = c.get(f"/stores/{free}/entitlements").json()
    assert view["recorded_tier"] == catalog.TRIAL  # the row is untouched...
    assert view["tier"] == catalog.FREE  # ...and the answer is free
    assert catalog.BULK_RUN not in view["capabilities"]
    refused = c.post(
        f"/stores/{free}/bulk-runs",
        json={"saved_bulk_action_id": str(uuid.uuid4())},
        headers=_headers(account),
    )
    assert refused.status_code == 403


def _expire_the_trial(account, store_id: str) -> None:
    c = account["client"]
    assert c.post(f"/stores/{store_id}/tier/trial", headers=_headers(account)).status_code == 201
    with build_sessionmaker(account["engine"])() as db:
        db.get(Store, uuid.UUID(store_id)).trial_ends_at = dt.datetime.now(dt.UTC) - dt.timedelta(
            seconds=1
        )
        db.commit()


def test_an_expired_trial_is_priced_and_capped_as_free_too(account):
    """The money surface reads the **same** tier the gates read — there is only one answer.

    An expired trial refused at every gate but still charged tier-3's cheap unit price and given
    tier-3's $100 daily cap would be two tiers at once: pdpd's own two halves disagreeing about
    what the merchant is on. So :func:`pdpd.stores.credits.store_tier` resolves through the
    authority rather than reading ``store.tier``.

    **Counterfactual:** put ``select(Store.tier)`` back in ``credits.store_tier`` and this fails on
    the unit price — the expired trial keeps $0.005 and the $100 cap it no longer holds.
    """
    c, free = account["client"], account["free"]
    _expire_the_trial(account, free)

    usage = c.get(f"/stores/{free}/billing/usage")
    assert usage.status_code == 200, usage.text
    body = usage.json()
    assert body["tier"] == catalog.FREE
    # Free carries the dearest unit price and the smaller cap (planning 05 §3/§6); tier 3, which
    # the trial *was*, is $0.005 and $100.
    assert body["unit_price_micros"] == pricing.unit_price_micros(catalog.FREE)
    assert body["unit_price_micros"] != pricing.unit_price_micros(TIER_3)
    assert body["daily"]["cap_micros"] == pricing.pricing_for(catalog.FREE).default_daily_cap_micros


def test_an_expired_trial_gets_the_free_sale_window(account, monkeypatch):
    """R8's population lookback is a tier decision, so it resolves the tier like every other one.

    2 years on paid, 30 days otherwise. An expired trial keeping the 2-year window would quietly
    track a population the store is no longer entitled to.

    **Counterfactual:** pass ``store.tier`` raw (as the worker did) and the captured tier below is
    ``"trial"`` and the window is the paid one.
    """
    free = account["free"]
    _expire_the_trial(account, free)

    seen: list[str | None] = []
    real = tracked_sku.tier_sale_window

    def _capture(tier):
        seen.append(tier)
        return real(tier)

    monkeypatch.setattr(tracked_sku, "tier_sale_window", _capture)
    with build_sessionmaker(account["engine"])() as db:
        metrics_worker.refresh_population(db, store_id=uuid.UUID(free))
        db.commit()

    assert seen == [catalog.FREE]
    assert real(seen[0]) == tracked_sku.FREE_SALE_WINDOW


def test_a_trial_cannot_be_assigned_as_an_ordinary_tier(account):
    """There is one door into a trial, and it is the one that consumes the account's single trial.

    **Counterfactual:** allow ``change_tier(tier='trial')`` and a merchant reaches tier-3 abilities
    with no end date and no consumed trial — an unbounded free tier 3.
    """
    r = account["client"].post(
        f"/stores/{account['free']}/tier", json={"tier": catalog.TRIAL}, headers=_headers(account)
    )
    assert r.status_code == 422
    with build_sessionmaker(account["engine"])() as db:
        assert db.get(Store, uuid.UUID(account["free"])).tier == catalog.FREE


# --- the store band ------------------------------------------------------------------------------
def test_the_free_store_band_refuses_a_second_store_and_a_paid_one_lifts_it(
    wired_app, migrated_instance
):
    """Free is **1 store** (spec 01 §19), and the band is the account's most generous store.

    The first connect creates the store; the second is refused with the count and the remedy. Buying
    a tier on the store they have lifts the band, and the next connect succeeds — the satisfiable
    half of the refusal, demonstrated rather than described.

    **Counterfactual:** delete the ``assert_store_allowed`` call from
    :func:`pdpd.stores.connect.complete_read_connection` and the second connect returns 201, with a
    second free store on the account.
    """
    engine = migrated_instance.engine
    c, csrf = _signup(wired_app, "band@example.com")
    body = {
        "platform": "shopify",
        "consenting_email": STORE_ACCOUNT_EMAIL,
        "granted_scopes": ["read_products"],
        "shop_domain": "fixture-parts.myshopify.com",
    }
    first = c.post("/connect/read", json=body, headers={"X-CSRF-Token": csrf})
    assert first.status_code == 201, first.text
    store_id = first.json()["store_id"]

    second = c.post("/connect/read", json=body, headers={"X-CSRF-Token": csrf})
    assert second.status_code == 403, second.text
    detail = second.json()["detail"]
    assert detail["error"] == authority.STORE_LIMIT_REACHED
    assert detail["limit"] == 1 and detail["current"] == 1
    assert authority.REMEDY_UPGRADE_TIER in detail["remedies"]

    # A store born through the front door is born free — stated, not defaulted.
    with build_sessionmaker(engine)() as db:
        assert db.get(Store, uuid.UUID(store_id)).tier == catalog.FREE
        db.get(Store, uuid.UUID(store_id)).tier = TIER_1
        db.commit()

    third = c.post("/connect/read", json=body, headers={"X-CSRF-Token": csrf})
    assert third.status_code == 201, third.text


# --- unlimited editing on free --------------------------------------------------------------------
def test_editing_stays_unlimited_on_the_free_tier(wired_app, migrated_instance, account):
    """*"Free: … unlimited edits"* (spec 01 §19) — no counter, no throttle, no refusal.

    Eight consecutive NL turns on a free store, each applied. The assertion is not that eight is a
    magic number: it is that the turn count keeps climbing and no turn is ever refused, which is
    what "no limit exists" looks like from the outside.

    **Counterfactual:** add any per-tier edit ceiling to the catalog and wire it into the editor
    route, and this fails at that ceiling. Today there is no field to set — which is the design.
    """
    from pdpd.catalog import css as css_mod

    engine, free = account["engine"], account["free"]
    sid = uuid.UUID(free)
    pdp_id = _seed_pdp(engine, sid)
    with build_sessionmaker(engine)() as db:
        css_mod.ingest_uploaded_css(db, sid, migrated_instance.seams.blobs, [STYLESHEET])
        db.commit()

    c = account["client"]
    assert c.get(f"/stores/{free}/editor/pdps/{pdp_id}/load").status_code == 200
    for turn in range(1, 9):
        r = c.post(
            f"/stores/{free}/editor/pdps/{pdp_id}/turn",
            json={"prompt": f"tighten it, pass {turn}"},
            headers=_headers(account),
        )
        assert r.status_code == 200, f"turn {turn}: {r.status_code} {r.text}"
        complete = [
            line for line in r.text.splitlines() if line.startswith("data: ") and "status" in line
        ]
        assert complete, f"turn {turn} produced no completion"
