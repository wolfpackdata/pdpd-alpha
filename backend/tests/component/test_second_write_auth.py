"""Component: the second write authorization — scoped, revocable, theme-free (issue #88).

Over a real cluster and the wired app, driving the mock Shopify storefront through HTTP. Where
``test_write_consent`` covers the grant flow at the service level and ``test_publish_endpoints``
covers the D-013 gate, this file proves the acceptance the unit adds:

* a store with **read-only authorization** can render/judge/use the clipboard path but **cannot**
  reach the paid publish path;
* **grant → revoke → publish refuses**, with the live page proven byte-identical on the storefront;
* a second authorization by a **different identity** is refused and stores nothing.

One pinned storefront is shared across the publish and free-publish routers so a write (or the
absence of one) is observable on the very page a later call reads — the merchant's single store.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import set_store_tier
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.identity import StoreConnection, User
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash

pytestmark = pytest.mark.component

_GID = "gid://shopify/Product/1001"


class Storefront:
    """One pinned mock storefront both routers read and write, so a write is observable later."""

    def __init__(self) -> None:
        self.transport = MockShopifyTransport()

    def build(self, platform: str, *, budget=None):
        assert platform == "shopify"
        return MockShopifyAdapter(budget, transport=self.transport)

    def adapter(self) -> MockShopifyAdapter:
        return MockShopifyAdapter(transport=self.transport)


def _pin(monkeypatch, storefront: Storefront) -> None:
    for module in ("publish", "free_publish"):
        monkeypatch.setattr(f"pdpd.app.routers.{module}.build_adapter", storefront.build)


def _signup(client: TestClient, email: str) -> str:
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return r.json()["csrf_token"]


def _connect(client: TestClient, csrf: str, engine=None, *, tier: str = "tier_3") -> str:
    r = client.post(
        "/connect/read",
        json={
            "platform": "shopify",
            "consenting_email": STORE_ACCOUNT_EMAIL,
            "granted_scopes": ["read_products"],
            "shop_domain": "fixture-parts.myshopify.com",
            "public_base_url": "https://fixture-parts.example.com",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 201, r.text
    store_id = r.json()["store_id"]
    if engine is not None:
        set_store_tier(engine, store_id, tier)
    return store_id


def _seed_pdp(engine, store_id: str, storefront: Storefront, candidate: str) -> str:
    """Seed one PDP whose baseline is the live description, plus a WIP option that differs."""
    product = storefront.adapter().read_product(_GID)
    live = product.description_html or ""
    sid = uuid.UUID(store_id)
    with build_sessionmaker(engine)() as db:
        user_id = db.scalar(select(User.id))
        pdp = Pdp(store_id=sid, platform_product_id=_GID, url=product.identifiers.url)
        db.add(pdp)
        db.flush()
        db.add(
            FieldMapping(store_id=sid, pdp_field="description", platform_address="descriptionHtml")
        )
        db.add(
            PdpVersion(
                store_id=sid,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": live}),
                fields={"description": live},
                kind="baseline",
                provenance="pdpd_push",
            )
        )
        db.add(
            WipState(
                store_id=sid,
                pdp_id=pdp.id,
                user_id=user_id,
                current_fields={"description": candidate},
                undo_stack=[],
            )
        )
        db.commit()
        return str(pdp.id)


def _clean_candidate(storefront: Storefront) -> str:
    live = storefront.adapter().read_product(_GID).description_html or ""
    return live.replace("fits a wide range of vehicles", "fits a genuinely wide range of vehicles")


def _write_rows(engine, store_id: str) -> list[StoreConnection]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(StoreConnection).where(
                    StoreConnection.store_id == uuid.UUID(store_id),
                    StoreConnection.scope == "write",
                )
            )
        )


def test_read_only_store_uses_clipboard_but_cannot_reach_paid_publish(
    wired_app, migrated_instance, monkeypatch
):
    """Read-only authorization: the clipboard path renders and judges; paid publish is refused."""
    engine = migrated_instance.engine
    storefront = Storefront()
    _pin(monkeypatch, storefront)
    client = TestClient(wired_app)

    csrf = _signup(client, "read-only@app.example")
    store_id = _connect(client, csrf, engine)  # read connection only — no write consent
    pdp_id = _seed_pdp(engine, store_id, storefront, _clean_candidate(storefront))
    headers = {"X-CSRF-Token": csrf}

    # The clipboard path works with no write scope: it renders the package and judges the change.
    clip = client.post(f"/stores/{store_id}/free-publish/pdps/{pdp_id}/clipboard", headers=headers)
    assert clip.status_code == 200, clip.text
    cb = clip.json()
    assert cb["blocks"] is False  # the free path never gates
    assert cb["report"]["outcome"]  # it judged the change
    assert cb["clipboard"]["content"]  # it rendered the platform package

    # The paid publish path is out of reach without the second authorization → 402, not a write.
    pub = client.post(f"/stores/{store_id}/publish/pdps/{pdp_id}", headers=headers)
    assert pub.status_code == 402, pub.text
    assert pub.json()["detail"]["reason"] == "write_consent_required"

    # No write connection was created by any of the above (spec 08 §1).
    assert _write_rows(engine, store_id) == []


def test_grant_then_revoke_then_publish_refuses_and_live_page_is_untouched(
    wired_app, migrated_instance, monkeypatch
):
    """Grant → revoke → publish refuses (honest *revoked* reason); live page byte-identical."""
    engine = migrated_instance.engine
    storefront = Storefront()
    _pin(monkeypatch, storefront)
    client = TestClient(wired_app)

    csrf = _signup(client, "revoke-flow@app.example")
    store_id = _connect(client, csrf, engine)
    pdp_id = _seed_pdp(engine, store_id, storefront, _clean_candidate(storefront))
    headers = {"X-CSRF-Token": csrf}

    # Grant the write authorization.
    granted = client.post(
        f"/stores/{store_id}/publish/consent",
        json={"consenting_email": STORE_ACCOUNT_EMAIL, "granted_scopes": ["write_products"]},
        headers=headers,
    )
    assert granted.status_code == 201, granted.text
    # Preflight now reflects it.
    assert (
        client.get(f"/stores/{store_id}/publish/preflight").json()["write_consent_granted"] is True
    )

    # Revoke it.
    revoked = client.request("DELETE", f"/stores/{store_id}/publish/consent", headers=headers)
    assert revoked.status_code == 200, revoked.text
    assert revoked.json() == {"write_consent_granted": False, "revoked": True}
    assert (
        client.get(f"/stores/{store_id}/publish/preflight").json()["write_consent_granted"] is False
    )

    # The live page as it stands before the refused publish.
    live_before = storefront.adapter().read_product(_GID).description_html or ""

    # Publish refuses with the *revoked* reason — distinct from "never authorized".
    pub = client.post(f"/stores/{store_id}/publish/pdps/{pdp_id}", headers=headers)
    assert pub.status_code == 402, pub.text
    assert pub.json()["detail"]["reason"] == "write_authorization_revoked"

    # The live page is byte-identical: the gate refused before a single adapter write.
    live_after = storefront.adapter().read_product(_GID).description_html or ""
    assert live_after == live_before
    # Nothing was published.
    with build_sessionmaker(engine)() as db:
        kinds = [
            v.kind
            for v in db.scalars(select(PdpVersion).where(PdpVersion.pdp_id == uuid.UUID(pdp_id)))
        ]
    assert kinds == ["baseline"]

    # The withdrawn write row is retained as *revoked* (the same row a re-grant refreshes).
    rows = _write_rows(engine, store_id)
    assert [r.status for r in rows] == ["revoked"]

    # And the degrade is satisfiable: re-authorizing restores the ability to publish.
    regrant = client.post(
        f"/stores/{store_id}/publish/consent",
        json={"consenting_email": STORE_ACCOUNT_EMAIL, "granted_scopes": ["write_products"]},
        headers=headers,
    )
    assert regrant.status_code == 201, regrant.text
    pub2 = client.post(f"/stores/{store_id}/publish/pdps/{pdp_id}", headers=headers)
    assert pub2.status_code == 200, pub2.text
    assert pub2.json()["status"] == "published"


def test_revoke_is_idempotent_when_nothing_was_granted(wired_app, migrated_instance, monkeypatch):
    """Revoking a store that never authorized writes is a no-op that reports the honest state."""
    engine = migrated_instance.engine
    storefront = Storefront()
    _pin(monkeypatch, storefront)
    client = TestClient(wired_app)

    csrf = _signup(client, "revoke-noop@app.example")
    store_id = _connect(client, csrf, engine)
    headers = {"X-CSRF-Token": csrf}

    r = client.request("DELETE", f"/stores/{store_id}/publish/consent", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"write_consent_granted": False, "revoked": False}
    assert _write_rows(engine, store_id) == []


def test_second_authorization_by_a_different_identity_is_refused_and_stores_nothing(
    wired_app, migrated_instance, monkeypatch
):
    """The M1 identity gate, at the second gate: a different identity is refused, nothing stored."""
    engine = migrated_instance.engine
    storefront = Storefront()
    _pin(monkeypatch, storefront)
    client = TestClient(wired_app)

    csrf = _signup(client, "identity-gate@app.example")
    store_id = _connect(client, csrf, engine)
    headers = {"X-CSRF-Token": csrf}

    # A write authorization that authenticates as some other identity is refused (403), stores none.
    r = client.post(
        f"/stores/{store_id}/publish/consent",
        json={
            "consenting_email": "stranger@not-the-store.example",
            "granted_scopes": ["write_products"],
        },
        headers=headers,
    )
    assert r.status_code == 403, r.text
    assert _write_rows(engine, store_id) == []  # nothing persisted on a refused identity
