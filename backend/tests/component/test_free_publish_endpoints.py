"""Component: the free-path endpoints and the publish preflight over HTTP (issue #44).

Drives the wired app: the publish preflight's mapping precondition, the clipboard hand-off, and
*"I pasted and launched, now check"* in both its outcomes. The check endpoint answers **200** for
every outcome — a paste that didn't land is the answer the merchant asked for, not a server error.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.adapters.normalized import MappedFieldWrite, PdpField
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.identity import User
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash

pytestmark = pytest.mark.component

_GID = "gid://shopify/Product/1001"
BASELINE = (
    "<p>Nordic wool throw. Warm, heavy, and honest — woven from long-staple wool that holds its "
    "loft for years.</p>"
)
CANDIDATE = (
    "<p>Nordic wool throw — warm, heavy, honest. Long-staple wool, woven to hold its loft "
    "through a decade of winters.</p>"
)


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


def _seed_pdp(engine, store_id: str, *, mapped: bool = True) -> str:
    product = MockShopifyAdapter().read_product(_GID)
    sid = uuid.UUID(store_id)
    with build_sessionmaker(engine)() as db:
        user_id = db.scalar(select(User.id))
        pdp = Pdp(store_id=sid, platform_product_id=_GID, url=product.identifiers.url)
        db.add(pdp)
        db.flush()
        if mapped:
            db.add(
                FieldMapping(
                    store_id=sid, pdp_field="description", platform_address="descriptionHtml"
                )
            )
        db.add(
            PdpVersion(
                store_id=sid,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": BASELINE}),
                fields={"description": BASELINE},
                kind="baseline",
                provenance="pdpd_push",
            )
        )
        db.add(
            WipState(
                store_id=sid,
                pdp_id=pdp.id,
                user_id=user_id,
                current_fields={"description": CANDIDATE},
                undo_stack=[],
            )
        )
        db.commit()
        return str(pdp.id)


@pytest.fixture
def store_surface(monkeypatch):
    """One mock store shared by the test and the router, for the length of one test.

    ``build_adapter`` mints a fresh adapter (and therefore fresh fixture state) per call, which
    is right for production and wrong for simulating a merchant who pasted into their admin
    *before* asking pdpd to check. Pinning one transport makes the router read the same store
    the merchant just edited — the single real storefront the free path assumes.
    """
    transport = MockShopifyTransport()

    def _build(platform: str, *, budget=None):
        assert platform == "shopify"
        return MockShopifyAdapter(budget, transport=transport)

    monkeypatch.setattr("pdpd.app.routers.free_publish.build_adapter", _build)
    return transport


def _paste(transport: MockShopifyTransport, body: str) -> None:
    """The merchant pastes into their own admin — the adapter write is the *test's*, not pdpd's."""
    MockShopifyAdapter(transport=transport).write_fields(
        _GID,
        (
            MappedFieldWrite(
                field=PdpField.DESCRIPTION, platform_address="descriptionHtml", value=body
            ),
        ),
    )


def test_preflight_blocks_on_an_unmapped_description_and_routes_to_mapping(
    wired_app, migrated_instance
):
    c = TestClient(wired_app)
    csrf = _signup(c, "preflight-unmapped@app.example")
    store_id = _connect(c, csrf)
    _seed_pdp(migrated_instance.engine, store_id, mapped=False)

    body = c.get(f"/stores/{store_id}/publish/preflight").json()
    assert body["can_publish"] is False
    assert body["description_mapped"] is False
    assert "description" in body["unmapped_writable"]
    assert body["mapping_path"] == f"/stores/{store_id}/field-mappings"
    assert "never guesses" in body["blocked_reason"]
    assert body["write_consent_granted"] is False


def test_preflight_clears_once_the_description_is_mapped(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c, "preflight-mapped@app.example")
    store_id = _connect(c, csrf)
    _seed_pdp(migrated_instance.engine, store_id)

    body = c.get(f"/stores/{store_id}/publish/preflight").json()
    assert body["can_publish"] is True
    assert body["blocked_reason"] is None
    assert body["mapped"]["description"] == "descriptionHtml"


def test_clipboard_endpoint_returns_findings_then_the_package(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c, "free-clip@app.example")
    store_id = _connect(c, csrf)
    pdp_id = _seed_pdp(migrated_instance.engine, store_id)

    r = c.post(
        f"/stores/{store_id}/free-publish/pdps/{pdp_id}/clipboard",
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["blocks"] is False  # the free path never gates
    assert body["report"]["outcome"] == "pass"
    assert body["clipboard"]["format"] == "html_source"
    assert body["clipboard"]["mime"] == "text/plain"
    assert body["clipboard"]["content"] == CANDIDATE
    assert body["clipboard"]["lossless"] is True
    assert body["keep_working_label"] == "Keep working on this option"
    assert body["check_label"] == "I pasted and launched, now check"


def test_check_endpoint_verifies_a_real_paste(wired_app, migrated_instance, store_surface):
    c = TestClient(wired_app)
    csrf = _signup(c, "free-check-ok@app.example")
    store_id = _connect(c, csrf)
    pdp_id = _seed_pdp(migrated_instance.engine, store_id)

    c.post(
        f"/stores/{store_id}/free-publish/pdps/{pdp_id}/clipboard",
        headers={"X-CSRF-Token": csrf},
    )
    _paste(store_surface, CANDIDATE)

    r = c.post(
        f"/stores/{store_id}/free-publish/pdps/{pdp_id}/check", headers={"X-CSRF-Token": csrf}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "verified" and body["verified"] is True
    assert body["version_id"] is not None

    with build_sessionmaker(migrated_instance.engine)() as db:
        version = db.get(PdpVersion, uuid.UUID(body["version_id"]))
        assert version.kind == "published" and version.provenance == "verified_paste"


def test_check_endpoint_answers_200_when_the_paste_did_not_land(
    wired_app, migrated_instance, store_surface
):
    c = TestClient(wired_app)
    csrf = _signup(c, "free-check-miss@app.example")
    store_id = _connect(c, csrf)
    pdp_id = _seed_pdp(migrated_instance.engine, store_id)
    _paste(store_surface, "<p>Something else entirely.</p>")

    r = c.post(
        f"/stores/{store_id}/free-publish/pdps/{pdp_id}/check", headers={"X-CSRF-Token": csrf}
    )
    assert r.status_code == 200, r.text  # an honest "no" is an answer, not an error
    body = r.json()
    assert body["status"] == "not_found_on_page"
    assert body["verified"] is False and body["version_id"] is None


def test_free_path_requires_csrf(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c, "free-csrf@app.example")
    store_id = _connect(c, csrf)
    pdp_id = _seed_pdp(migrated_instance.engine, store_id)

    r = c.post(f"/stores/{store_id}/free-publish/pdps/{pdp_id}/clipboard")
    assert r.status_code == 403
