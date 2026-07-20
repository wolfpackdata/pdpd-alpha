"""Component: the Version Manager's API surface over the wired app (issue #55).

Drives real HTTP against a real cluster: baseline capture at first edit, history, the temporal
probe, the version-pair diff, tags, and — the part that matters most — that none of it lets one
store read or label another store's history.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient
from seed import seed_connected_store
from sqlalchemy import select

from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.identity import User
from pdpd.db.session import build_sessionmaker

pytestmark = pytest.mark.component

_GID = "gid://shopify/Product/1001"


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


def _seed_pdp(engine, store_id: str) -> str:
    """A PDP with the description mapped — and deliberately **no** version rows yet."""
    product = MockShopifyAdapter().read_product(_GID)
    sid = uuid.UUID(store_id)
    with build_sessionmaker(engine)() as db:
        assert db.scalar(select(User.id)) is not None
        pdp = Pdp(store_id=sid, platform_product_id=_GID, url=product.identifiers.url)
        db.add(pdp)
        db.add(
            FieldMapping(store_id=sid, pdp_field="description", platform_address="descriptionHtml")
        )
        db.commit()
        return str(pdp.id)


@pytest.fixture
def wired(app_client, migrated_instance):
    csrf = _signup(app_client, "versions-api@example.com")
    store_id = _connect(app_client, csrf)
    pdp_id = _seed_pdp(migrated_instance.engine, store_id)
    return {"client": app_client, "csrf": csrf, "store_id": store_id, "pdp_id": pdp_id}


# --- baseline capture at first edit ---------------------------------------------------------
def test_first_edit_captures_the_baseline_and_a_second_call_is_a_no_op(wired):
    client, store_id, pdp_id = wired["client"], wired["store_id"], wired["pdp_id"]
    headers = {"X-CSRF-Token": wired["csrf"]}

    first = client.post(f"/stores/{store_id}/pdps/{pdp_id}/baseline", headers=headers)
    second = client.post(f"/stores/{store_id}/pdps/{pdp_id}/baseline", headers=headers)

    assert first.status_code == 200, first.text
    assert first.json()["created"] is True
    assert second.status_code == 200
    assert second.json()["created"] is False, "the pristine original is captured once, ever"
    assert second.json()["version_id"] == first.json()["version_id"]


def test_the_captured_baseline_is_the_live_version_and_carries_the_pristine_body(wired):
    client, store_id, pdp_id = wired["client"], wired["store_id"], wired["pdp_id"]
    client.post(
        f"/stores/{store_id}/pdps/{pdp_id}/baseline", headers={"X-CSRF-Token": wired["csrf"]}
    )

    history = client.get(f"/stores/{store_id}/pdps/{pdp_id}/versions").json()
    assert len(history) == 1
    assert history[0]["kind"] == "baseline" and history[0]["is_live"]

    content = client.get(
        f"/stores/{store_id}/pdps/{pdp_id}/versions/{history[0]['version_id']}"
    ).json()
    pristine = MockShopifyAdapter().read_product(_GID).description_html
    assert content["fields"]["description"] == pristine


def test_history_is_empty_before_anything_is_captured(wired):
    client, store_id, pdp_id = wired["client"], wired["store_id"], wired["pdp_id"]

    assert client.get(f"/stores/{store_id}/pdps/{pdp_id}/versions").json() == []


# --- temporal ---------------------------------------------------------------------------------
def test_live_at_answers_null_before_the_baseline_existed(wired):
    client, store_id, pdp_id = wired["client"], wired["store_id"], wired["pdp_id"]
    client.post(
        f"/stores/{store_id}/pdps/{pdp_id}/baseline", headers={"X-CSRF-Token": wired["csrf"]}
    )

    long_ago = (dt.datetime.now(dt.UTC) - dt.timedelta(days=365)).isoformat()
    r = client.get(f"/stores/{store_id}/pdps/{pdp_id}/versions/live-at", params={"at": long_ago})

    assert r.status_code == 200, "not knowing is an answer, not a 404"
    assert r.json() is None


def test_live_at_with_no_instant_answers_now(wired):
    client, store_id, pdp_id = wired["client"], wired["store_id"], wired["pdp_id"]
    client.post(
        f"/stores/{store_id}/pdps/{pdp_id}/baseline", headers={"X-CSRF-Token": wired["csrf"]}
    )

    r = client.get(f"/stores/{store_id}/pdps/{pdp_id}/versions/live-at")

    assert r.json()["kind"] == "baseline"
    assert r.json()["is_live"] is True


# --- tags -------------------------------------------------------------------------------------
def test_a_tag_can_be_set_moved_and_deleted_over_http(wired):
    client, store_id, pdp_id = wired["client"], wired["store_id"], wired["pdp_id"]
    headers = {"X-CSRF-Token": wired["csrf"]}
    baseline = client.post(f"/stores/{store_id}/pdps/{pdp_id}/baseline", headers=headers).json()
    version_id = baseline["version_id"]

    put = client.put(
        f"/stores/{store_id}/pdps/{pdp_id}/tags/v1",
        json={"version_id": version_id},
        headers=headers,
    )
    assert put.status_code == 200, put.text
    assert put.json()["version_id"] == version_id

    listed = client.get(f"/stores/{store_id}/pdps/{pdp_id}/tags").json()
    assert [t["name"] for t in listed] == ["v1"]

    assert (
        client.delete(f"/stores/{store_id}/pdps/{pdp_id}/tags/v1", headers=headers).status_code
        == 204
    )
    assert client.get(f"/stores/{store_id}/pdps/{pdp_id}/tags").json() == []
    assert len(client.get(f"/stores/{store_id}/pdps/{pdp_id}/versions").json()) == 1, (
        "deleting a tag must not delete history"
    )


def test_a_rejected_tag_name_is_a_400(wired):
    client, store_id, pdp_id = wired["client"], wired["store_id"], wired["pdp_id"]
    headers = {"X-CSRF-Token": wired["csrf"]}
    baseline = client.post(f"/stores/{store_id}/pdps/{pdp_id}/baseline", headers=headers).json()

    r = client.put(
        f"/stores/{store_id}/pdps/{pdp_id}/tags/-bad",
        json={"version_id": baseline["version_id"]},
        headers=headers,
    )

    assert r.status_code == 400


# --- tenancy ------------------------------------------------------------------------------------
def test_another_stores_history_is_not_reachable(wired, migrated_instance):
    """The store is the tenant boundary — membership is what the route checks, not ownership."""
    client, pdp_id = wired["client"], wired["pdp_id"]
    outsider = seed_connected_store(migrated_instance.engine, email="outsider@seed.example")

    r = client.get(f"/stores/{outsider.store_id}/pdps/{pdp_id}/versions")

    assert r.status_code in (403, 404), r.text


def test_a_diff_across_two_versions_is_field_scoped(wired, migrated_instance):
    client, store_id, pdp_id = wired["client"], wired["store_id"], wired["pdp_id"]
    headers = {"X-CSRF-Token": wired["csrf"]}
    baseline = client.post(f"/stores/{store_id}/pdps/{pdp_id}/baseline", headers=headers).json()

    # Append a second version directly — publishing is M3's path, not this unit's subject.
    from pdpd.db.models.versions import PdpVersion
    from pdpd.db.version_store import store_fields

    blobs = migrated_instance.seams.blobs
    with build_sessionmaker(migrated_instance.engine)() as db:
        stored, ref, digest = store_fields({"description": "<p>a rewritten body</p>"}, blobs)
        newer = PdpVersion(
            store_id=uuid.UUID(store_id),
            pdp_id=uuid.UUID(pdp_id),
            content_hash=digest,
            fields=stored,
            body_blob_ref=ref,
            kind="published",
            provenance="pdpd_push",
        )
        db.add(newer)
        db.commit()
        newer_id = str(newer.id)

    r = client.get(
        f"/stores/{store_id}/pdps/{pdp_id}/versions/diff",
        params={"from": baseline["version_id"], "to": newer_id},
    )

    assert r.status_code == 200, r.text
    assert r.json()["changed_fields"] == ["description"]
    assert "+<p>a rewritten body</p>" in r.json()["fields"][0]["unified"]


def test_diffing_an_unknown_version_is_a_404(wired):
    client, store_id, pdp_id = wired["client"], wired["store_id"], wired["pdp_id"]
    headers = {"X-CSRF-Token": wired["csrf"]}
    baseline = client.post(f"/stores/{store_id}/pdps/{pdp_id}/baseline", headers=headers).json()

    r = client.get(
        f"/stores/{store_id}/pdps/{pdp_id}/versions/diff",
        params={"from": baseline["version_id"], "to": str(uuid.uuid4())},
    )

    assert r.status_code == 404
