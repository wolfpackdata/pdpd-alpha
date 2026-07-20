"""Context-memory CRUD, the cap, and the permission split (spec 01 §17, spec 03 §8, issue #32).

End-to-end over a wired app + real Postgres:

* **Admin store-level** — an admin sets/reads it; a **regular member cannot write** it (AI
  settings are admin-only), though they can read it.
* **Store-user-level** — any member edits **their own only**; two users on one store keep
  independent contexts; a non-blank layer raises the ``reminder`` flag.
* **The 2,000-char cap** — at cap is accepted; 2,001 chars is refused (422) at the API, and the
  column ``CHECK`` is the second line of defense.
* **Guards** — CSRF on writes; non-members refused.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.contexts import CONTEXT_CHAR_CAP, StoreContext
from pdpd.db.models.identity import StoreUser, User
from pdpd.db.session import build_sessionmaker

pytestmark = pytest.mark.component

ADMIN_TEXT = "Every PDP: part-number table first, then bullets, then media, then prose."
USER_TEXT = "Keep my tone concise and friendly."


# --- helpers ---------------------------------------------------------------------------------
def _signup(client: TestClient, email: str) -> str:
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return r.json()["csrf_token"]


def _connect(client: TestClient, csrf: str) -> str:
    r = client.post(
        "/connect/read",
        json={
            "platform": "shopify",
            "consenting_email": STORE_ACCOUNT_EMAIL,
            "granted_scopes": ["read_products"],
            "shop_domain": "fixture-parts.myshopify.com",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 201, r.text
    return r.json()["store_id"]


def _seat_regular(engine, store_id: str, email: str) -> None:
    maker = build_sessionmaker(engine)
    with maker() as db:
        uid = db.scalar(select(User.id).where(User.email == email))
        db.add(StoreUser(store_id=uuid.UUID(store_id), user_id=uid, role="regular"))
        db.commit()


# --- admin store-level context ---------------------------------------------------------------
def test_admin_sets_and_reads_store_context(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "ctx-admin@app.example")
    store_id = _connect(c, csrf)

    # Unset → blank, cap advertised.
    got = c.get(f"/stores/{store_id}/context/store").json()
    assert got["text"] == ""
    assert got["char_cap"] == CONTEXT_CHAR_CAP

    put = c.put(
        f"/stores/{store_id}/context/store",
        json={"text": ADMIN_TEXT},
        headers={"X-CSRF-Token": csrf},
    )
    assert put.status_code == 200, put.text
    assert put.json()["text"] == ADMIN_TEXT
    assert put.json()["updated_by"] is not None

    # Re-read persists; a re-save upserts (still one row).
    assert c.get(f"/stores/{store_id}/context/store").json()["text"] == ADMIN_TEXT
    c.put(
        f"/stores/{store_id}/context/store",
        json={"text": "Replaced."},
        headers={"X-CSRF-Token": csrf},
    )
    assert c.get(f"/stores/{store_id}/context/store").json()["text"] == "Replaced."


def test_regular_member_cannot_write_store_context_but_can_read(wired_app, migrated_instance):
    admin = TestClient(wired_app)
    admin_csrf = _signup(admin, "ctx-owner@app.example")
    store_id = _connect(admin, admin_csrf)
    admin.put(
        f"/stores/{store_id}/context/store",
        json={"text": ADMIN_TEXT},
        headers={"X-CSRF-Token": admin_csrf},
    )

    member = TestClient(wired_app)
    member_csrf = _signup(member, "ctx-regular@app.example")
    _seat_regular(migrated_instance.engine, store_id, "ctx-regular@app.example")

    # A regular member is refused the write (admin-only, summary 04 §5)...
    denied = member.put(
        f"/stores/{store_id}/context/store",
        json={"text": "I should not be able to set this."},
        headers={"X-CSRF-Token": member_csrf},
    )
    assert denied.status_code == 403
    # ...but can read it (the app shows the standing store instructions).
    assert member.get(f"/stores/{store_id}/context/store").json()["text"] == ADMIN_TEXT


# --- store-user-level context ----------------------------------------------------------------
def test_user_context_is_self_only_and_independent_per_user(wired_app, migrated_instance):
    admin = TestClient(wired_app)
    admin_csrf = _signup(admin, "ctx-u-admin@app.example")
    store_id = _connect(admin, admin_csrf)

    member = TestClient(wired_app)
    member_csrf = _signup(member, "ctx-u-regular@app.example")
    _seat_regular(migrated_instance.engine, store_id, "ctx-u-regular@app.example")

    # Each member writes their own; a regular member is allowed (the deliberate exception).
    admin.put(
        f"/stores/{store_id}/context/user",
        json={"text": "admin's own note"},
        headers={"X-CSRF-Token": admin_csrf},
    )
    m = member.put(
        f"/stores/{store_id}/context/user",
        json={"text": USER_TEXT},
        headers={"X-CSRF-Token": member_csrf},
    )
    assert m.status_code == 200, m.text
    assert m.json()["reminder"] is True  # non-blank drives the session reminder

    # The two layers are independent: each caller reads only their own.
    assert admin.get(f"/stores/{store_id}/context/user").json()["text"] == "admin's own note"
    assert member.get(f"/stores/{store_id}/context/user").json()["text"] == USER_TEXT


def test_blank_user_context_does_not_raise_the_reminder(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "ctx-blank@app.example")
    store_id = _connect(c, csrf)

    # Never set → reminder off.
    assert c.get(f"/stores/{store_id}/context/user").json()["reminder"] is False
    # Whitespace-only → still blank, reminder off.
    c.put(
        f"/stores/{store_id}/context/user",
        json={"text": "   "},
        headers={"X-CSRF-Token": csrf},
    )
    assert c.get(f"/stores/{store_id}/context/user").json()["reminder"] is False


# --- the cap ---------------------------------------------------------------------------------
def test_cap_accepts_at_limit_and_refuses_over(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "ctx-cap@app.example")
    store_id = _connect(c, csrf)

    at_cap = "x" * CONTEXT_CHAR_CAP
    ok = c.put(
        f"/stores/{store_id}/context/store",
        json={"text": at_cap},
        headers={"X-CSRF-Token": csrf},
    )
    assert ok.status_code == 200, ok.text
    assert len(ok.json()["text"]) == CONTEXT_CHAR_CAP

    over = c.put(
        f"/stores/{store_id}/context/store",
        json={"text": "x" * (CONTEXT_CHAR_CAP + 1)},
        headers={"X-CSRF-Token": csrf},
    )
    assert over.status_code == 422  # refused at the API

    # The user layer enforces the same cap.
    over_user = c.put(
        f"/stores/{store_id}/context/user",
        json={"text": "y" * (CONTEXT_CHAR_CAP + 1)},
        headers={"X-CSRF-Token": csrf},
    )
    assert over_user.status_code == 422


def test_column_check_is_the_second_line_of_defense(wired_app, migrated_instance):
    """The 2,000-char cap is enforced at the column too, not just the API (issue #32)."""
    import sqlalchemy as sa

    c = TestClient(wired_app)
    csrf = _signup(c, "ctx-dbcap@app.example")
    store_id = _connect(c, csrf)

    maker = build_sessionmaker(migrated_instance.engine)
    with maker() as db:
        db.add(StoreContext(store_id=uuid.UUID(store_id), text="z" * (CONTEXT_CHAR_CAP + 1)))
        with pytest.raises(sa.exc.IntegrityError):
            db.commit()


# --- guards ----------------------------------------------------------------------------------
def test_writes_require_csrf(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "ctx-csrf@app.example")
    store_id = _connect(c, csrf)
    assert c.put(f"/stores/{store_id}/context/store", json={"text": "x"}).status_code == 403
    assert c.put(f"/stores/{store_id}/context/user", json={"text": "x"}).status_code == 403


def test_context_is_store_scoped(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "ctx-scoped@app.example")
    store_id = _connect(c, csrf)

    other = TestClient(wired_app)
    _signup(other, "ctx-outsider@app.example")
    assert other.get(f"/stores/{store_id}/context/store").status_code == 403
    assert other.get(f"/stores/{store_id}/context/user").status_code == 403
