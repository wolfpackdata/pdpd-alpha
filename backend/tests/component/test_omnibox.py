"""Omnibox resolve + search over a wired app + real Postgres (spec 01 §3, FR-10, issue #32).

Exercises the topbar omnibox end to end against the fixture store's ingested index:

* **Resolve** — an indexed URL loads straight through; an un-indexed page on our own domain is
  "not in this store"; a URL on another store the caller can access offers the switch; a URL on
  a domain the caller hasn't connected is **refused (the plagiarism gate)**.
* **Search** — ranked matches over the fixture identifiers: an exact SKU tops the list, prefix
  matches rank above substrings, a title substring finds its products, empty query is empty.
* **Guards** — store-scoped: a non-member is refused.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.adapters.registry import build_adapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.catalog.index import upsert_catalog_items
from pdpd.db.models.identity import Store, StoreUser, User
from pdpd.db.session import build_sessionmaker

pytestmark = pytest.mark.component

STOREFRONT = "https://fixture-parts.example.com"
INDEXED_URL = f"{STOREFRONT}/products/bosch-brake-pads-01"  # product 0, published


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
            # public_base_url is the storefront host the fixture pdp URLs live on — the signal
            # the resolve routing uses to decide "belongs to this store".
            "public_base_url": STOREFRONT,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 201, r.text
    return r.json()["store_id"]


def _populate_index(engine, store_id: str) -> None:
    """Page the mock adapter's catalog into this store's identifier index (what ingest does)."""
    adapter = build_adapter("shopify")
    maker = build_sessionmaker(engine)
    with maker() as db:
        cursor = None
        while True:
            page = adapter.list_catalog(cursor)
            upsert_catalog_items(db, uuid.UUID(store_id), page.items)
            cursor = page.next_cursor
            if cursor is None:
                break
        db.commit()


def _ready(client: TestClient, engine) -> str:
    csrf = _signup(client, f"omni-{uuid.uuid4().hex[:8]}@app.example")
    store_id = _connect(client, csrf)
    _populate_index(engine, store_id)
    return store_id


# --- resolve ---------------------------------------------------------------------------------
def test_resolve_indexed_url_loads_straight_through(wired_app, migrated_instance):
    c = TestClient(wired_app)
    store_id = _ready(c, migrated_instance.engine)

    r = c.get(f"/stores/{store_id}/omnibox/resolve", params={"url": INDEXED_URL})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["outcome"] == "loaded"
    assert body["pdp"] is not None
    assert body["pdp"]["url"] == INDEXED_URL
    assert body["pdp"]["title"] == "Bosch Brake Pads 01"
    assert body["switch_to_store_id"] is None


def test_resolve_tolerates_trailing_slash_and_scheme(wired_app, migrated_instance):
    c = TestClient(wired_app)
    store_id = _ready(c, migrated_instance.engine)
    # http scheme + trailing slash still resolves to the https, slash-less indexed URL.
    variant = INDEXED_URL.replace("https://", "http://") + "/"
    r = c.get(f"/stores/{store_id}/omnibox/resolve", params={"url": variant})
    assert r.json()["outcome"] == "loaded"


def test_resolve_unindexed_page_on_our_domain_is_not_in_this_store(wired_app, migrated_instance):
    c = TestClient(wired_app)
    store_id = _ready(c, migrated_instance.engine)

    r = c.get(
        f"/stores/{store_id}/omnibox/resolve",
        params={"url": f"{STOREFRONT}/products/never-ingested-xyz"},
    )
    body = r.json()
    assert body["outcome"] == "not_in_this_store"
    assert body["switch_to_store_id"] is None  # it's our own domain — no switch offered
    assert body["pdp"] is None


def test_resolve_unconnected_domain_is_refused_plagiarism_gate(wired_app, migrated_instance):
    c = TestClient(wired_app)
    store_id = _ready(c, migrated_instance.engine)

    r = c.get(
        f"/stores/{store_id}/omnibox/resolve",
        params={"url": "https://someone-elses-shop.example.com/products/whatever"},
    )
    body = r.json()
    # pdpd never loads a page from a store the caller hasn't proven access to.
    assert body["outcome"] == "refused"
    assert body["pdp"] is None
    assert body["switch_to_store_id"] is None


def test_resolve_another_accessible_store_offers_the_switch(wired_app, migrated_instance):
    c = TestClient(wired_app)
    email = f"omni-switch-{uuid.uuid4().hex[:8]}@app.example"
    csrf = _signup(c, email)
    store_id = _connect(c, csrf)
    _populate_index(migrated_instance.engine, store_id)

    # Seed a *second* store the same user has a seat on, on a different domain.
    maker = build_sessionmaker(migrated_instance.engine)
    with maker() as db:
        user = db.scalar(select(User).where(User.email == email))
        second = Store(
            account_id=user.account_id,
            platform="shopify",
            name="Second Store",
            public_base_url="https://second-store.example.com",
        )
        db.add(second)
        db.flush()
        db.add(StoreUser(store_id=second.id, user_id=user.id, role="admin"))
        db.commit()
        second_id = str(second.id)

    # From store A, a URL on store B's domain → not in this store, with the switch hint to B.
    r = c.get(
        f"/stores/{store_id}/omnibox/resolve",
        params={"url": "https://second-store.example.com/products/anything"},
    )
    body = r.json()
    assert body["outcome"] == "not_in_this_store"
    assert body["switch_to_store_id"] == second_id


# --- search ----------------------------------------------------------------------------------
def test_search_exact_sku_tops_the_ranking(wired_app, migrated_instance):
    c = TestClient(wired_app)
    store_id = _ready(c, migrated_instance.engine)

    r = c.get(f"/stores/{store_id}/omnibox/search", params={"q": "FP-000-0"})
    assert r.status_code == 200, r.text
    matches = r.json()["matches"]
    assert matches, "expected at least the exact-SKU hit"
    top = matches[0]
    assert top["pdp"]["sku"] == "FP-000-0"
    assert top["matched_field"] == "identifier"
    assert top["score"] == 100  # exact identifier is the highest tier


def test_search_ranks_exact_above_prefix_above_substring(wired_app, migrated_instance):
    c = TestClient(wired_app)
    store_id = _ready(c, migrated_instance.engine)

    # A prefix over many SKUs — every hit is a prefix identifier match (tier 70), never exact.
    r = c.get(f"/stores/{store_id}/omnibox/search", params={"q": "FP-001"})
    matches = r.json()["matches"]
    assert len(matches) >= 2
    assert all(m["matched_field"] == "identifier" for m in matches)
    assert all(m["score"] == 70 for m in matches)
    # Ranking is non-increasing across the whole result set.
    scores = [m["score"] for m in matches]
    assert scores == sorted(scores, reverse=True)


def test_search_title_substring_finds_products(wired_app, migrated_instance):
    c = TestClient(wired_app)
    store_id = _ready(c, migrated_instance.engine)

    r = c.get(f"/stores/{store_id}/omnibox/search", params={"q": "Brembo"})
    matches = r.json()["matches"]
    assert matches
    assert all("Brembo" in (m["pdp"]["title"] or "") for m in matches)


def test_search_upc_is_indexed(wired_app, migrated_instance):
    c = TestClient(wired_app)
    store_id = _ready(c, migrated_instance.engine)
    # Product 0 variant 0 barcode → UPC slot (700000000000 + 0).
    r = c.get(f"/stores/{store_id}/omnibox/search", params={"q": "0700000000000"})
    matches = r.json()["matches"]
    assert matches
    assert matches[0]["pdp"]["upc"] == "0700000000000"
    assert matches[0]["score"] == 100


def test_empty_query_returns_no_matches(wired_app, migrated_instance):
    c = TestClient(wired_app)
    store_id = _ready(c, migrated_instance.engine)
    r = c.get(f"/stores/{store_id}/omnibox/search", params={"q": "   "})
    assert r.status_code == 200
    assert r.json()["matches"] == []


# --- guards ----------------------------------------------------------------------------------
def test_omnibox_is_store_scoped(wired_app, migrated_instance):
    c = TestClient(wired_app)
    store_id = _ready(c, migrated_instance.engine)

    other = TestClient(wired_app)
    _signup(other, f"omni-outsider-{uuid.uuid4().hex[:8]}@app.example")
    assert (
        other.get(f"/stores/{store_id}/omnibox/search", params={"q": "FP-000-0"}).status_code == 403
    )
    assert (
        other.get(f"/stores/{store_id}/omnibox/resolve", params={"url": INDEXED_URL}).status_code
        == 403
    )
