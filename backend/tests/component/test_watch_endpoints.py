"""Component: the recurring-source HTTP surface (issue #98, spec 01 §16.4–16.5, spec 06).

Over a wired app + real Postgres: attach a source to a PDP, place a watch, flesh out a PDP from a
bound source, apply a surgical supersession to the WIP, run the on-demand check, and read the digest
inbox. Every refusal is a machine code, never a sentence (D-023).

Counterfactual (recorded in the build report): removing the ``MAX_SOURCES_PER_PDP`` guard makes
``test_a_third_source_on_one_pdp_is_refused_with_a_code`` fail; dropping ``already_bound``/binding
filtering in :func:`~pdpd.sources.fleshout.bound_facts` makes
``test_flesh_out_uses_only_confirmed_bindings`` fail (unbound facts appear in the body).
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from seed import seed_connected_store
from sqlalchemy import select

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.catalog import css as css_mod
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.jobs import Job
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.sources.attestation import ATTESTATION_VERSION

pytestmark = pytest.mark.component

_ACCEPTED = {"accepted": True, "version": ATTESTATION_VERSION}
_SOURCE_URL = "https://acme-manufacturing.example/products/widget-3000"
_STYLESHEET = ".prose{color:#111}"
_LIVE_BODY = '<p class="prose">Acme Widget AW-3000 — honest. Part AW-3000.</p>'
_PAGE = (
    "<html><head>"
    '<script type="application/ld+json">'
    '{"@type":"Product","name":"Widget 3000","mpn":"AW-3000","description":"A widget.",'
    '"material":"6061 aluminium"}'
    "</script></head><body><h1>Widget 3000</h1></body></html>"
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


def _seed_pdp(engine, store_id: str, blobs) -> uuid.UUID:
    with build_sessionmaker(engine)() as db:
        sid = uuid.UUID(store_id)
        pdp = Pdp(store_id=sid, platform_product_id="prod-1", url="https://seed.example/p/1")
        db.add(pdp)
        db.flush()
        db.add(
            PdpVersion(
                store_id=sid,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": _LIVE_BODY}),
                fields={"description": _LIVE_BODY},
                kind="baseline",
                provenance="pdpd_push",
            )
        )
        css_mod.ingest_uploaded_css(db, sid, blobs, [_STYLESHEET])
        db.commit()
        return pdp.id


def _ingest(client: TestClient, app, store_id: str, csrf: str) -> str:
    app.state.source_fetcher_backing.register(_SOURCE_URL, _PAGE)
    r = client.post(
        f"/stores/{store_id}/sources",
        json={"kind": "url", "attestation": _ACCEPTED, "url": _SOURCE_URL},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    return r.json()["source_id"]


def _map_description(client: TestClient, store_id: str, csrf: str) -> None:
    r = client.put(
        f"/stores/{store_id}/field-mappings/description",
        json={"platform_address": "descriptionHtml"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code in (200, 201), r.text


def _setup(wired_app, migrated_instance, email: str):
    client = TestClient(wired_app)
    csrf = _signup(client, email)
    store_id = _connect(client, csrf)
    _map_description(client, store_id, csrf)
    pdp_id = _seed_pdp(migrated_instance.engine, store_id, migrated_instance.seams.blobs)
    source_id = _ingest(client, wired_app, store_id, csrf)
    return client, csrf, store_id, str(pdp_id), source_id


# --- links + watch placement --------------------------------------------------------------------
def test_a_source_is_attached_to_a_pdp_and_a_watch_is_placed(wired_app, migrated_instance):
    client, csrf, store_id, pdp_id, source_id = _setup(wired_app, migrated_instance, "w1@x.example")

    r = client.post(
        f"/stores/{store_id}/sources/{source_id}/pdps",
        json={"pdp_id": pdp_id},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    assert r.json()["pdp_ids"] == [pdp_id]

    r = client.put(
        f"/stores/{store_id}/sources/{source_id}/watch",
        json={"preset": "quarterly", "day_of_month": 12, "anchor_month": 2},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    watch = r.json()
    assert watch["preset"] == "quarterly"
    assert watch["day_of_month"] == 12 and watch["anchor_month"] == 2
    assert watch["enabled"] is True
    # Seeded with the source's current hash — the first tick on an unchanged source is a no-op.
    assert watch["last_content_hash"]

    listed = client.get(f"/stores/{store_id}/watches").json()["watches"]
    assert [w["id"] for w in listed] == [watch["id"]]

    paused = client.patch(
        f"/stores/{store_id}/watches/{watch['id']}",
        json={"enabled": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert paused.status_code == 200 and paused.json()["enabled"] is False


def test_a_preset_outside_the_three_is_refused_at_the_boundary(wired_app, migrated_instance):
    client, csrf, store_id, _pdp, source_id = _setup(wired_app, migrated_instance, "w2@x.example")
    r = client.put(
        f"/stores/{store_id}/sources/{source_id}/watch",
        json={"preset": "weekly", "day_of_month": 1},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 422, r.text  # the presets are fixed — there is no custom interval

    r = client.put(
        f"/stores/{store_id}/sources/{source_id}/watch",
        json={"preset": "monthly", "day_of_month": 31},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 422, "placement past the 28th is refused, not silently clamped"


def test_a_third_source_on_one_pdp_is_refused_with_a_code(wired_app, migrated_instance):
    client, csrf, store_id, pdp_id, source_id = _setup(wired_app, migrated_instance, "w3@x.example")
    second_url = "https://acme-manufacturing.example/products/widget-4000"
    third_url = "https://acme-manufacturing.example/products/widget-5000"
    for url, mpn in ((second_url, "AW-4000"), (third_url, "AW-5000")):
        wired_app.state.source_fetcher_backing.register(url, _PAGE.replace("AW-3000", mpn))
        r = client.post(
            f"/stores/{store_id}/sources",
            json={"kind": "url", "attestation": _ACCEPTED, "url": url},
            headers={"X-CSRF-Token": csrf},
        )
        assert r.status_code == 200, r.text

    ids = [source_id]
    for url in (second_url, third_url):
        listed = client.post(
            f"/stores/{store_id}/sources",
            json={"kind": "url", "attestation": _ACCEPTED, "url": url},
            headers={"X-CSRF-Token": csrf},
        )
        ids.append(listed.json()["source_id"])

    for sid in ids[:2]:
        r = client.post(
            f"/stores/{store_id}/sources/{sid}/pdps",
            json={"pdp_id": pdp_id},
            headers={"X-CSRF-Token": csrf},
        )
        assert r.status_code == 200, r.text

    r = client.post(
        f"/stores/{store_id}/sources/{ids[2]}/pdps",
        json={"pdp_id": pdp_id},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 422
    assert r.json()["detail"] == {"reason": "too_many_sources"}


# --- flesh out ------------------------------------------------------------------------------------
def test_flesh_out_uses_only_confirmed_bindings(wired_app, migrated_instance):
    client, csrf, store_id, pdp_id, source_id = _setup(wired_app, migrated_instance, "w4@x.example")

    # No binding yet: the turn runs, but there is nothing to add — and pdpd says so rather than
    # inventing manufacturer detail.
    assert client.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/load").status_code == 200
    r = client.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/flesh-out",
        json={"source_id": source_id},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    assert r.json()["facts_used"] == 0
    assert "6061 aluminium" not in r.json()["body"]

    # Confirm one binding, then flesh out again: exactly that fact lands.
    r = client.post(
        f"/stores/{store_id}/sources/{source_id}/bindings",
        json={"source_key": "mpn", "pdp_field": "description"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text

    r = client.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/flesh-out",
        json={"source_id": source_id},
        headers={"X-CSRF-Token": csrf},
    )
    body = r.json()
    assert body["status"] == "applied"
    assert body["facts_used"] == 1
    assert "mpn: AW-3000" in body["body"]
    assert "material" not in body["body"], "an unbound fact is never used"


def test_flesh_out_produces_a_wip_and_never_a_version(wired_app, migrated_instance):
    client, csrf, store_id, pdp_id, source_id = _setup(wired_app, migrated_instance, "w5@x.example")
    client.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/load")
    client.post(
        f"/stores/{store_id}/sources/{source_id}/bindings",
        json={"source_key": "mpn", "pdp_field": "description"},
        headers={"X-CSRF-Token": csrf},
    )
    client.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/flesh-out",
        json={"source_id": source_id},
        headers={"X-CSRF-Token": csrf},
    )

    with build_sessionmaker(migrated_instance.engine)() as db:
        versions = list(
            db.scalars(select(PdpVersion).where(PdpVersion.pdp_id == uuid.UUID(pdp_id)))
        )
    assert [v.kind for v in versions] == ["baseline"], "a flesh-out forks no version by itself"

    # The undo stack carries it, like any turn.
    undo = client.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/undo", headers={"X-CSRF-Token": csrf}
    )
    assert undo.status_code == 200 and undo.json()["undone"] is True
    assert "mpn: AW-3000" not in undo.json()["body"]


# --- supersede ----------------------------------------------------------------------------------
def test_the_supersede_endpoint_edits_the_wip_surgically_and_is_undoable(
    wired_app, migrated_instance
):
    client, csrf, store_id, pdp_id, _source = _setup(wired_app, migrated_instance, "w6@x.example")
    client.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/load")

    r = client.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/supersede",
        json={"old_part_number": "AW-3000", "new_part_number": "AW-3100"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["changed"] is True
    assert out["replacements"] == 2
    assert out["previous_part_numbers"] == ["AW-3000"]
    assert "AW-3100" in out["body"] and "Previous part numbers: AW-3000" in out["body"]

    # The response is an echo of a pure function; what matters is that the WIP row moved. Read it
    # back from the session rather than trusting the echo. (Counterfactual: neutering the
    # ``if result.changed:`` write in the supersede route leaves every assertion above green and
    # fails from here down.)
    reloaded = client.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/load")
    assert reloaded.status_code == 200, reloaded.text
    assert reloaded.json()["body"] == out["body"], "the supersession persisted to the WIP"
    assert reloaded.json()["turn_count"] == 1, "it counts as a turn"
    assert reloaded.json()["undo_available"] is True
    with build_sessionmaker(migrated_instance.engine)() as db:
        wip = db.scalar(select(WipState).where(WipState.pdp_id == uuid.UUID(pdp_id)))
        assert wip is not None
        assert wip.current_fields["description"] == out["body"]
        assert len(wip.undo_stack) == 1

    undo = client.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/undo", headers={"X-CSRF-Token": csrf}
    )
    assert undo.status_code == 200, undo.text
    assert undo.json()["undone"] is True, "there was a real edit on the stack to undo"
    assert undo.json()["body"] == _LIVE_BODY, "a supersession joins the undo stack like any turn"
    after = client.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/load")
    assert after.json()["body"] == _LIVE_BODY, "and the undo persisted too"


def test_superseding_a_number_the_page_lacks_says_so_and_changes_nothing(
    wired_app, migrated_instance
):
    client, csrf, store_id, pdp_id, _source = _setup(wired_app, migrated_instance, "w7@x.example")
    client.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/load")

    r = client.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/supersede",
        json={"old_part_number": "ZZ-9", "new_part_number": "ZZ-10"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200
    assert r.json() == {
        "changed": False,
        "body": _LIVE_BODY,
        "replacements": 0,
        "previous_part_numbers": [],
        "reason": "part_number_absent",
    }


def test_supersede_without_an_editing_session_is_a_machine_code(wired_app, migrated_instance):
    client, csrf, store_id, pdp_id, _source = _setup(wired_app, migrated_instance, "w8@x.example")
    r = client.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/supersede",
        json={"old_part_number": "AW-3000", "new_part_number": "AW-3100"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 404
    assert r.json()["detail"] == {"reason": "no_editing_session"}


# --- check now + the digest inbox -----------------------------------------------------------------
def test_the_single_check_now_runs_inline_and_reports_no_detection(wired_app, migrated_instance):
    client, csrf, store_id, pdp_id, source_id = _setup(wired_app, migrated_instance, "w9@x.example")
    client.post(
        f"/stores/{store_id}/sources/{source_id}/pdps",
        json={"pdp_id": pdp_id},
        headers={"X-CSRF-Token": csrf},
    )
    watch_id = client.put(
        f"/stores/{store_id}/sources/{source_id}/watch",
        json={"preset": "monthly", "day_of_month": 15},
        headers={"X-CSRF-Token": csrf},
    ).json()["id"]

    r = client.post(
        f"/stores/{store_id}/watches/{watch_id}/check-now", headers={"X-CSRF-Token": csrf}
    )
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["checked"] == 1 and run["detections"] == 0
    assert run["notification_id"] is None and run["entries"] == []
    assert client.get(f"/stores/{store_id}/notifications").json() == {
        "unread": 0,
        "notifications": [],
    }


def test_a_changed_source_shows_up_in_the_digest_inbox_and_can_be_read(
    wired_app, migrated_instance
):
    client, csrf, store_id, pdp_id, source_id = _setup(
        wired_app, migrated_instance, "w10@x.example"
    )
    client.post(
        f"/stores/{store_id}/sources/{source_id}/pdps",
        json={"pdp_id": pdp_id},
        headers={"X-CSRF-Token": csrf},
    )
    client.post(
        f"/stores/{store_id}/sources/{source_id}/bindings",
        json={"source_key": "mpn", "pdp_field": "description"},
        headers={"X-CSRF-Token": csrf},
    )
    watch_id = client.put(
        f"/stores/{store_id}/sources/{source_id}/watch",
        json={"preset": "monthly", "day_of_month": 15},
        headers={"X-CSRF-Token": csrf},
    ).json()["id"]

    # The manufacturer changed the page.
    wired_app.state.source_fetcher_backing.register(
        _SOURCE_URL, _PAGE.replace("6061 aluminium", "316 stainless")
    )
    run = client.post(
        f"/stores/{store_id}/watches/{watch_id}/check-now", headers={"X-CSRF-Token": csrf}
    ).json()
    assert run["detections"] == 1
    assert run["entries"][0]["outcome"] == "drafted"

    inbox = client.get(f"/stores/{store_id}/notifications").json()
    assert inbox["unread"] == 1
    note = inbox["notifications"][0]
    assert note["kind"] == "watch_digest"
    assert note["payload"]["entries"][0]["pdp_id"] == pdp_id
    # The payload is codes and ids — no server-authored sentence for a merchant (D-023). It also
    # carries the measured ``checked`` denominator the digest quotes (issue #112, D-024), so the
    # exact key set includes it.
    assert set(note["payload"]) == {"trigger", "ran_at", "checked", "detections", "entries"}

    read = client.post(
        f"/stores/{store_id}/notifications/{note['id']}/read", headers={"X-CSRF-Token": csrf}
    )
    assert read.status_code == 200 and read.json()["read_at"] is not None
    assert client.get(f"/stores/{store_id}/notifications").json()["unread"] == 0


def test_a_detection_with_nothing_bound_drafts_nothing_and_says_why(wired_app, migrated_instance):
    """A source can change without pdpd having been told any of it matters. That is not a draft."""
    client, csrf, store_id, pdp_id, source_id = _setup(
        wired_app, migrated_instance, "w13@x.example"
    )
    client.post(
        f"/stores/{store_id}/sources/{source_id}/pdps",
        json={"pdp_id": pdp_id},
        headers={"X-CSRF-Token": csrf},
    )
    watch_id = client.put(
        f"/stores/{store_id}/sources/{source_id}/watch",
        json={"preset": "monthly", "day_of_month": 15},
        headers={"X-CSRF-Token": csrf},
    ).json()["id"]

    wired_app.state.source_fetcher_backing.register(
        _SOURCE_URL, _PAGE.replace("6061 aluminium", "316 stainless")
    )
    run = client.post(
        f"/stores/{store_id}/watches/{watch_id}/check-now", headers={"X-CSRF-Token": csrf}
    ).json()

    assert run["detections"] == 1, "the source did change"
    assert run["entries"][0]["outcome"] == "no_change_to_body"
    assert run["entries"][0]["draft_version_id"] is None
    with build_sessionmaker(migrated_instance.engine)() as db:
        kinds = [
            v.kind
            for v in db.scalars(select(PdpVersion).where(PdpVersion.pdp_id == uuid.UUID(pdp_id)))
        ]
    assert kinds == ["baseline"], "no draft was forked for a body that did not change"


def test_the_bulk_check_now_enqueues_one_watch_job(wired_app, migrated_instance):
    client, csrf, store_id, _pdp, source_id = _setup(wired_app, migrated_instance, "w11@x.example")
    watch_id = client.put(
        f"/stores/{store_id}/sources/{source_id}/watch",
        json={"preset": "semiannual", "day_of_month": 1, "anchor_month": 6},
        headers={"X-CSRF-Token": csrf},
    ).json()["id"]

    r = client.post(f"/stores/{store_id}/watches/check-now", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200, r.text
    assert r.json()["watch_ids"] == [watch_id]

    with build_sessionmaker(migrated_instance.engine)() as db:
        job = db.get(Job, uuid.UUID(r.json()["job_id"]))
        assert job is not None
        assert job.kind == "watch" and job.state == "pending"
        assert job.payload["trigger"] == "on_demand"
        assert job.payload["watch_ids"] == [watch_id]


def test_an_unknown_watch_id_is_a_404(wired_app, migrated_instance):
    """An id this store does not own — here, one that exists nowhere — is not found, not a 500."""
    client, csrf, store_id, _pdp, _source = _setup(wired_app, migrated_instance, "w12@x.example")
    r = client.patch(
        f"/stores/{store_id}/watches/{uuid.uuid4()}",
        json={"enabled": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 404
    assert r.json()["detail"] == {"reason": "watch_not_found"}


def test_linking_another_stores_pdp_is_a_404_and_attaches_nothing(wired_app, migrated_instance):
    """Store is the tenant boundary on **both** ends of the link, over HTTP as in the service.

    A real second tenant, with a real page. Membership in one store is not permission to name
    another store's ``pdp_id`` — and the link route validated only the source before this test.
    """
    client, csrf, store_id, _pdp, source_id = _setup(wired_app, migrated_instance, "w14@x.example")
    victim = seed_connected_store(migrated_instance.engine, email="w14-victim@other.example")
    victim_pdp_id = _seed_pdp(
        migrated_instance.engine, str(victim.store_id), migrated_instance.seams.blobs
    )

    r = client.post(
        f"/stores/{store_id}/sources/{source_id}/pdps",
        json={"pdp_id": str(victim_pdp_id)},
        headers={"X-CSRF-Token": csrf},
    )

    assert r.status_code == 404, r.text
    assert r.json()["detail"] == {"reason": "pdp_not_found"}
    assert client.get(f"/stores/{store_id}/sources/{source_id}/pdps").json()["pdp_ids"] == []
