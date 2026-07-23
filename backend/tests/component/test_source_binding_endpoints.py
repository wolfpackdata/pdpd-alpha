"""Field binding — the M8 unit 2 acceptance flow, end to end (spec 01 §16.3, ADR 0003, issue #97).

Over a wired app + real Postgres, the issue's acceptance as observable behavior:

* With **no** metafield designated, the binding path reads **zero** metafields — discovery is full,
  ``admitted`` is empty. Designating one address admits exactly it; the others stay unread. Asserted
  on what the binding path *consumes* (the context endpoint), not the picker.
* A usable source yields proposals the user confirms **one or two at a time**; a confirmed binding
  persists. Binding writes only to a **user-mapped**, **writable** field — the title is refused, an
  unmapped field is refused, a fact the source lacks is refused — each a machine code, not a
  sentence. The title is also never *reported* as bindable nor named to the model, on the required
  ``title_readonly`` mapping every onboarded store carries.
* The user marks which source is the manufacturer, and it persists.
"""

from __future__ import annotations

import base64
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.binding import BindingAskCache
from pdpd.db.models.sources import ExternalSource
from pdpd.db.models.usage import UsageEvent
from pdpd.db.session import build_sessionmaker
from pdpd.sources.attestation import ATTESTATION_VERSION
from pdpd.sources.binding import BINDING_OPERATION
from pdpd.sources.config import USABILITY_CONFIG_FILE

pytestmark = pytest.mark.component

_ACCEPTED = {"accepted": True, "version": ATTESTATION_VERSION}
# A single-row sheet → a source-level MPN identifier the binder can relate (spec 01 §16.3).
_CSV = b"Name,MPN\nAcme Widget 3000,AW-3000\n"
# A real manufacturer export: many rows, no source-level identifiers, every fact in a column —
# ADR 0004's *preferred* source kind, and the shape issue #97 names ("part number, fit/inclusions,
# missing spec metadata").
_MULTI_ROW_CSV = (
    b"Name,MPN,Material,Fitment,In The Box\n"
    b"Widget 3000,AW-3000,6061 aluminium,2015-2020 models,cable and manual\n"
    b"Widget 4000,AW-4000,stainless steel,2021+ models,cable only\n"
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


def _ingest_bytes(client: TestClient, store_id: str, csrf: str, raw: bytes, name: str) -> dict:
    r = client.post(
        f"/stores/{store_id}/sources",
        json={
            "kind": "spreadsheet",
            "attestation": _ACCEPTED,
            "content_base64": base64.b64encode(raw).decode("ascii"),
            "filename": name,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    return r.json()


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
    # ...and the admission is *consumed*: `bullets` only becomes a target binding may propose
    # because the metafield behind it was designated and admitted.
    assert body["bindable_fields"] == []
    assert ctx2["bindable_fields"] == ["bullets"]


def test_a_native_mapping_designates_nothing_and_is_still_bindable(wired_app):
    # The dotted-native regression, through the app: `seo.description` is a *native* Shopify field.
    # Mapping it must designate no metafield — and must still leave `seo_description` bindable.
    client, csrf, store_id, source_id = _bootstrap(wired_app, "native@app.example")
    assert _map(client, store_id, "seo_description", "seo.description", csrf).status_code == 200

    ctx = client.get(f"/stores/{store_id}/sources/{source_id}/binding/context").json()
    assert ctx["discovered_count"] >= 2
    assert ctx["admitted"] == []  # a native address designates zero metafields
    assert ctx["bindable_fields"] == ["seo_description"]


def test_a_designated_metafield_the_platform_will_not_serve_is_not_bindable(wired_app):
    # Designated but neither discovered nor backed by a manual value → admission refuses it, so
    # binding may not propose writing into a metafield pdpd cannot read.
    client, csrf, store_id, source_id = _bootstrap(wired_app, "unserved@app.example")
    assert _map(client, store_id, "bullets", "specs.not_served_here", csrf).status_code == 200

    ctx = client.get(f"/stores/{store_id}/sources/{source_id}/binding/context").json()
    assert ctx["admitted"] == []
    assert ctx["bindable_fields"] == []

    proposals = client.get(f"/stores/{store_id}/sources/{source_id}/binding/proposals").json()
    assert proposals["proposals"] == []  # no admitted target → nothing actionable to propose


def test_the_required_title_mapping_is_never_reported_or_prompted_as_bindable(
    wired_app, migrated_instance
):
    """Hard constraint 2 at the *reporting* and *prompting* layers, on the shape every store has.

    ``title_readonly`` is the one mapping onboarding requires and ``title`` is a native Shopify
    address, so an unfiltered bindable set named the read-only title in two merchant-visible places
    at once: ``bindable_fields`` (which D-023 clients render as "fields you can bind") and the
    ``allowed_fields`` of the prompt, under a system message saying those are the only allowed
    names. Asserted on the endpoint payload *and* on the prompt read back out of Postgres.
    """
    client, csrf, store_id, source_id = _bootstrap(wired_app, "titlebind@app.example")
    assert _map(client, store_id, "title_readonly", "title", csrf).status_code == 200
    assert _map(client, store_id, "description", "descriptionHtml", csrf).status_code == 200

    ctx = client.get(f"/stores/{store_id}/sources/{source_id}/binding/context").json()
    assert ctx["bindable_fields"] == ["description"]  # the title is mapped, and still not bindable

    proposals = client.get(f"/stores/{store_id}/sources/{source_id}/binding/proposals").json()
    assert {p["pdp_field"] for p in proposals["proposals"]} == {"description"}

    # The exact question the gateway was asked, out of the cache column — not an API echo.
    with build_sessionmaker(migrated_instance.engine)() as db:
        prompts = list(db.scalars(select(BindingAskCache.prompt)))
    assert prompts, "the ambiguous `Name` fact should have produced one cached ask"
    for prompt in prompts:
        assert json.loads(prompt)["allowed_fields"] == ["description"]
        assert "title" not in prompt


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


# --- a multi-row spreadsheet's columns are bindable facts -------------------------------------
def test_a_multi_row_manufacturer_sheet_yields_proposals(wired_app):
    """The preferred source kind, end to end: many rows, no `fields`, every fact in a column.

    Reading only `fields`/`identifiers` made a real manufacturer export propose **nothing** — the
    part number, the fitment and the spec metadata issue #97 names were all unreachable.
    """
    client = TestClient(wired_app)
    csrf = _signup(client, "sheet@app.example")
    store_id = _connect(client, csrf)
    body = _ingest_bytes(client, store_id, csrf, _MULTI_ROW_CSV, "export.csv")
    source_id = body["source_id"]
    assert body["row_count"] == 2 and body["fields"] == {} and body["identifiers"] == {}

    assert _map(client, store_id, "description", "descriptionHtml", csrf).status_code == 200
    assert _map(client, store_id, "bullets", "specs.material", csrf).status_code == 200

    first = client.get(f"/stores/{store_id}/sources/{source_id}/binding/proposals").json()
    assert [p["source_key"] for p in first["proposals"]] == ["MPN", "Name"]
    assert first["proposals"][0]["rationale_code"] == "identifier_fills_gap"
    assert first["proposals"][0]["value_preview"] == "AW-3000"

    for proposal in first["proposals"]:
        r = client.post(
            f"/stores/{store_id}/sources/{source_id}/bindings",
            json={"source_key": proposal["source_key"], "pdp_field": proposal["pdp_field"]},
            headers={"X-CSRF-Token": csrf},
        )
        assert r.status_code == 200, r.text

    second = client.get(f"/stores/{store_id}/sources/{source_id}/binding/proposals").json()
    by_key = {p["source_key"]: p for p in second["proposals"]}
    assert set(by_key) == {"Material", "Fitment"}
    assert by_key["Fitment"]["pdp_field"] == "bullets"
    assert by_key["Fitment"]["rationale_code"] == "inclusions_to_bullets"
    assert by_key["Material"]["value_preview"] == "6061 aluminium"

    # And a column fact is confirmable — the confirm guard reads the same fact definition.
    r = client.post(
        f"/stores/{store_id}/sources/{source_id}/bindings",
        json={"source_key": "Fitment", "pdp_field": "bullets"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text


# --- "one or two at a time" is a cap at the boundary, not a default --------------------------
def test_the_proposal_batch_cannot_be_widened_over_http(wired_app):
    client, csrf, store_id, source_id = _bootstrap(wired_app, "cap@app.example")
    assert _map(client, store_id, "description", "descriptionHtml", csrf).status_code == 200

    over = client.get(f"/stores/{store_id}/sources/{source_id}/binding/proposals?limit=999")
    assert over.status_code == 422  # refused at the boundary, not silently honored
    assert (
        client.get(f"/stores/{store_id}/sources/{source_id}/binding/proposals?limit=0").status_code
        == 422
    )

    ok = client.get(f"/stores/{store_id}/sources/{source_id}/binding/proposals?limit=2")
    assert ok.status_code == 200
    assert len(ok.json()["proposals"]) <= 2


# --- the model tier is metered and cached ----------------------------------------------------
def _ask_events(engine, store_id: str) -> list[UsageEvent]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(UsageEvent).where(
                    UsageEvent.store_id == store_id,
                    UsageEvent.operation == BINDING_OPERATION,
                )
            )
        )


def test_the_binding_ask_is_metered_once_and_then_cached(wired_app, migrated_instance):
    """A model call on the proposal path lands on the usage stream, and a refresh costs nothing.

    Before: the ask fired on *every* fetch, unrecorded and uncached, and could not change the
    output — real per-page-refresh spend no surface recorded at all. The ``usage_event`` this
    asserts is a **record**, not a gate: D-022's caps read the credit ledger, which this path does
    not write.
    """
    client, csrf, store_id, source_id = _bootstrap(wired_app, "meter@app.example")

    # Nothing mapped → nothing to propose → no model call at all.
    empty = client.get(f"/stores/{store_id}/sources/{source_id}/binding/proposals").json()
    assert empty["proposals"] == []
    assert _ask_events(migrated_instance.engine, store_id) == []

    assert _map(client, store_id, "description", "descriptionHtml", csrf).status_code == 200
    first = client.get(f"/stores/{store_id}/sources/{source_id}/binding/proposals").json()
    assert [p["source_key"] for p in first["proposals"]] == ["mpn", "Name"]
    # `mpn` is recognized for free; `Name` is the ambiguous middle → exactly one metered call.
    events = _ask_events(migrated_instance.engine, store_id)
    assert len(events) == 1
    assert events[0].kind == "model_call"
    assert events[0].attributes["model_tier"] == "source-field-binding"

    # Refreshing the screen asks the same question — the cache answers it.
    again = client.get(f"/stores/{store_id}/sources/{source_id}/binding/proposals").json()
    assert again["proposals"] == first["proposals"]
    assert len(_ask_events(migrated_instance.engine, store_id)) == 1

    # The provenance is recorded per proposal (the stub cannot resolve, so: the heuristic).
    assert {p["decided_by"] for p in first["proposals"]} == {"heuristic"}


# --- the usability calibration reaches the running app ---------------------------------------
def test_the_instance_usability_config_changes_what_the_app_ingests(migrated_instance):
    """The config seam, from the file to the running application (issue #97).

    Retuning the judge is editing this instance's ``config/source-usability.json`` — not editing a
    constant and redeploying. The same sheet is ingested under the defaults and flagged for review
    under a stricter file.
    """
    from pdpd.app.factory import create_app

    sheet = b"Colour,Size\nred,large\nblue,small\n"  # two named columns, no identifiers, no prose

    lenient = TestClient(
        create_app(
            migrated_instance.config,
            engine=migrated_instance.engine,
            seams=migrated_instance.seams,
        )
    )
    csrf = _signup(lenient, "calib-a@app.example")
    store_id = _connect(lenient, csrf)
    assert _ingest_bytes(lenient, store_id, csrf, sheet, "a.csv")["outcome"] == "ingested"

    config_path = migrated_instance.config.config_dir / USABILITY_CONFIG_FILE
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text('{"min_named_columns": 9}', encoding="utf-8")
    try:
        strict = TestClient(
            create_app(
                migrated_instance.config,
                engine=migrated_instance.engine,
                seams=migrated_instance.seams,
            )
        )
        csrf2 = _signup(strict, "calib-b@app.example")
        store2 = _connect(strict, csrf2)
        out = _ingest_bytes(strict, store2, csrf2, sheet, "b.csv")
        assert out["outcome"] == "needs_review"
    finally:
        config_path.unlink(missing_ok=True)
