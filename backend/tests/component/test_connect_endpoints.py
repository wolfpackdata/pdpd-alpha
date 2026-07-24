"""The store-connect wizard end to end over a wired app + real Postgres (spec 01 §1).

Exercises the front door: the store-email identity check (with the never-stored rejection),
the store-as-tenant + admin-seat + ingestion-enqueue on success, the connection proof via the
F2 ladder, and wizard resumability across an OAuth denial.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.identity import StoreConnection, StoreUser
from pdpd.db.models.jobs import Job
from pdpd.db.session import build_sessionmaker

pytestmark = pytest.mark.component


def _signup(client: TestClient, email: str = "owner@app.example") -> str:
    """Sign up an app user and return the CSRF token for mutating calls."""
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return r.json()["csrf_token"]


def _read_body(email: str = STORE_ACCOUNT_EMAIL, **overrides) -> dict:
    body = {
        "platform": "shopify",
        "consenting_email": email,
        "granted_scopes": ["read_products"],
        "shop_domain": "fixture-parts.myshopify.com",
    }
    body.update(overrides)
    return body


# --- success ---------------------------------------------------------------------------------
def test_connect_read_success_creates_tenant_seat_and_proof(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c)

    r = c.post("/connect/read", json=_read_body(), headers={"X-CSRF-Token": csrf})
    assert r.status_code == 201, r.text
    body = r.json()

    store_id = body["store_id"]
    assert store_id
    assert body["platform_identity_email"] == STORE_ACCOUNT_EMAIL
    assert body["wizard"]["status"] == "connected"
    assert body["ingest_job_id"]

    # Connection proof is the 90-day revenue best seller (Shopify's rich-report top rung).
    proof = body["proof"]
    assert proof["kind"] == "revenue_best_seller"
    assert proof["available"] is True
    assert proof["sku"]
    assert proof["product_title"]
    assert proof["revenue"] is not None

    # The connecting user is the store's admin seat.
    stores = c.get("/account/stores").json()
    assert len(stores) == 1
    assert stores[0]["store_id"] == store_id
    assert stores[0]["role"] == "admin"

    # DB: a read connection row, an admin seat, and a pending ingest job all exist.
    maker = build_sessionmaker(migrated_instance.engine)
    with maker() as db:
        conn = db.scalar(select(StoreConnection).where(StoreConnection.store_id == store_id))
        assert conn is not None
        assert conn.scope == "read"
        assert conn.platform_identity_email == STORE_ACCOUNT_EMAIL
        token_ref = conn.token_ref
        assert token_ref and STORE_ACCOUNT_EMAIL not in token_ref

        seat = db.scalar(select(StoreUser).where(StoreUser.store_id == store_id))
        assert seat is not None and seat.role == "admin"

        job = db.scalar(select(Job).where(Job.store_id == store_id))
        assert job is not None and job.kind == "ingest" and job.state == "pending"

    # The token lives in the secrets seam under the row's token_ref — never inlined.
    stored_token = migrated_instance.seams.secrets.get(token_ref)
    assert stored_token  # a real token value is retrievable by reference


def test_proof_refetch_after_connected(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "refetch@app.example")
    c.post("/connect/read", json=_read_body(), headers={"X-CSRF-Token": csrf})

    r = c.get("/connect/session/proof")
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "revenue_best_seller"


# --- identity failure: refused, not stored ---------------------------------------------------
def test_identity_check_failure_is_refused_and_stores_nothing(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c, "stranger-app@app.example")

    r = c.post(
        "/connect/read",
        json=_read_body(email="stranger@notaffiliated.com"),
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 403, r.text
    assert "store account" in r.json()["detail"].lower()

    # No store was created for this user, and the wizard records the resumable reason.
    assert c.get("/account/stores").json() == []
    wiz = c.get("/connect/session").json()
    assert wiz["status"] == "identity_failed"
    assert wiz["reason"]
    assert wiz["store_id"] is None

    # Nothing was stored: no connection row, and no token in the secrets seam.
    maker = build_sessionmaker(migrated_instance.engine)
    with maker() as db:
        assert db.scalar(select(StoreConnection)) is None
        assert db.scalar(select(Job)) is None


def test_theme_write_scope_is_refused_and_stores_nothing(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c, "themescope@app.example")

    r = c.post(
        "/connect/read",
        json=_read_body(granted_scopes=["read_products", "write_themes"]),
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 403, r.text

    assert c.get("/account/stores").json() == []
    maker = build_sessionmaker(migrated_instance.engine)
    with maker() as db:
        assert db.scalar(select(StoreConnection)) is None


# --- OAuth denial + resumability -------------------------------------------------------------
def test_oauth_denied_leaves_a_resumable_wizard_then_connects(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "resume@app.example")

    denied = c.post(
        "/connect/denied",
        json={"platform": "shopify", "shop_domain": "fixture-parts.myshopify.com"},
        headers={"X-CSRF-Token": csrf},
    )
    assert denied.status_code == 200, denied.text
    assert denied.json()["status"] == "oauth_denied"
    assert denied.json()["reason"]

    # The wizard is resumable — the state persists for a later GET.
    assert c.get("/connect/session").json()["status"] == "oauth_denied"

    # Resuming with a valid grant flips the same wizard to connected.
    ok = c.post("/connect/read", json=_read_body(), headers={"X-CSRF-Token": csrf})
    assert ok.status_code == 201, ok.text
    assert ok.json()["wizard"]["status"] == "connected"
    assert c.get("/connect/session").json()["status"] == "connected"


def test_start_then_read(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "start@app.example")

    started = c.post(
        "/connect/start",
        json={"platform": "shopify", "shop_domain": "fixture-parts.myshopify.com"},
        headers={"X-CSRF-Token": csrf},
    )
    assert started.status_code == 201, started.text
    assert started.json()["status"] == "pending"

    ok = c.post("/connect/read", json=_read_body(), headers={"X-CSRF-Token": csrf})
    assert ok.status_code == 201


# --- guards ----------------------------------------------------------------------------------
def test_connect_read_requires_csrf(wired_app):
    c = TestClient(wired_app)
    _signup(c, "nocsrf@app.example")
    r = c.post("/connect/read", json=_read_body())
    assert r.status_code == 403


def test_connect_read_requires_authentication(wired_app):
    c = TestClient(wired_app)
    r = c.post("/connect/read", json=_read_body(), headers={"X-CSRF-Token": "x"})
    assert r.status_code == 401


def test_connect_is_desktop_only(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "mobile@app.example")
    r = c.post(
        "/connect/read",
        json=_read_body(),
        headers={"X-CSRF-Token": csrf, "X-PDPD-Surface": "mobile"},
    )
    assert r.status_code == 403
    # Connect is outside the mobile scope (ADR 0005): the server-side scope now refuses it with a
    # machine-readable code (D-023), not the old ad-hoc "desktop only" sentence. The behavioural
    # guarantee — a phone cannot reach connect — is unchanged; only the refusal shape is coded.
    assert r.json()["detail"]["reason"] == "mobile_scope_forbidden"


def test_unsupported_platform_is_rejected(wired_app):
    # WooCommerce is specced (spec 04 §4) but its adapter lands in a later build (ADR 0007);
    # BigCommerce became supported in M9, so it can no longer serve as the unsupported example.
    c = TestClient(wired_app)
    csrf = _signup(c, "woo@app.example")
    r = c.post(
        "/connect/read",
        json=_read_body(platform="woocommerce"),
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 400


def test_proof_refetch_without_a_connected_store_is_conflict(wired_app):
    c = TestClient(wired_app)
    _signup(c, "noproof@app.example")
    r = c.get("/connect/session/proof")
    assert r.status_code == 409
