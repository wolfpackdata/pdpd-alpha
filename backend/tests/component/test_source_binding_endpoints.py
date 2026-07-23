"""Field binding — the M8 unit 2 acceptance flow, end to end (spec 01 §16.3, ADR 0003, issue #97).

Over a wired app + real Postgres, the issue's acceptance as observable behavior:

* With **no** metafield designated, the binding path reads **zero** metafields — discovery is full,
  ``admitted`` is empty. Designating one address admits exactly it; the others stay unread. Asserted
  on what the binding path *consumes* (the context endpoint), not the picker.
* A usable source yields proposals the user confirms **one or two at a time**; a confirmed binding
  persists. Binding writes only to a **user-mapped**, **writable** field — the title is refused, an
  unmapped field is refused, a fact the source lacks is refused — each a machine code, not a
  sentence.
* The user marks which source is the manufacturer, and it persists.
"""

from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.sources import ExternalSource
from pdpd.db.session import build_sessionmaker
from pdpd.sources.attestation import ATTESTATION_VERSION

pytestmark = pytest.mark.component

_ACCEPTED = {"accepted": True, "version": ATTESTATION_VERSION}
# A single-row sheet → a source-level MPN identifier the binder can relate (spec 01 §16.3).
_CSV = b"Name,MPN\nAcme Widget 3000,AW-3000\n"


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


def _map(client: TestClient, store_id: str, field: str, address: str, csrf: str):
    return client.put(
        f"/stores/{store_id}/field-mappings/{field}",
        json={"platform_address": address},
        headers={"X-CSRF-Token": csrf},
    )


def _ingest_csv(client: TestClient, store_id: str, csrf: str) -> str:
    r = client.post(
        f"/stores/{store_id}/sources",
        json={
            "kind": "spreadsheet",
            "attestation": _ACCEPTED,
            "content_base64": base64.b64encode(_CSV).decode("ascii"),
            "filename": "parts.csv",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["identifiers"].get("mpn") == "AW-3000"  # the source carries the fact to bind
    return body["source_id"]


def _bootstrap(app, email: str):
    client = TestClient(app)
    csrf = _signup(client, email)
    store_id = _connect(client, csrf)
    source_id = _ingest_csv(client, store_id, csrf)
    return client, csrf, store_id, source_id


# --- manufacturer marking --------------------------------------------------------------------
def test_marking_the_manufacturer_persists(wired_app, migrated_instance):
    client, csrf, store_id, source_id = _bootstrap(wired_app, "mfr@app.example")

    r = client.post(
        f"/stores/{store_id}/sources/{source_id}/manufacturer",
        json={"is_manufacturer": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    assert r.json()["is_manufacturer"] is True

    with build_sessionmaker(migrated_instance.engine)() as db:
        row = db.scalar(select(ExternalSource).where(ExternalSource.id == source_id))
        assert row is not None and row.is_manufacturer is True


# --- metafields: zero by default, designated-only --------------------------------------------
def test_binding_reads_zero_metafields_until_one_is_designated(wired_app):
    client, csrf, store_id, source_id = _bootstrap(wired_app, "meta@app.example")

    # Discovery is full (the fixture product carries metafields), yet with nothing designated the
    # binding path admits none — the no-metafields-by-default guarantee, observed on consumption.
    ctx = client.get(f"/stores/{store_id}/sources/{source_id}/binding/context")
    assert ctx.status_code == 200, ctx.text
    body = ctx.json()
    assert body["discovered_count"] >= 2  # the fixture store has several metafields to offer
    assert body["admitted"] == []

    # Designate one metafield (map a writable field to its address). Now — and only now — the
    # binding path reads it; the other discovered metafields stay unread.
    assert _map(client, store_id, "bullets", "specs.material", csrf).status_code == 200
    ctx2 = client.get(f"/stores/{store_id}/sources/{source_id}/binding/context").json()
    admitted = {a["address"] for a in ctx2["admitted"]}
    assert admitted == {"specs.material"}
    assert "specs.warranty_months" not in admitted
    assert "custom.long_description" not in admitted


# --- propose → confirm one at a time ---------------------------------------------------------
def test_usable_source_yields_a_confirmable_binding(wired_app):
    client, csrf, store_id, source_id = _bootstrap(wired_app, "bind@app.example")
    assert _map(client, store_id, "description", "descriptionHtml", csrf).status_code == 200

    proposals = client.get(f"/stores/{store_id}/sources/{source_id}/binding/proposals").json()
    keys = {p["source_key"]: p for p in proposals["proposals"]}
    assert "mpn" in keys
    assert keys["mpn"]["pdp_field"] == "description"

    # Confirm the one binding (the user's per-binding act).
    r = client.post(
        f"/stores/{store_id}/sources/{source_id}/bindings",
        json={
            "source_key": "mpn",
            "pdp_field": "description",
            "rationale_code": "identifier_fills_gap",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text

    listed = client.get(f"/stores/{store_id}/sources/{source_id}/bindings").json()
    assert len(listed["bindings"]) == 1
    assert listed["bindings"][0]["source_key"] == "mpn"
    assert listed["bindings"][0]["pdp_field"] == "description"


# --- the guards: never the title, never an unmapped field, never a missing fact --------------
def test_binding_refuses_the_title(wired_app):
    client, csrf, store_id, source_id = _bootstrap(wired_app, "title@app.example")
    r = client.post(
        f"/stores/{store_id}/sources/{source_id}/bindings",
        json={"source_key": "mpn", "pdp_field": "title_readonly"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["reason"] == "title_is_readonly"


def test_binding_refuses_an_unmapped_field(wired_app):
    client, csrf, store_id, source_id = _bootstrap(wired_app, "unmapped@app.example")
    # tags is a writable field but the store has not mapped it — pdpd binds only to mapped fields.
    r = client.post(
        f"/stores/{store_id}/sources/{source_id}/bindings",
        json={"source_key": "mpn", "pdp_field": "tags"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["reason"] == "field_not_mapped"


def test_binding_refuses_a_fact_the_source_lacks(wired_app):
    client, csrf, store_id, source_id = _bootstrap(wired_app, "nofact@app.example")
    assert _map(client, store_id, "description", "descriptionHtml", csrf).status_code == 200
    r = client.post(
        f"/stores/{store_id}/sources/{source_id}/bindings",
        json={"source_key": "no_such_key", "pdp_field": "description"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["reason"] == "unknown_source_key"
