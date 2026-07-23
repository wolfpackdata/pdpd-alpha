"""External-source ingest — the M8 unit 1 acceptance flow, end to end (ADR 0004, issue #96).

Over a wired app + real Postgres, this proves the issue's acceptance criteria as *observable
behavior*, not claims:

* A spreadsheet and a born-digital PDF ingest to a normalized ``external_source`` row; an
  unparseable (scanned) PDF is **rejected up front** (422) by the usability gate.
* A blocklisted host and a homepage/broad URL are both refused (422) with the honest machine code
  and the legal workarounds — and pdpd makes **no fetch** (the recording fetcher logs nothing).
* Ingest is **impossible without the attestation** — the API refuses it, and nothing is fetched.
* The single attested URL is fetched **at most once** — the fetcher's request log is exactly the one
  URL, no second request, no sitemap, no discovery.
"""

from __future__ import annotations

import base64
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.sources import ExternalSource
from pdpd.db.session import build_sessionmaker
from pdpd.sources.attestation import ATTESTATION_VERSION

pytestmark = pytest.mark.component

_ACCEPTED = {"accepted": True, "version": ATTESTATION_VERSION}

_JSONLD_PAGE = """
<!doctype html><html><head>
<script type="application/ld+json">
{"@context":"https://schema.org","@type":"Product","name":"Acme Widget 3000",
 "description":"A rugged widget for the road ahead, built to last a lifetime.",
 "mpn":"AW-3000","sku":"SKU-9"}
</script></head><body></body></html>
"""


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


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _bootstrap(app, email: str):
    client = TestClient(app)
    csrf = _signup(client, email)
    store_id = _connect(client, csrf)
    return client, csrf, store_id


# --- attestation ------------------------------------------------------------------------------
def test_attestation_endpoint_is_flagged_placeholder(wired_app):
    client, _csrf, store_id = _bootstrap(wired_app, "src-att@app.example")
    r = client.get(f"/stores/{store_id}/sources/attestation")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["version"] == ATTESTATION_VERSION
    assert body["is_placeholder"] is True


def test_ingest_is_impossible_without_attestation_and_makes_no_fetch(wired_app):
    client, csrf, store_id = _bootstrap(wired_app, "src-noatt@app.example")
    # A URL ingest with no attestation: refused, and the fetcher is never touched.
    r = client.post(
        f"/stores/{store_id}/sources",
        json={"kind": "url", "url": "https://acme-parts.com/products/widget-3000"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["reason"] == "attestation_required"
    assert wired_app.state.source_fetcher.request_log == ()  # no outbound attempt


# --- legal refusals, no fetch -----------------------------------------------------------------
def test_blocklisted_url_refused_without_fetch(wired_app):
    client, csrf, store_id = _bootstrap(wired_app, "src-block@app.example")
    r = client.post(
        f"/stores/{store_id}/sources",
        json={"kind": "url", "url": "https://www.amazon.com/dp/B0001", "attestation": _ACCEPTED},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["reason"] == "blocklisted_marketplace"
    assert "authorized_dealer_access" in detail["workarounds"]
    assert wired_app.state.source_fetcher.request_log == ()  # refused before any fetch


def test_broad_homepage_url_refused_without_fetch(wired_app):
    client, csrf, store_id = _bootstrap(wired_app, "src-broad@app.example")
    r = client.post(
        f"/stores/{store_id}/sources",
        json={"kind": "url", "url": "https://acme-parts.com", "attestation": _ACCEPTED},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["reason"] == "broad_url_no_crawl"
    assert "provide_exact_product_url" in detail["workarounds"]
    assert wired_app.state.source_fetcher.request_log == ()


# --- successful ingests -----------------------------------------------------------------------
def _stored_sources(engine, store_id: str) -> list[ExternalSource]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(select(ExternalSource).where(ExternalSource.store_id == uuid.UUID(store_id)))
        )


def test_spreadsheet_ingests_to_a_normalized_record(wired_app, migrated_instance):
    client, csrf, store_id = _bootstrap(wired_app, "src-csv@app.example")
    csv = b"Name,MPN,UPC\nAcme Widget 3000,AW-3000,012-345-678905\n"
    r = client.post(
        f"/stores/{store_id}/sources",
        json={
            "kind": "spreadsheet",
            "filename": "parts.csv",
            "content_base64": _b64(csv),
            "attestation": _ACCEPTED,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["outcome"] == "ingested"
    assert body["identifiers"] == {"mpn": "AW-3000", "upc": "012345678905"}

    rows = _stored_sources(migrated_instance.engine, store_id)
    assert len(rows) == 1
    row = rows[0]
    assert row.kind == "spreadsheet"
    assert row.status == "ingested"
    assert row.extractor == "csv"
    assert row.content_hash  # content-addressed
    assert row.attestation_version == ATTESTATION_VERSION
    assert row.attested_by is not None  # the consent is recorded


def test_born_digital_pdf_ingests(wired_app, migrated_instance, make_pdf):
    client, csrf, store_id = _bootstrap(wired_app, "src-pdf@app.example")
    pdf = make_pdf(["Acme Widget 3000", "MPN: AW-3000", "A rugged widget built to last."])
    r = client.post(
        f"/stores/{store_id}/sources",
        json={
            "kind": "pdf",
            "filename": "spec.pdf",
            "content_base64": _b64(pdf),
            "attestation": _ACCEPTED,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "ingested"
    assert _stored_sources(migrated_instance.engine, store_id)[0].extractor == "pdfplumber"


def test_scanned_pdf_is_rejected_up_front(wired_app, migrated_instance, scanned_pdf):
    client, csrf, store_id = _bootstrap(wired_app, "src-scan@app.example")
    r = client.post(
        f"/stores/{store_id}/sources",
        json={
            "kind": "pdf",
            "filename": "scan.pdf",
            "content_base64": _b64(scanned_pdf),
            "attestation": _ACCEPTED,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["reason"] == "pdf_no_extractable_text"
    # Nothing was stored — a rejected source never became a source.
    assert _stored_sources(migrated_instance.engine, store_id) == []


def test_attested_url_is_fetched_at_most_once(wired_app, migrated_instance):
    client, csrf, store_id = _bootstrap(wired_app, "src-url@app.example")
    url = "https://acme-parts.com/products/widget-3000"
    # Stage the one response on the app's recording fetcher (no real egress).
    wired_app.state.source_fetcher_backing.register(url, _JSONLD_PAGE)

    r = client.post(
        f"/stores/{store_id}/sources",
        json={"kind": "url", "url": url, "attestation": _ACCEPTED},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["outcome"] == "ingested"
    assert body["extractor"] == "jsonld"
    assert body["fields"]["name"] == "Acme Widget 3000"

    # Fetched exactly once — no second request, no sitemap, no discovery.
    assert wired_app.state.source_fetcher.request_log == (url,)
    assert _stored_sources(migrated_instance.engine, store_id)[0].kind == "url"
