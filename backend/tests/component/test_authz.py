"""Store-scoped authorization end to end: membership, role, seats, CSRF (spec 06 §2, 08 §6)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.db.models.identity import Store, StoreUser, User

pytestmark = pytest.mark.component


def _signup(wired_app, email):
    """Sign a user up and return (client, user_id, csrf_token)."""
    c = TestClient(wired_app)
    r = c.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return c, r.json()["user_id"], r.json()["csrf_token"]


@pytest.fixture
def scenario(wired_app, db_session):
    """A store with an admin seat and a regular seat, plus a non-member — all logged in."""
    admin_c, admin_id, admin_csrf = _signup(wired_app, "admin@example.com")
    regular_c, regular_id, regular_csrf = _signup(wired_app, "regular@example.com")
    outsider_c, outsider_id, _ = _signup(wired_app, "outsider@example.com")

    admin_user = db_session.scalar(select(User).where(User.email == "admin@example.com"))
    store = Store(account_id=admin_user.account_id, platform="shopify", name="Test Store")
    db_session.add(store)
    db_session.flush()
    db_session.add(StoreUser(store_id=store.id, user_id=admin_user.id, role="admin"))
    db_session.add(StoreUser(store_id=store.id, user_id=regular_id, role="regular"))
    db_session.commit()

    return {
        "store_id": str(store.id),
        "admin": (admin_c, admin_csrf),
        "regular": (regular_c, regular_csrf),
        "outsider": (outsider_c, None),
        "regular_id": regular_id,
    }


def test_admin_reads_team_with_seat_count(scenario):
    c, _ = scenario["admin"]
    r = c.get(f"/stores/{scenario['store_id']}/team")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["seat_count"] == 2
    assert {s["role"] for s in body["seats"]} == {"admin", "regular"}


def test_regular_member_is_forbidden_from_admin_route(scenario):
    c, _ = scenario["regular"]
    assert c.get(f"/stores/{scenario['store_id']}/team").status_code == 403


def test_non_member_is_forbidden(scenario):
    c, _ = scenario["outsider"]
    assert c.get(f"/stores/{scenario['store_id']}/team").status_code == 403


def test_unauthenticated_is_401(wired_app, scenario):
    c = TestClient(wired_app)
    assert c.get(f"/stores/{scenario['store_id']}/team").status_code == 401


def test_role_change_requires_csrf(scenario):
    c, _ = scenario["admin"]
    store_id, regular_id = scenario["store_id"], scenario["regular_id"]
    # admin, but no CSRF header -> rejected
    r = c.post(f"/stores/{store_id}/team/{regular_id}/role", json={"role": "admin"})
    assert r.status_code == 403


def test_admin_can_change_a_role_with_csrf(scenario):
    c, csrf = scenario["admin"]
    store_id, regular_id = scenario["store_id"], scenario["regular_id"]
    r = c.post(
        f"/stores/{store_id}/team/{regular_id}/role",
        json={"role": "admin"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    assert r.json()["role"] == "admin"


def test_regular_cannot_change_a_role_even_with_csrf(scenario):
    c, csrf = scenario["regular"]
    store_id, regular_id = scenario["store_id"], scenario["regular_id"]
    r = c.post(
        f"/stores/{store_id}/team/{regular_id}/role",
        json={"role": "regular"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 403


def test_list_stores_switcher(scenario):
    admin_c, _ = scenario["admin"]
    r = admin_c.get("/account/stores")
    assert r.status_code == 200
    stores = r.json()
    assert len(stores) == 1
    assert stores[0]["name"] == "Test Store"
    assert stores[0]["role"] == "admin"


def test_list_stores_empty_for_seatless_user(scenario):
    outsider_c, _ = scenario["outsider"]
    assert outsider_c.get("/account/stores").json() == []


def test_invalid_role_value_is_422(scenario):
    c, csrf = scenario["admin"]
    store_id, regular_id = scenario["store_id"], scenario["regular_id"]
    r = c.post(
        f"/stores/{store_id}/team/{regular_id}/role",
        json={"role": "superuser"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 422
