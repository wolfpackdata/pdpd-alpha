"""Field-mapping CRUD + the no-defaults contract, end to end over a wired app + real Postgres.

Exercises the onboarding mapping surface the wizard drives (spec 01 §1/§8, spec 03 §2):

* **No default, ever.** A freshly connected store has zero mappings; discovery *offers*
  candidates but creates none; an unmapped field is invisible to the read resolver.
* **Title is required.** ``can_finish`` is false until ``title_readonly`` is mapped, true after.
* **CRUD is one-row-per-field.** A re-map updates in place (no duplicate); a delete unmaps.
* **Guards.** Mutations need the admin seat and the CSRF token; unknown fields and empty
  addresses are rejected; a non-member is refused; mappings are store-scoped.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.catalog import FieldMapping
from pdpd.db.models.identity import StoreUser
from pdpd.db.session import build_sessionmaker
from pdpd.stores import mapping as mapping_service

pytestmark = pytest.mark.component


# --- helpers ---------------------------------------------------------------------------------
def _signup(client: TestClient, email: str) -> str:
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return r.json()["csrf_token"]


def _connect(client: TestClient, csrf: str) -> str:
    """Connect the fixture store as the signed-in admin; return the new store id."""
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


def _map(client: TestClient, store_id: str, field: str, address: str, csrf: str):
    return client.put(
        f"/stores/{store_id}/field-mappings/{field}",
        json={"platform_address": address},
        headers={"X-CSRF-Token": csrf},
    )


# --- no defaults, ever -----------------------------------------------------------------------
def test_freshly_connected_store_has_no_mappings(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "nodefaults@app.example")
    store_id = _connect(c, csrf)

    r = c.get(f"/stores/{store_id}/field-mappings")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mappings"] == []  # nothing is mapped by default (R7 Q15)
    assert body["title_mapped"] is False
    assert body["can_finish"] is False
    # The slot catalog is the shape of the picker: title (required, read-only) + writable set.
    keys = {s["key"] for s in body["slots"]}
    assert keys == mapping_service.VALID_FIELDS
    title_slot = next(s for s in body["slots"] if s["key"] == "title_readonly")
    assert title_slot["required"] is True and title_slot["writable"] is False


def test_discovery_offers_metafields_but_maps_nothing(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "discovery@app.example")
    store_id = _connect(c, csrf)

    r = c.get(f"/stores/{store_id}/field-mappings/discovery")
    assert r.status_code == 200, r.text
    body = r.json()
    addresses = {cand["address"] for cand in body["candidates"]}
    # The fixture store's discovered metafields are offered as candidates (ADR 0003).
    assert "specs.material" in addresses
    assert "custom.long_description" in addresses
    assert all(cand["source"] == "metafield" for cand in body["candidates"])

    # Discovery created nothing — the store is still unmapped.
    assert c.get(f"/stores/{store_id}/field-mappings").json()["mappings"] == []


# --- Title is required -----------------------------------------------------------------------
def test_title_mapping_is_required_to_finish(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "title@app.example")
    store_id = _connect(c, csrf)

    # Mapping a writable field does not satisfy the required-Title gate.
    assert _map(c, store_id, "description", "descriptionHtml", csrf).status_code == 200
    assert c.get(f"/stores/{store_id}/field-mappings").json()["can_finish"] is False

    # Mapping the title (read-only by construction) flips the gate.
    done = _map(c, store_id, "title_readonly", "title", csrf)
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["title_mapped"] is True
    assert body["can_finish"] is True


# --- CRUD: one row per field -----------------------------------------------------------------
def test_remap_updates_in_place_and_delete_unmaps(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c, "crud@app.example")
    store_id = _connect(c, csrf)

    assert _map(c, store_id, "description", "descriptionHtml", csrf).status_code == 200
    # Re-mapping the same field updates the address — never a second row.
    updated = _map(c, store_id, "description", "custom.long_description", csrf)
    assert updated.status_code == 200
    desc = next(m for m in updated.json()["mappings"] if m["pdp_field"] == "description")
    assert desc["platform_address"] == "custom.long_description"

    maker = build_sessionmaker(migrated_instance.engine)
    with maker() as db:
        count = db.scalar(
            select(func.count())
            .select_from(FieldMapping)
            .where(FieldMapping.pdp_field == "description")
        )
        assert count == 1  # unique per (store, field) — the update did not duplicate

    # Delete unmaps it entirely.
    removed = c.delete(
        f"/stores/{store_id}/field-mappings/description", headers={"X-CSRF-Token": csrf}
    )
    assert removed.status_code == 200
    assert removed.json()["mappings"] == []


# --- no-default invisibility (the read resolver) ---------------------------------------------
def test_unmapped_field_is_invisible_to_the_read_resolver(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c, "invisible@app.example")
    store_id = _connect(c, csrf)
    _map(c, store_id, "description", "descriptionHtml", csrf)

    import uuid

    maker = build_sessionmaker(migrated_instance.engine)
    with maker() as db:
        effective = mapping_service.effective_mappings(db, uuid.UUID(store_id))
    # Only the mapped field resolves; everything unmapped is absent — not a default, not a guess.
    assert effective == {"description": "descriptionHtml"}
    assert "bullets" not in effective
    assert "title_readonly" not in effective
    assert "tags" not in effective


# --- guards ----------------------------------------------------------------------------------
def test_mapping_requires_csrf(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "nocsrf-map@app.example")
    store_id = _connect(c, csrf)
    r = c.put(
        f"/stores/{store_id}/field-mappings/description",
        json={"platform_address": "descriptionHtml"},
    )
    assert r.status_code == 403


def test_unknown_field_is_rejected(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "unknownfield@app.example")
    store_id = _connect(c, csrf)
    r = _map(c, store_id, "not_a_field", "whatever", csrf)
    assert r.status_code == 422


def test_empty_address_is_rejected(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "emptyaddr@app.example")
    store_id = _connect(c, csrf)
    r = _map(c, store_id, "description", "   ", csrf)
    assert r.status_code == 422


def test_non_admin_member_cannot_map(wired_app, migrated_instance):
    admin = TestClient(wired_app)
    admin_csrf = _signup(admin, "owner-map@app.example")
    store_id = _connect(admin, admin_csrf)

    # A second user, seated as a *regular* member of the same store.
    import uuid

    from pdpd.db.models.identity import User

    member = TestClient(wired_app)
    member_csrf = _signup(member, "regular-map@app.example")
    maker = build_sessionmaker(migrated_instance.engine)
    with maker() as db:
        uid = db.scalar(select(User.id).where(User.email == "regular-map@app.example"))
        db.add(StoreUser(store_id=uuid.UUID(store_id), user_id=uid, role="regular"))
        db.commit()

    r = _map(member, store_id, "description", "descriptionHtml", member_csrf)
    assert r.status_code == 403  # admin role required for a store-configuration write

    # A regular member can still *read* the mapping surface.
    assert member.get(f"/stores/{store_id}/field-mappings").status_code == 200


def test_mappings_are_store_scoped(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "scoped@app.example")
    store_id = _connect(c, csrf)

    # A different user's non-member access to this store's mappings is refused.
    other = TestClient(wired_app)
    _signup(other, "outsider-map@app.example")
    assert other.get(f"/stores/{store_id}/field-mappings").status_code == 403
    r = other.put(
        f"/stores/{store_id}/field-mappings/description",
        json={"platform_address": "descriptionHtml"},
        headers={"X-CSRF-Token": "x"},
    )
    assert r.status_code in (401, 403)  # not a member (and CSRF would also block)
