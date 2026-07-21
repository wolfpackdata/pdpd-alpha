"""Component: the Version Manager's list — only products pdpd has changed (issue #57).

Spec 01 §10 rules the membership test, and it is a claim about the *version store*, not the
catalog: a page belongs on this list because pdpd published something to it. These tests hold
that line from both sides — an ingested page pdpd only read never appears, and a page whose only
change was a *revert* still does, because a revert is a publish that appended a version.

Driven over real HTTP against a real cluster, including the tenancy boundary: one store's list
can never carry another store's page.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient
from seed import seed_connected_store
from sqlalchemy import select

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.identity import User
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash

pytestmark = pytest.mark.component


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


def _add_pdp(db, store_id: uuid.UUID, *, sku: str, title: str) -> Pdp:
    pdp = Pdp(
        store_id=store_id,
        platform_product_id=f"gid://shopify/Product/{sku}",
        sku=sku,
        title=title,
        url=f"https://fixture-parts.example.com/products/{sku.lower()}",
    )
    db.add(pdp)
    db.flush()
    return pdp


def _add_version(
    db,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    body: str,
    kind: str,
    provenance: str = "pdpd_push",
    live_from: dt.datetime,
    live_until: dt.datetime | None,
    user_id: uuid.UUID | None = None,
) -> PdpVersion:
    version = PdpVersion(
        store_id=store_id,
        pdp_id=pdp_id,
        content_hash=content_hash({"description": body}),
        fields={"description": body},
        kind=kind,
        provenance=provenance,
        live_from=live_from,
        live_until=live_until,
        created_by=user_id,
    )
    db.add(version)
    db.flush()
    return version


@pytest.fixture
def store(app_client, migrated_instance):
    """A store with three pages: two pdpd changed, one it only ever read."""
    csrf = _signup(app_client, "changed-products@example.com")
    store_id = uuid.UUID(_connect(app_client, csrf))
    now = dt.datetime.now(dt.UTC)
    ids: dict[str, uuid.UUID] = {}

    with build_sessionmaker(migrated_instance.engine)() as db:
        user_id = db.scalar(select(User.id))

        # CHANGED: baseline, then two published versions — a real edit history.
        changed = _add_pdp(db, store_id, sku="AX-100", title="Billet wheel hub")
        ids["changed"] = changed.id
        _add_version(
            db,
            store_id=store_id,
            pdp_id=changed.id,
            body="<p>original</p>",
            kind="baseline",
            live_from=now - dt.timedelta(days=10),
            live_until=now - dt.timedelta(days=5),
            user_id=user_id,
        )
        _add_version(
            db,
            store_id=store_id,
            pdp_id=changed.id,
            body="<p>first rewrite</p>",
            kind="published",
            live_from=now - dt.timedelta(days=5),
            live_until=now - dt.timedelta(days=2),
            user_id=user_id,
        )
        live = _add_version(
            db,
            store_id=store_id,
            pdp_id=changed.id,
            body="<p>second rewrite</p>",
            kind="published",
            live_from=now - dt.timedelta(days=2),
            live_until=None,
            user_id=user_id,
        )
        ids["changed_live_version"] = live.id

        # REVERTED-ONLY: its single change is a revert. A revert is a publish, so it counts.
        reverted = _add_pdp(db, store_id, sku="BX-200", title="Sealed bearing kit")
        ids["reverted"] = reverted.id
        base = _add_version(
            db,
            store_id=store_id,
            pdp_id=reverted.id,
            body="<p>pristine</p>",
            kind="baseline",
            live_from=now - dt.timedelta(days=9),
            live_until=now - dt.timedelta(hours=6),
            user_id=user_id,
        )
        _add_version(
            db,
            store_id=store_id,
            pdp_id=reverted.id,
            body="<p>pristine</p>",
            kind="published",
            provenance="revert_of",
            live_from=now - dt.timedelta(hours=6),
            live_until=None,
            user_id=user_id,
        )
        db.flush()

        # READ-ONLY: ingested, baseline captured, never published to. Not a changed product.
        untouched = _add_pdp(db, store_id, sku="CX-300", title="Nitrile lip seal")
        ids["untouched"] = untouched.id
        _add_version(
            db,
            store_id=store_id,
            pdp_id=untouched.id,
            body="<p>never edited</p>",
            kind="baseline",
            live_from=now - dt.timedelta(days=8),
            live_until=None,
            user_id=user_id,
        )

        # DRAFT-ONLY: a saved direction that was never published. Also not a change.
        drafted = _add_pdp(db, store_id, sku="DX-400", title="Cross-pattern bolt set")
        ids["drafted"] = drafted.id
        _add_version(
            db,
            store_id=store_id,
            pdp_id=drafted.id,
            body="<p>an idea</p>",
            kind="draft",
            live_from=now - dt.timedelta(days=1),
            live_until=None,
            user_id=user_id,
        )
        db.commit()
        assert base is not None

    return {"client": app_client, "csrf": csrf, "store_id": str(store_id), "ids": ids}


def _list(store, **params) -> dict:
    r = store["client"].get(f"/stores/{store['store_id']}/changed-products", params=params)
    assert r.status_code == 200, r.text
    return r.json()


# --- membership: the version store decides, not the catalog ------------------------------------
def test_only_pages_pdpd_published_to_appear(store):
    body = _list(store)
    listed = {p["pdp_id"] for p in body["products"]}

    assert str(store["ids"]["changed"]) in listed
    assert str(store["ids"]["reverted"]) in listed, "a revert is a publish — it is a change"
    assert str(store["ids"]["untouched"]) not in listed, "pdpd only read this page"
    assert str(store["ids"]["drafted"]) not in listed, "a draft was never on the storefront"
    assert body["total"] == 2


def test_change_count_counts_published_versions_only(store):
    row = next(p for p in _list(store)["products"] if p["pdp_id"] == str(store["ids"]["changed"]))
    assert row["change_count"] == 2, "the baseline is history, not a change pdpd made"
    assert row["sku"] == "AX-100"
    assert row["title"] == "Billet wheel hub"
    assert row["url"].endswith("/products/ax-100")


def test_the_row_names_the_version_that_is_live_right_now(store):
    row = next(p for p in _list(store)["products"] if p["pdp_id"] == str(store["ids"]["changed"]))
    assert row["live_version_id"] == str(store["ids"]["changed_live_version"])
    assert row["live_since"] is not None


def test_most_recently_changed_first(store):
    products = _list(store)["products"]
    # The revert landed six hours ago; the other page's last publish was two days ago.
    assert products[0]["pdp_id"] == str(store["ids"]["reverted"])


# --- search and paging ------------------------------------------------------------------------
@pytest.mark.parametrize("needle", ["AX-100", "ax-100", "Billet", "products/ax-100"])
def test_search_matches_sku_title_or_url_case_insensitively(store, needle):
    body = _list(store, q=needle)
    assert [p["pdp_id"] for p in body["products"]] == [str(store["ids"]["changed"])]
    assert body["total"] == 1


def test_search_that_matches_nothing_is_an_empty_list_not_an_error(store):
    body = _list(store, q="no-such-part")
    assert body["products"] == []
    assert body["total"] == 0


def test_paging_reports_the_full_total(store):
    body = _list(store, limit=1)
    assert len(body["products"]) == 1
    assert body["total"] == 2, "the total is the whole list, not the page"
    second = _list(store, limit=1, offset=1)
    assert second["products"][0]["pdp_id"] != body["products"][0]["pdp_id"]


# --- one row by id: the hand-off's landing row (issue #72) -------------------------------------
def _one(store, pdp_id):
    return store["client"].get(f"/stores/{store['store_id']}/changed-products/{pdp_id}")


def test_one_changed_product_by_id_matches_its_row_in_the_list(store):
    """The by-id row and the list row are the same facts — a hand-off lands on the real thing."""
    listed = next(
        p for p in _list(store)["products"] if p["pdp_id"] == str(store["ids"]["changed"])
    )
    r = _one(store, store["ids"]["changed"])
    assert r.status_code == 200, r.text
    assert r.json() == listed


def test_one_changed_product_is_reachable_when_it_sorts_off_the_first_page(store):
    """The whole point: the row exists by id even when the paged list would not show it.

    ``limit=1`` puts the older page off the first page — exactly the shape that made "open this
    page's history" silently land on the unfiltered list.
    """
    page = _list(store, limit=1)
    assert [p["pdp_id"] for p in page["products"]] == [str(store["ids"]["reverted"])]
    off_page = str(store["ids"]["changed"])
    assert off_page not in {p["pdp_id"] for p in page["products"]}

    r = _one(store, off_page)
    assert r.status_code == 200, r.text
    assert r.json()["pdp_id"] == off_page


@pytest.mark.parametrize("key", ["untouched", "drafted"])
def test_a_page_pdpd_never_changed_is_a_404_not_an_invented_row(store, key):
    """Membership is one rule. A page off the list by id answers nothing, never an empty row."""
    r = _one(store, store["ids"][key])
    assert r.status_code == 404, r.text


def test_an_unknown_pdp_id_is_a_404(store):
    assert _one(store, uuid.uuid4()).status_code == 404


# --- tenancy ----------------------------------------------------------------------------------
def test_a_store_never_sees_another_stores_changed_products(store, migrated_instance):
    """The store is the tenant boundary (ADR 0002's fourth invariant), enforced in the query."""
    other = seed_connected_store(migrated_instance.engine, email="other-store@example.com")
    with build_sessionmaker(migrated_instance.engine)() as db:
        pdp = _add_pdp(db, other.store_id, sku="ZZ-999", title="Someone else's part")
        _add_version(
            db,
            store_id=other.store_id,
            pdp_id=pdp.id,
            body="<p>theirs</p>",
            kind="published",
            live_from=dt.datetime.now(dt.UTC),
            live_until=None,
            user_id=other.user_id,
        )
        db.commit()

    body = _list(store)
    assert body["total"] == 2
    assert "ZZ-999" not in {p["sku"] for p in body["products"]}

    with build_sessionmaker(migrated_instance.engine)() as db:
        theirs = db.scalar(select(Pdp.id).where(Pdp.sku == "ZZ-999"))
    assert _one(store, theirs).status_code == 404, "by-id must not cross the tenant boundary"


def test_an_empty_store_is_an_empty_list(app_client, migrated_instance):
    """The "pdpd hasn't changed anything on this store yet" state is a 200, never a 404."""
    csrf = _signup(app_client, "quiet-store@example.com")
    store_id = _connect(app_client, csrf)
    r = app_client.get(f"/stores/{store_id}/changed-products")
    assert r.status_code == 200
    assert r.json() == {"total": 0, "limit": 50, "offset": 0, "products": []}
