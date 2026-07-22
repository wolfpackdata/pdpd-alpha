"""Component: the publish endpoints — write consent + publish over HTTP (spec 06, issue #43).

Drives the wired app: signup → connect read → the D-013 write-consent gate (402 before consent,
201 to grant) → the paid publish (200 published), plus the your-page-changed re-presentation as
a structured 409.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import set_store_tier
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.identity import User
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash

pytestmark = pytest.mark.component

_GID = "gid://shopify/Product/1001"


def _signup(client: TestClient, email: str) -> str:
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return r.json()["csrf_token"]


def _connect(client: TestClient, csrf: str, app=None) -> str:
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
    store_id = r.json()["store_id"]
    if app is not None:
        # Publishing to the live store is a PAID capability (spec 01 §19, issue #87): a store is
        # born free, and free publishes by clipboard. These tests are about the publish sequence,
        # so they buy the tier first — explicitly, rather than by a store that was never free.
        set_store_tier(app.state.engine, store_id, "tier_3")
    return store_id


def _seed_pdp(engine, store_id: str, *, baseline: str, candidate: str) -> tuple[str, str]:
    product = MockShopifyAdapter().read_product(_GID)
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
                content_hash=content_hash({"description": baseline}),
                fields={"description": baseline},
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
        return str(pdp.id), product.identifiers.url


def test_consent_gate_then_publish_over_http(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c, "publish-endpoint@app.example")
    store_id = _connect(c, csrf, wired_app)
    live = MockShopifyAdapter().read_product(_GID).description_html or ""
    pdp_id, _url = _seed_pdp(
        migrated_instance.engine, store_id, baseline=live, candidate=live + "<p>edit</p>"
    )
    headers = {"X-CSRF-Token": csrf}

    # Publish before consent → the write-consent moment (402), no version.
    r = c.post(f"/stores/{store_id}/publish/pdps/{pdp_id}", json={}, headers=headers)
    assert r.status_code == 402, r.text
    assert r.json()["detail"]["reason"] == "write_consent_required"

    # Grant write consent (D-013).
    r = c.post(
        f"/stores/{store_id}/publish/consent",
        json={"consenting_email": STORE_ACCOUNT_EMAIL, "granted_scopes": ["write_products"]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    assert r.json()["scope"] == "write"

    # Now publish → 200 published.
    r = c.post(f"/stores/{store_id}/publish/pdps/{pdp_id}", json={}, headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "published"
    assert body["version_id"] and body["snapshot_ref"]


@pytest.mark.parametrize(
    "override",
    [
        {"reason": "", "typed_confirmation": ""},
        {"reason": "a reason", "typed_confirmation": ""},
        {"reason": "", "typed_confirmation": "PUBLISH ANYWAY"},
        {"reason": "a reason", "typed_confirmation": "publish anyway"},
    ],
    ids=["both-empty", "no-phrase", "no-reason", "wrong-case"],
)
def test_a_malformed_override_is_rejected_over_http(wired_app, migrated_instance, override):
    """The edge rejects an empty form (422) and the service rejects a wrong phrase (400).

    Either way the request never reaches the hard-fail gate — a UI bug that posts a blank
    override cannot publish over the deterministic veto.
    """
    c = TestClient(wired_app)
    csrf = _signup(c, f"bad-override-{uuid.uuid4().hex[:8]}@app.example")
    store_id = _connect(c, csrf, wired_app)
    live = MockShopifyAdapter().read_product(_GID).description_html or ""
    pdp_id, _url = _seed_pdp(
        migrated_instance.engine, store_id, baseline=live, candidate=live + "<p>edit</p>"
    )
    headers = {"X-CSRF-Token": csrf}
    r = c.post(
        f"/stores/{store_id}/publish/consent",
        json={"consenting_email": STORE_ACCOUNT_EMAIL, "granted_scopes": ["write_products"]},
        headers=headers,
    )
    assert r.status_code == 201, r.text

    r = c.post(
        f"/stores/{store_id}/publish/pdps/{pdp_id}", json={"override": override}, headers=headers
    )
    assert r.status_code in (400, 422), r.text
    # Nothing published on a refused override.
    with build_sessionmaker(migrated_instance.engine)() as db:
        published = db.scalars(
            select(PdpVersion).where(
                PdpVersion.pdp_id == uuid.UUID(pdp_id), PdpVersion.kind == "published"
            )
        ).all()
        assert published == []


def test_theme_write_consent_is_refused_over_http(wired_app):
    c = TestClient(wired_app)
    csrf = _signup(c, "theme-refuse@app.example")
    store_id = _connect(c, csrf, wired_app)
    r = c.post(
        f"/stores/{store_id}/publish/consent",
        json={"consenting_email": STORE_ACCOUNT_EMAIL, "granted_scopes": ["write_themes"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 403, r.text
