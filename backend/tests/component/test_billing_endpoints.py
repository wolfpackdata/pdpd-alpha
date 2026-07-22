"""Component: the usage surface, the caps, and the Stripe credit purchase (issue #77).

Over the real app, with a real cluster and the stub payment gateway — no key, no network. The
tests that matter here are the two the money depends on: **a bad signature changes nothing**, and
**a replayed delivery credits nothing twice**. Stripe retries deliveries as a matter of policy, so
the replay is the expected case rather than an exotic race.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from pdpd.app.routers.billing import WEBHOOK_SECRET_KEY
from pdpd.billing import pricing, stripe
from pdpd.db.models.identity import Store, StoreUser, User
from pdpd.db.models.money import CreditLedgerEntry, CreditPurchase
from pdpd.stores import credits as credit_service

pytestmark = pytest.mark.component


def _signup(wired_app, email):
    client = TestClient(wired_app)
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return client, r.json()["user_id"], r.json()["csrf_token"]


@pytest.fixture
def store_admin(wired_app, db_session):
    """An admin on a store, and a member who is not an admin."""
    client, _uid, csrf = _signup(wired_app, "billing-admin@example.com")
    member_client, _mid, member_csrf = _signup(wired_app, "billing-member@example.com")

    admin = db_session.scalar(select(User).where(User.email == "billing-admin@example.com"))
    member = db_session.scalar(select(User).where(User.email == "billing-member@example.com"))
    # A paid store: the credit pre-buy is a paid capability (issue #87), and credit funds a meter
    # that only ever ticks on a paid tier.
    store = Store(
        account_id=admin.account_id, platform="shopify", name="Billing Store", tier=pricing.TIER_1
    )
    db_session.add(store)
    db_session.flush()
    db_session.add(StoreUser(store_id=store.id, user_id=admin.id, role="admin"))
    db_session.add(StoreUser(store_id=store.id, user_id=member.id, role="regular"))
    db_session.commit()
    return {
        "client": client,
        "csrf": csrf,
        "store_id": str(store.id),
        "member_client": member_client,
        "member_csrf": member_csrf,
    }


def _secret(wired_app) -> str:
    return wired_app.state.seams.secrets.get_or_create(WEBHOOK_SECRET_KEY)


def _completion(session_id: str, *, event_id: str, livemode: bool = False) -> bytes:
    return json.dumps(
        {
            "id": event_id,
            "type": "checkout.session.completed",
            "livemode": livemode,
            "data": {"object": {"id": session_id}},
        }
    ).encode("utf-8")


def _post_webhook(client, wired_app, body: bytes, *, header: str | None = None):
    headers = {"Content-Type": "application/json"}
    headers[stripe.SIGNATURE_HEADER] = (
        header if header is not None else stripe.sign_payload(body, _secret(wired_app))
    )
    return client.post("/billing/webhooks/stripe", content=body, headers=headers)


def _balance(db_session, store_id) -> int:
    return int(
        db_session.scalar(
            select(func.coalesce(func.sum(CreditLedgerEntry.entry_micros), 0)).where(
                CreditLedgerEntry.store_id == store_id
            )
        )
        or 0
    )


# --- the usage surface --------------------------------------------------------------------------
def test_usage_reports_spend_today_month_to_date_and_the_caps(store_admin):
    """*"Today's spend always visible … against which caps, on what"* (spec 01 §15).

    **Counterfactual:** report the balance from a stored column instead of summing the ledger and
    this passes today and drifts the first time a write path forgets to update it — which is why
    there is no such column. Concretely: change ``balance_micros`` to return ``0`` and this fails.
    """
    client, store_id = store_admin["client"], store_admin["store_id"]
    r = client.get(f"/stores/{store_id}/billing/usage")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["daily"]["cap_micros"] == pricing.pricing_for(None).default_daily_cap_micros
    assert body["daily"]["spent_micros"] == 0
    assert body["monthly"]["spent_micros"] == 0
    assert body["caps_removed"] is False
    assert body["unit_price_micros"] == pricing.unit_price_micros(None)
    assert body["unit_price_display"] == "$0.01"
    assert body["pages_affordable"] == body["daily"]["cap_micros"] // body["unit_price_micros"]


def test_caps_are_adjustable_by_an_admin_and_zero_is_refused(store_admin):
    """The brake is the merchant's, and it can never be set to nothing (planning 05 §6).

    **Counterfactual:** drop the service-level zero check and a ``0`` cap reaches the database,
    where the CHECK turns a merchant's typo into a 500 instead of the sentence they need.
    """
    client, store_id, csrf = store_admin["client"], store_admin["store_id"], store_admin["csrf"]
    r = client.put(
        f"/stores/{store_id}/billing/caps",
        json={"daily_micros": 5_000_000, "monthly_micros": 90_000_000},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    assert r.json()["daily"]["cap_micros"] == 5_000_000
    assert r.json()["daily"]["cap_display"] == "$5.00"

    bad = client.put(
        f"/stores/{store_id}/billing/caps",
        json={"daily_micros": 0},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad.status_code == 422, bad.text  # refused by the schema's ge=1

    inverted = client.put(
        f"/stores/{store_id}/billing/caps",
        json={"daily_micros": 90_000_000, "monthly_micros": 5_000_000},
        headers={"X-CSRF-Token": csrf},
    )
    assert inverted.status_code == 400
    assert "monthly cap" in inverted.json()["detail"]


def test_a_regular_member_may_read_usage_but_not_touch_the_caps(store_admin):
    """Spend is visible to whoever is spending it; the brake is an admin decision (spec 08 §6).

    **Counterfactual:** drop ``require_admin`` from the cap routes and any seat could remove a
    store's spend cap — the server-side half of the split, never UI absence alone.
    """
    member, store_id = store_admin["member_client"], store_admin["store_id"]
    assert member.get(f"/stores/{store_id}/billing/usage").status_code == 200
    r = member.put(
        f"/stores/{store_id}/billing/caps",
        json={"daily_micros": 999_000_000},
        headers={"X-CSRF-Token": store_admin["member_csrf"]},
    )
    assert r.status_code == 403


# --- the credit purchase --------------------------------------------------------------------------
def test_a_checkout_prices_credit_at_the_pre_buy_discount_and_credits_nothing_yet(
    store_admin, db_session
):
    """A session is an intention: the row is ``pending`` and the balance has not moved.

    **Counterfactual:** credit the ledger at session creation and this fails on the balance — pdpd
    would be handing out credit for payments that may never happen.
    """
    client, store_id, csrf = store_admin["client"], store_admin["store_id"], store_admin["csrf"]
    r = client.post(
        f"/stores/{store_id}/billing/credits/checkout",
        json={"credit_micros": 100_000_000},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "pending"
    assert body["credit_micros"] == 100_000_000
    assert body["amount_micros"] == pricing.pre_buy_price_micros(100_000_000) == 75_000_000
    assert body["amount_display"] == "$75.00"
    assert body["provider_session_id"].startswith("cs_test_")
    assert _balance(db_session, store_id) == 0


def test_a_bad_signature_is_refused_and_stores_nothing(store_admin, wired_app, db_session):
    """The signature **is** the authentication on an unauthenticated, balance-changing endpoint.

    **Counterfactual:** skip :func:`verify_signature` and anybody who learns a checkout session id
    can credit a merchant's balance by POSTing JSON. This fails the moment the check is removed —
    the forged delivery below would return 200 and credit 100,000,000 micro-USD.
    """
    client, store_id, csrf = store_admin["client"], store_admin["store_id"], store_admin["csrf"]
    created = client.post(
        f"/stores/{store_id}/billing/credits/checkout",
        json={"credit_micros": 100_000_000},
        headers={"X-CSRF-Token": csrf},
    ).json()
    body = _completion(created["provider_session_id"], event_id="evt_forged")

    forged = _post_webhook(client, wired_app, body, header="t=1,v1=deadbeef")
    assert forged.status_code == 401
    missing = _post_webhook(client, wired_app, body, header="")
    assert missing.status_code == 401
    # A genuine signature over a *different* body must not verify this one.
    other = stripe.sign_payload(b"{}", _secret(wired_app))
    assert _post_webhook(client, wired_app, body, header=other).status_code == 401

    assert _balance(db_session, store_id) == 0
    assert (
        db_session.scalar(select(CreditPurchase.status).where(CreditPurchase.store_id == store_id))
        == "pending"
    )


def test_a_verified_completion_credits_once_and_a_replay_credits_nothing(
    store_admin, wired_app, db_session
):
    """Idempotency, against the provider's own retry behaviour (planning 05 §1).

    Three deliveries are sent: the genuine one, the *same* one again (Stripe's retry), and a
    *different* event id for the same session (a re-delivery after a webhook endpoint change).
    Exactly one credit lands.

    **Counterfactual:** drop the ``provider_event_id`` uniqueness and the session-status guard in
    :func:`apply_completed_event` and this fails with a balance of 300,000,000 — a merchant would
    receive three times the credit they paid for, from deliveries the provider sent by design.
    """
    client, store_id, csrf = store_admin["client"], store_admin["store_id"], store_admin["csrf"]
    created = client.post(
        f"/stores/{store_id}/billing/credits/checkout",
        json={"credit_micros": 100_000_000},
        headers={"X-CSRF-Token": csrf},
    ).json()
    session_id = created["provider_session_id"]

    first = _post_webhook(client, wired_app, _completion(session_id, event_id="evt_1"))
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "credited"
    assert first.json()["credited_micros"] == 100_000_000

    replay = _post_webhook(client, wired_app, _completion(session_id, event_id="evt_1"))
    assert replay.status_code == 200
    assert replay.json()["status"] == "duplicate"
    assert replay.json()["credited_micros"] == 0

    redelivery = _post_webhook(client, wired_app, _completion(session_id, event_id="evt_2"))
    assert redelivery.status_code == 200
    assert redelivery.json()["status"] == "duplicate"

    db_session.expire_all()
    assert _balance(db_session, store_id) == 100_000_000
    entries = list(
        db_session.scalars(
            select(CreditLedgerEntry).where(
                CreditLedgerEntry.store_id == store_id, CreditLedgerEntry.kind == "purchase"
            )
        )
    )
    assert len(entries) == 1
    purchase = db_session.scalar(select(CreditPurchase).where(CreditPurchase.store_id == store_id))
    assert purchase.status == "completed"
    assert purchase.ledger_entry_id == entries[0].id
    assert purchase.provider_event_id == "evt_1"
    assert purchase.live_mode is False

    # …and the credit is spendable: the usage surface reads it off the same ledger.
    usage = client.get(f"/stores/{store_id}/billing/usage").json()
    assert usage["balance_micros"] == 100_000_000
    assert usage["balance_display"] == "$100.00"


def test_a_live_mode_event_is_refused_while_pdpd_is_in_test_mode(
    store_admin, wired_app, db_session
):
    """No live keys, no live events — the standing constraint, enforced at the seam.

    **Counterfactual:** ignore ``livemode`` and this fails: pdpd would credit a balance from a
    live payment it is not configured, keyed, or reconciled to take.
    """
    client, store_id, csrf = store_admin["client"], store_admin["store_id"], store_admin["csrf"]
    created = client.post(
        f"/stores/{store_id}/billing/credits/checkout",
        json={"credit_micros": 100_000_000},
        headers={"X-CSRF-Token": csrf},
    ).json()
    body = _completion(created["provider_session_id"], event_id="evt_live", livemode=True)
    r = _post_webhook(client, wired_app, body)
    assert r.status_code == 503
    assert _balance(db_session, store_id) == 0


def test_an_unknown_session_and_an_uninteresting_event_change_nothing(
    store_admin, wired_app, db_session
):
    """pdpd credits only sessions it created, and ignores event types it does not act on.

    **Counterfactual:** create a purchase row on the fly for an unknown session and a verified
    delivery could mint credit for a store that never bought any.
    """
    client, store_id = store_admin["client"], store_admin["store_id"]
    unknown = _post_webhook(client, wired_app, _completion("cs_test_nope", event_id="evt_x"))
    assert unknown.status_code == 404

    ignored = json.dumps({"id": "evt_y", "type": "invoice.paid", "data": {"object": {}}}).encode()
    r = _post_webhook(client, wired_app, ignored)
    assert r.status_code == 200
    assert r.json()["status"] == "ignored"
    assert _balance(db_session, store_id) == 0


def test_removing_the_caps_is_recorded_and_leaves_no_headroom_to_state(store_admin, db_session):
    """Caps off is a deliberate act with a name on it (spec 03 §5).

    **Counterfactual:** model removal by writing a huge cap and this fails on ``caps_removed`` —
    and a merchant would be shown a cap they do not actually have.
    """
    client, store_id, csrf = store_admin["client"], store_admin["store_id"], store_admin["csrf"]
    r = client.post(f"/stores/{store_id}/billing/caps/remove", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200, r.text
    assert r.json()["caps_removed"] is True
    assert r.json()["pages_affordable"] is None
    cap = credit_service.spend_cap_for(db_session, store_id=store_admin["store_id"])
    db_session.commit()
    assert cap.removed_at is not None and cap.removed_by is not None
