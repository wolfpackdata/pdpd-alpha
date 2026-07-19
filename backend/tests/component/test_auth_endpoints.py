"""Auth endpoints end to end over a wired app + real Postgres (spec 06 §1)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from pdpd.auth.dependencies import CSRF_COOKIE, SESSION_COOKIE

pytestmark = pytest.mark.component


def _client(wired_app) -> TestClient:
    return TestClient(wired_app)


# --- signup (desktop-only) --------------------------------------------------------------
def test_signup_desktop_creates_session(wired_app):
    c = _client(wired_app)
    r = c.post("/auth/signup", json={"email": "new@example.com", "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["email"] == "new@example.com"
    assert body["csrf_token"]
    assert SESSION_COOKIE in c.cookies
    assert CSRF_COOKIE in c.cookies


def test_signup_is_rejected_on_the_mobile_surface(wired_app):
    c = _client(wired_app)
    r = c.post(
        "/auth/signup",
        json={"email": "m@example.com", "password": "hunter2pw"},
        headers={"X-PDPD-Surface": "mobile"},
    )
    assert r.status_code == 403
    assert SESSION_COOKIE not in c.cookies


def test_duplicate_signup_conflicts(wired_app):
    c = _client(wired_app)
    c.post("/auth/signup", json={"email": "dup@example.com", "password": "hunter2pw"})
    c2 = _client(wired_app)
    r = c2.post("/auth/signup", json={"email": "dup@example.com", "password": "otherpw12"})
    assert r.status_code == 409


# --- login ------------------------------------------------------------------------------
def test_login_after_signup(wired_app):
    signup = _client(wired_app)
    signup.post("/auth/signup", json={"email": "log@example.com", "password": "hunter2pw"})

    c = _client(wired_app)
    r = c.post("/auth/login", json={"email": "log@example.com", "password": "hunter2pw"})
    assert r.status_code == 200, r.text
    assert SESSION_COOKIE in c.cookies


def test_login_wrong_password_is_401_generic(wired_app):
    signup = _client(wired_app)
    signup.post("/auth/signup", json={"email": "wp@example.com", "password": "hunter2pw"})

    c = _client(wired_app)
    r = c.post("/auth/login", json={"email": "wp@example.com", "password": "wrongpass1"})
    assert r.status_code == 401
    assert "invalid email or password" in r.json()["detail"]


def test_login_unknown_email_is_401(wired_app):
    c = _client(wired_app)
    r = c.post("/auth/login", json={"email": "ghost@example.com", "password": "whatever12"})
    assert r.status_code == 401


def test_lockout_after_repeated_failures(wired_app):
    # default threshold is 5 failures inside the window
    signup = _client(wired_app)
    signup.post("/auth/signup", json={"email": "lock@example.com", "password": "hunter2pw"})

    c = _client(wired_app)
    for _ in range(5):
        r = c.post("/auth/login", json={"email": "lock@example.com", "password": "badpassword"})
        assert r.status_code == 401
    # now locked — even the *correct* password is refused with 429
    r = c.post("/auth/login", json={"email": "lock@example.com", "password": "hunter2pw"})
    assert r.status_code == 429


# --- current session --------------------------------------------------------------------
def test_current_session_requires_a_cookie(wired_app):
    c = _client(wired_app)
    assert c.get("/auth/session").status_code == 401


def test_current_session_returns_identity(wired_app):
    c = _client(wired_app)
    c.post("/auth/signup", json={"email": "who@example.com", "password": "hunter2pw"})
    r = c.get("/auth/session")
    assert r.status_code == 200
    assert r.json()["email"] == "who@example.com"
    assert r.json()["scope"] == "desktop"


# --- logout (CSRF-protected) ------------------------------------------------------------
def test_logout_requires_csrf(wired_app):
    c = _client(wired_app)
    c.post("/auth/signup", json={"email": "out@example.com", "password": "hunter2pw"})
    # no CSRF header -> rejected
    assert c.post("/auth/logout").status_code == 403


def test_logout_revokes_the_session(wired_app):
    c = _client(wired_app)
    signup = c.post("/auth/signup", json={"email": "bye@example.com", "password": "hunter2pw"})
    csrf = signup.json()["csrf_token"]
    r = c.post("/auth/logout", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 204
    # the (revoked) session no longer authenticates
    assert c.get("/auth/session").status_code == 401


# --- OIDC stub round-trip ---------------------------------------------------------------
def test_oidc_stub_round_trip_logs_in(wired_app):
    c = _client(wired_app)
    start = c.get("/auth/oidc/google/start")
    assert start.status_code == 200
    state = start.json()["state"]
    assert "state=" in start.json()["authorization_url"]

    cb = c.get(
        "/auth/oidc/google/callback",
        params={"code": "oidcuser@example.com", "state": state},
    )
    assert cb.status_code == 200, cb.text
    assert cb.json()["email"] == "oidcuser@example.com"
    # a session cookie is now set — the caller is logged in
    assert SESSION_COOKIE in c.cookies
    assert c.get("/auth/session").json()["email"] == "oidcuser@example.com"


def test_oidc_callback_rejects_bad_state(wired_app):
    c = _client(wired_app)
    c.get("/auth/oidc/google/start")
    r = c.get(
        "/auth/oidc/google/callback",
        params={"code": "x@example.com", "state": "forged-state"},
    )
    assert r.status_code == 400


def test_oidc_same_identity_reuses_the_user(wired_app):
    c1 = _client(wired_app)
    s1 = c1.get("/auth/oidc/google/start").json()["state"]
    u1 = c1.get(
        "/auth/oidc/google/callback", params={"code": "same@example.com", "state": s1}
    ).json()["user_id"]

    c2 = _client(wired_app)
    s2 = c2.get("/auth/oidc/google/start").json()["state"]
    u2 = c2.get(
        "/auth/oidc/google/callback", params={"code": "same@example.com", "state": s2}
    ).json()["user_id"]
    assert u1 == u2  # deterministic subject -> one account
