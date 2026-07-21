"""Component: the bulk API — the autosave, the evidence gate, and the bucket surface (#75).

Driven over real HTTP against a real cluster. The load-bearing test here is
:func:`test_no_route_moves_a_run_out_of_pending_evidence`: it walks **every mutating route on the
bulk surface** against a run that has no evidence and asserts that none of them advances its state.
The gate is meant to be un-bypassable, so the test is written as an attempt to bypass it rather
than as a check of the one route that enforces it.

The rest covers the surface's promises: the autosave is always there and always one; a named save
carries the exemplar as a reference; the run report shows the rule **re-resolved now** beside **the
scope the run itself was approved over** — editing the autosave underneath an open run moves
neither the target set nor the reported diff, and a selection that has grown past the approval
refuses to start until it is confirmed; buckets come back derived, disjoint and ordered, and a
reorder is a permutation or a 422 — and only before the run starts, after which the order is the
work queue and the route answers 409.

Two per-route guards are walked the same way the CSRF one is, because prose is not a test: every
mutating route is refused on the **mobile** surface (and every read is *not*, so the activity view
still works), and the evidence route refuses a re-verification that names a different page.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.db.models.bulk import BulkRun
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.identity import Store, StoreUser, User
from pdpd.db.models.versions import PdpVersion
from pdpd.stores.bulk_buckets import DIMENSION_LABELS

pytestmark = pytest.mark.component


def _signup(wired_app, email):
    client = TestClient(wired_app)
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return client, r.json()["user_id"], r.json()["csrf_token"]


@pytest.fixture
def scenario(wired_app, db_session):
    """An admin on a store with four *fixture* products, one of them published live.

    The four pages are real products of the mock platform's recorded fixture, so bucket derivation
    reads the taxonomy through the adapter exactly as it would in production rather than against a
    hand-written double. Their tags give three natural buckets (``brakes`` ×2, ``filters``,
    ``air``), and their templates differ, so the rising-uncertainty order has something to measure.
    """
    client, _user_id, csrf = _signup(wired_app, "bulk-admin@example.com")
    outsider, _outsider_id, _ = _signup(wired_app, "bulk-outsider@example.com")

    admin = db_session.scalar(select(User).where(User.email == "bulk-admin@example.com"))
    store = Store(account_id=admin.account_id, platform="shopify", name="Bulk Store")
    db_session.add(store)
    db_session.flush()
    db_session.add(StoreUser(store_id=store.id, user_id=admin.id, role="admin"))

    pdps = []
    for index, template in enumerate(("pagefly", None, "pagefly", None)):
        pdp = Pdp(
            store_id=store.id,
            platform_product_id=f"gid://shopify/Product/{1000 + index}",
            sku=f"B-{index}",
            title=f"Bulk product {index}",
            url=f"https://bulk.example/products/b-{index}",
            template_ref=template,
        )
        db_session.add(pdp)
        db_session.flush()
        pdps.append(pdp)

    exemplar = PdpVersion(
        store_id=store.id,
        pdp_id=pdps[0].id,
        content_hash="e" * 64,
        fields={"description": "the evidence page"},
        kind="published",
        provenance="pdpd_push",
    )
    db_session.add(exemplar)
    db_session.commit()

    return {
        "client": client,
        "outsider": outsider,
        "csrf": csrf,
        "store_id": str(store.id),
        "pdp_ids": [str(p.id) for p in pdps],
        "exemplar_version_id": str(exemplar.id),
        "db": db_session,
    }


def _headers(scenario):
    return {"X-CSRF-Token": scenario["csrf"]}


def _put_autosave(scenario, rule, exemplar=None):
    body = {"rule": rule}
    if exemplar is not None:
        body["exemplar_version_id"] = exemplar
    return scenario["client"].put(
        f"/stores/{scenario['store_id']}/bulk/autosave", json=body, headers=_headers(scenario)
    )


def _open_run(scenario, action_id):
    return scenario["client"].post(
        f"/stores/{scenario['store_id']}/bulk-runs",
        json={"saved_bulk_action_id": action_id},
        headers=_headers(scenario),
    )


# --- the autosave -------------------------------------------------------------------------------
def test_autosave_is_absent_then_always_present_and_always_one(scenario):
    store = scenario["store_id"]
    assert scenario["client"].get(f"/stores/{store}/bulk/autosave").json() is None

    first = _put_autosave(scenario, {"kind": "catalog"})
    assert first.status_code == 200, first.text
    assert first.json()["snapshot_size"] == 4

    second = _put_autosave(scenario, {"kind": "title_pattern", "value": "product 1"})
    assert second.status_code == 200, second.text
    assert second.json()["id"] == first.json()["id"], "one autosave, updated in place"
    assert second.json()["snapshot_size"] == 1

    listed = scenario["client"].get(f"/stores/{store}/bulk/saved-actions").json()
    assert [row["status"] for row in listed] == ["autosave"]


def test_an_unknown_selection_kind_is_a_422(scenario):
    r = _put_autosave(scenario, {"kind": "everything_please"})
    assert r.status_code == 422
    assert "unknown selection kind" in r.text


def test_a_collection_rule_pdpd_has_not_measured_is_refused_not_silently_empty(scenario):
    r = _put_autosave(scenario, {"kind": "collection", "value": "Sale"})
    assert r.status_code == 422
    assert "has not measured" in r.text


def test_promoting_the_autosave_keeps_it_and_stores_the_exemplar_as_a_reference(scenario):
    store = scenario["store_id"]
    _put_autosave(scenario, {"kind": "catalog"}, exemplar=scenario["exemplar_version_id"])

    promoted = scenario["client"].post(
        f"/stores/{store}/bulk/saved-actions",
        json={"label": "Winter refresh"},
        headers=_headers(scenario),
    )
    assert promoted.status_code == 201, promoted.text
    body = promoted.json()
    assert body["status"] == "named" and body["label"] == "Winter refresh"
    assert body["exemplar_version_id"] == scenario["exemplar_version_id"]
    # A reference: the version's content is nowhere in the response.
    assert "the evidence page" not in promoted.text

    saved = scenario["client"].get(f"/stores/{store}/bulk/saved-actions").json()
    statuses = sorted(row["status"] for row in saved)
    assert statuses == ["autosave", "named"]


def test_a_non_member_cannot_read_or_write_the_bulk_surface(scenario):
    store = scenario["store_id"]
    assert scenario["outsider"].get(f"/stores/{store}/bulk/autosave").status_code == 403
    assert (
        scenario["outsider"]
        .put(f"/stores/{store}/bulk/autosave", json={"rule": {"kind": "catalog"}})
        .status_code
        == 403
    )


# --- the evidence gate ---------------------------------------------------------------------------
def test_a_run_opens_in_pending_evidence_and_reports_why_it_cannot_fan_out(scenario):
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run = _open_run(scenario, action["id"])
    assert run.status_code == 201, run.text
    body = run.json()

    assert body["state"] == "pending_evidence"
    assert body["can_fan_out"] is False
    assert body["evidence"]["complete"] is False
    assert "verified by hand" in body["evidence"]["reason"]


def test_no_route_moves_a_run_out_of_pending_evidence(scenario):
    """Attempt **every** mutating bulk route against an un-evidenced run: none may advance it."""
    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    client, headers = scenario["client"], _headers(scenario)

    attempts = [
        client.post(f"/stores/{store}/bulk-runs/{run_id}/start", headers=headers),
        # Evidence without the explicit approval is not evidence.
        client.post(
            f"/stores/{store}/bulk-runs/{run_id}/evidence",
            json={"exemplar_version_id": scenario["exemplar_version_id"], "approved": False},
            headers=headers,
        ),
        # A version that never went live is not evidence either.
        client.post(
            f"/stores/{store}/bulk-runs/{run_id}/evidence",
            json={"exemplar_version_id": str(uuid.uuid4()), "approved": True},
            headers=headers,
        ),
        client.post(
            f"/stores/{store}/bulk-runs/{run_id}/scope",
            json={"confirmed": True},
            headers=headers,
        ),
        client.post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=headers),
        client.post(
            f"/stores/{store}/bulk-runs/{run_id}/buckets/order",
            json={"bucket_ids": []},
            headers=headers,
        ),
        client.post(
            f"/stores/{store}/bulk-runs",
            json={"saved_bulk_action_id": action["id"]},
            headers=headers,
        ),
    ]
    assert all(r.status_code != 500 for r in attempts), [r.status_code for r in attempts]

    scenario["db"].expire_all()
    run = scenario["db"].get(BulkRun, uuid.UUID(run_id))
    assert run.state == "pending_evidence"
    assert run.approved_by is None and run.verified_at is None
    assert client.get(f"/stores/{store}/bulk-runs/{run_id}").json()["can_fan_out"] is False


def test_approving_the_exemplar_opens_the_gate_and_start_moves_the_run(scenario):
    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]

    approved = scenario["client"].post(
        f"/stores/{store}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": scenario["exemplar_version_id"], "approved": True},
        headers=_headers(scenario),
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["state"] == "approved"
    assert approved.json()["can_fan_out"] is True
    assert approved.json()["evidence"]["stale"] is False

    started = scenario["client"].post(
        f"/stores/{store}/bulk-runs/{run_id}/start", headers=_headers(scenario)
    )
    assert started.status_code == 200, started.text
    assert started.json()["state"] == "running"


def test_evidence_that_has_changed_since_verification_reblocks_the_run(scenario):
    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    scenario["client"].post(
        f"/stores/{store}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": scenario["exemplar_version_id"], "approved": True},
        headers=_headers(scenario),
    )

    # The evidence page is published again — what was verified is no longer what is live.
    db = scenario["db"]
    old = db.get(PdpVersion, uuid.UUID(scenario["exemplar_version_id"]))
    old.live_until = old.live_from
    db.flush()
    db.add(
        PdpVersion(
            store_id=uuid.UUID(store),
            pdp_id=old.pdp_id,
            content_hash="f" * 64,
            fields={"description": "changed since you looked"},
            kind="published",
            provenance="pdpd_push",
        )
    )
    db.commit()

    report = scenario["client"].get(f"/stores/{store}/bulk-runs/{run_id}").json()
    assert report["evidence"]["stale"] is True
    assert report["can_fan_out"] is False

    blocked = scenario["client"].post(
        f"/stores/{store}/bulk-runs/{run_id}/start", headers=_headers(scenario)
    )
    assert blocked.status_code == 409
    assert "re-verify" in blocked.text


def test_stale_evidence_is_re_verified_through_the_same_route_and_the_run_then_starts(scenario):
    """The refusal above is satisfiable over HTTP — a stale run is re-openable, not bricked."""
    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    client, headers = scenario["client"], _headers(scenario)
    client.post(
        f"/stores/{store}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": scenario["exemplar_version_id"], "approved": True},
        headers=headers,
    )

    db = scenario["db"]
    old = db.get(PdpVersion, uuid.UUID(scenario["exemplar_version_id"]))
    old.live_until = old.live_from
    db.flush()
    replacement = PdpVersion(
        store_id=uuid.UUID(store),
        pdp_id=old.pdp_id,
        content_hash="7" * 64,
        fields={"description": "re-published, and looked at again"},
        kind="published",
        provenance="pdpd_push",
    )
    db.add(replacement)
    db.commit()
    assert client.get(f"/stores/{store}/bulk-runs/{run_id}").json()["can_fan_out"] is False

    re_verified = client.post(
        f"/stores/{store}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": str(replacement.id), "approved": True},
        headers=headers,
    )
    assert re_verified.status_code == 200, re_verified.text
    body = re_verified.json()
    assert body["evidence"]["stale"] is False
    assert body["evidence"]["exemplar_version_id"] == str(replacement.id)
    assert body["can_fan_out"] is True

    started = client.post(f"/stores/{store}/bulk-runs/{run_id}/start", headers=headers)
    assert started.status_code == 200, started.text
    assert started.json()["state"] == "running"


def test_re_verifying_a_run_whose_evidence_is_current_is_refused(scenario):
    """No back door: the re-verification path opens only for evidence pdpd has measured as stale."""
    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    client, headers = scenario["client"], _headers(scenario)
    client.post(
        f"/stores/{store}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": scenario["exemplar_version_id"], "approved": True},
        headers=headers,
    )

    db = scenario["db"]
    other = PdpVersion(
        store_id=uuid.UUID(store),
        pdp_id=uuid.UUID(scenario["pdp_ids"][1]),
        content_hash="8" * 64,
        fields={"description": "a different page entirely"},
        kind="published",
        provenance="pdpd_push",
    )
    db.add(other)
    db.commit()

    refused = client.post(
        f"/stores/{store}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": str(other.id), "approved": True},
        headers=headers,
    )
    assert refused.status_code == 409, refused.text
    assert "nothing to re-verify" in refused.text
    report = client.get(f"/stores/{store}/bulk-runs/{run_id}").json()
    assert report["evidence"]["exemplar_version_id"] == scenario["exemplar_version_id"]


def test_buckets_cannot_be_re_derived_once_the_run_is_running(scenario):
    """A running run's plan is the record of work in flight — the route refuses to replace it."""
    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    client, headers = scenario["client"], _headers(scenario)

    plan = client.post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=headers).json()
    ids = [b["id"] for b in plan["buckets"]]
    client.post(
        f"/stores/{store}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": scenario["exemplar_version_id"], "approved": True},
        headers=headers,
    )
    started = client.post(f"/stores/{store}/bulk-runs/{run_id}/start", headers=headers)
    assert started.status_code == 200, started.text
    assert started.json()["state"] == "running"

    again = client.post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=headers)
    assert again.status_code == 409, again.text
    assert "in flight" in again.text
    read_back = client.get(f"/stores/{store}/bulk-runs/{run_id}/buckets").json()
    assert [b["id"] for b in read_back] == ids


def test_every_mutating_bulk_route_is_refused_without_csrf(scenario):
    """The surface that fans out to the whole catalog carries the same CSRF gate as publish.

    Written route-by-route rather than once, because the gate is a per-route dependency: dropping it
    from any one of them — the evidence route above all — has to fail here.
    """
    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    plan = (
        scenario["client"]
        .post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=_headers(scenario))
        .json()
    )
    client = scenario["client"]

    unguarded = {
        "PUT /bulk/autosave": client.put(
            f"/stores/{store}/bulk/autosave", json={"rule": {"kind": "catalog"}}
        ),
        "POST /bulk/saved-actions": client.post(
            f"/stores/{store}/bulk/saved-actions", json={"label": "no csrf"}
        ),
        "DELETE /bulk/saved-actions/{id}": client.delete(
            f"/stores/{store}/bulk/saved-actions/{action['id']}"
        ),
        "POST /bulk-runs": client.post(
            f"/stores/{store}/bulk-runs", json={"saved_bulk_action_id": action["id"]}
        ),
        "POST /bulk-runs/{id}/evidence": client.post(
            f"/stores/{store}/bulk-runs/{run_id}/evidence",
            json={"exemplar_version_id": scenario["exemplar_version_id"], "approved": True},
        ),
        "POST /bulk-runs/{id}/scope": client.post(
            f"/stores/{store}/bulk-runs/{run_id}/scope", json={"confirmed": True}
        ),
        "POST /bulk-runs/{id}/start": client.post(f"/stores/{store}/bulk-runs/{run_id}/start"),
        "POST /bulk-runs/{id}/buckets": client.post(f"/stores/{store}/bulk-runs/{run_id}/buckets"),
        "POST /bulk-runs/{id}/buckets/order": client.post(
            f"/stores/{store}/bulk-runs/{run_id}/buckets/order",
            json={"bucket_ids": [b["id"] for b in reversed(plan["buckets"])]},
        ),
    }
    assert {route: r.status_code for route, r in unguarded.items()} == {
        route: 403 for route in unguarded
    }, {route: (r.status_code, r.text) for route, r in unguarded.items()}

    # Nothing got through: the run is untouched and the buckets keep pdpd's order.
    scenario["db"].expire_all()
    run = scenario["db"].get(BulkRun, uuid.UUID(run_id))
    assert run.state == "pending_evidence" and run.approved_by is None
    read_back = client.get(f"/stores/{store}/bulk-runs/{run_id}/buckets").json()
    assert [b["id"] for b in read_back] == [b["id"] for b in plan["buckets"]]


def test_every_mutating_bulk_route_is_refused_on_the_mobile_surface(scenario):
    """Publishing at catalog scale is a desktop action — and the reads stay open to mobile.

    Both halves are asserted: dropping ``desktop_only`` from any one mutating route lets a phone
    fan out to the whole catalog, and adding it to a read breaks the mobile activity view. The CSRF
    token is sent on every call here, so the *only* thing that can be refusing is the surface.
    """
    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    client = scenario["client"]
    plan = client.post(
        f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=_headers(scenario)
    ).json()

    mobile = dict(_headers(scenario), **{"X-PDPD-Surface": "mobile"})
    mutating = {
        "PUT /bulk/autosave": client.put(
            f"/stores/{store}/bulk/autosave", json={"rule": {"kind": "catalog"}}, headers=mobile
        ),
        "POST /bulk/saved-actions": client.post(
            f"/stores/{store}/bulk/saved-actions", json={"label": "from a phone"}, headers=mobile
        ),
        "DELETE /bulk/saved-actions/{id}": client.delete(
            f"/stores/{store}/bulk/saved-actions/{action['id']}", headers=mobile
        ),
        "POST /bulk-runs": client.post(
            f"/stores/{store}/bulk-runs",
            json={"saved_bulk_action_id": action["id"]},
            headers=mobile,
        ),
        "POST /bulk-runs/{id}/evidence": client.post(
            f"/stores/{store}/bulk-runs/{run_id}/evidence",
            json={"exemplar_version_id": scenario["exemplar_version_id"], "approved": True},
            headers=mobile,
        ),
        "POST /bulk-runs/{id}/scope": client.post(
            f"/stores/{store}/bulk-runs/{run_id}/scope",
            json={"confirmed": True},
            headers=mobile,
        ),
        "POST /bulk-runs/{id}/start": client.post(
            f"/stores/{store}/bulk-runs/{run_id}/start", headers=mobile
        ),
        "POST /bulk-runs/{id}/buckets": client.post(
            f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=mobile
        ),
        "POST /bulk-runs/{id}/buckets/order": client.post(
            f"/stores/{store}/bulk-runs/{run_id}/buckets/order",
            json={"bucket_ids": [b["id"] for b in reversed(plan["buckets"])]},
            headers=mobile,
        ),
    }
    assert {route: r.status_code for route, r in mutating.items()} == {
        route: 403 for route in mutating
    }, {route: (r.status_code, r.text) for route, r in mutating.items()}

    # The reads are deliberately not desktop-only: the mobile activity view can watch a run.
    reads = {
        "GET /bulk/autosave": client.get(f"/stores/{store}/bulk/autosave", headers=mobile),
        "GET /bulk/saved-actions": client.get(
            f"/stores/{store}/bulk/saved-actions", headers=mobile
        ),
        "GET /bulk-runs/{id}": client.get(f"/stores/{store}/bulk-runs/{run_id}", headers=mobile),
        "GET /bulk-runs/{id}/buckets": client.get(
            f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=mobile
        ),
    }
    assert {route: r.status_code for route, r in reads.items()} == {
        route: 200 for route in reads
    }, {route: (r.status_code, r.text) for route, r in reads.items()}

    # Nothing got through: the run is untouched and the buckets keep pdpd's order.
    scenario["db"].expire_all()
    run = scenario["db"].get(BulkRun, uuid.UUID(run_id))
    assert run.state == "pending_evidence" and run.approved_by is None
    read_back = client.get(f"/stores/{store}/bulk-runs/{run_id}/buckets").json()
    assert [b["id"] for b in read_back] == [b["id"] for b in plan["buckets"]]


def test_buckets_cannot_be_reordered_once_the_run_is_running(scenario):
    """The order is the work queue — the route refuses to reshuffle a run in flight (409)."""
    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    client, headers = scenario["client"], _headers(scenario)

    plan = client.post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=headers).json()
    reversed_ids = [b["id"] for b in reversed(plan["buckets"])]
    ok = client.post(
        f"/stores/{store}/bulk-runs/{run_id}/buckets/order",
        json={"bucket_ids": reversed_ids},
        headers=headers,
    )
    assert ok.status_code == 200, ok.text
    assert [b["id"] for b in ok.json()] == reversed_ids

    client.post(
        f"/stores/{store}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": scenario["exemplar_version_id"], "approved": True},
        headers=headers,
    )
    started = client.post(f"/stores/{store}/bulk-runs/{run_id}/start", headers=headers)
    assert started.status_code == 200 and started.json()["state"] == "running"

    refused = client.post(
        f"/stores/{store}/bulk-runs/{run_id}/buckets/order",
        json={"bucket_ids": list(reversed(reversed_ids))},
        headers=headers,
    )
    assert refused.status_code == 409, refused.text
    assert "in flight" in refused.text
    read_back = client.get(f"/stores/{store}/bulk-runs/{run_id}/buckets").json()
    assert [b["id"] for b in read_back] == reversed_ids, "the queue the run started with"


def test_re_verifying_with_a_different_page_is_refused_over_http(scenario):
    """The exemplar is the audit record of the sign-off — a stale run cannot swap pages here."""
    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    client, headers = scenario["client"], _headers(scenario)
    client.post(
        f"/stores/{store}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": scenario["exemplar_version_id"], "approved": True},
        headers=headers,
    )
    assert (
        client.post(f"/stores/{store}/bulk-runs/{run_id}/start", headers=headers).json()["state"]
        == "running"
    )

    db = scenario["db"]
    old = db.get(PdpVersion, uuid.UUID(scenario["exemplar_version_id"]))
    old.live_until = old.live_from
    db.flush()
    elsewhere = PdpVersion(
        store_id=uuid.UUID(store),
        pdp_id=uuid.UUID(scenario["pdp_ids"][2]),
        content_hash="a" * 64,
        fields={"description": "a page nobody signed off on"},
        kind="published",
        provenance="pdpd_push",
    )
    db.add(elsewhere)
    db.commit()
    assert client.get(f"/stores/{store}/bulk-runs/{run_id}").json()["evidence"]["stale"] is True

    refused = client.post(
        f"/stores/{store}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": str(elsewhere.id), "approved": True},
        headers=headers,
    )
    assert refused.status_code == 409, refused.text
    assert "different page" in refused.text

    report = client.get(f"/stores/{store}/bulk-runs/{run_id}").json()
    assert report["evidence"]["exemplar_version_id"] == scenario["exemplar_version_id"]
    assert report["can_fan_out"] is False


# --- the run's own approved scope -----------------------------------------------------------------
def test_editing_the_autosave_cannot_move_an_open_runs_reported_scope(scenario):
    """The setup keeps auto-saving after a run is opened. The run's target set must not follow it.

    ``PUT /bulk/autosave`` upserts the one autosave row, so before the run carried its own copy of
    the scope, widening the rule widened every open run's target set — past the evidence gate — and
    the run report answered ``changed: false`` about it, having diffed against a snapshot that was
    rewritten in the same statement.
    """
    store = scenario["store_id"]
    narrow = _put_autosave(scenario, {"kind": "title_pattern", "value": "product 0"}).json()
    assert narrow["snapshot_size"] == 1
    run_id = _open_run(scenario, narrow["id"]).json()["id"]
    client = scenario["client"]

    widened = _put_autosave(scenario, {"kind": "catalog"}).json()
    assert widened["id"] == narrow["id"], "the autosave really was rewritten in place"
    assert widened["snapshot_size"] == 4

    report = client.get(f"/stores/{store}/bulk-runs/{run_id}").json()
    assert report["resolution"]["size"] == 1, "the run's scope did not move"
    assert report["resolution"]["snapshot_size"] == 1
    assert report["resolution"]["added"] == 0 and report["resolution"]["removed"] == 0
    assert report["resolution"]["changed"] is False
    assert report["scope_confirmation_required"] is False
    assert report["saved_bulk_action_id"] != narrow["id"], "a run never rides the mutable row"

    plan = client.post(
        f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=_headers(scenario)
    ).json()
    assert plan["total_pages"] == 1, "the plan covers the approved page, not the widened catalog"

    # The frozen record is not a saved setup: the surface still shows exactly the one autosave.
    listed = client.get(f"/stores/{store}/bulk/saved-actions").json()
    assert [row["status"] for row in listed] == ["autosave"]


def test_a_run_whose_selection_grew_refuses_to_start_until_the_new_scope_is_confirmed(scenario):
    """A sign-off is on a *set*. A bigger set needs a new one — and the refusal is satisfiable."""
    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    client, headers = scenario["client"], _headers(scenario)
    client.post(
        f"/stores/{store}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": scenario["exemplar_version_id"], "approved": True},
        headers=headers,
    )
    assert client.get(f"/stores/{store}/bulk-runs/{run_id}").json()["can_fan_out"] is True

    db = scenario["db"]
    db.add(
        Pdp(
            store_id=uuid.UUID(store),
            platform_product_id="gid://shopify/Product/B-LATE",
            sku="B-LATE",
            title="Added after the approval",
            url="https://bulk.example/products/b-late",
        )
    )
    db.commit()

    report = client.get(f"/stores/{store}/bulk-runs/{run_id}").json()
    assert report["scope_confirmation_required"] is True
    assert report["can_fan_out"] is False
    assert report["resolution"] == {
        **report["resolution"],
        "size": 5,
        "snapshot_size": 4,
        "added": 1,
        "removed": 0,
        "changed": True,
    }
    refused = client.post(f"/stores/{store}/bulk-runs/{run_id}/start", headers=headers)
    assert refused.status_code == 409, refused.text
    assert "no approval for" in refused.text

    # Confirmation is an approval: it has to be said, and it is checked against what was shown.
    unconfirmed = client.post(
        f"/stores/{store}/bulk-runs/{run_id}/scope", json={"confirmed": False}, headers=headers
    )
    assert unconfirmed.status_code == 400
    stale = client.post(
        f"/stores/{store}/bulk-runs/{run_id}/scope",
        json={"confirmed": True, "expected_size": 4},
        headers=headers,
    )
    assert stale.status_code == 409, stale.text
    assert "look again before confirming" in stale.text
    assert client.post(
        f"/stores/{store}/bulk-runs/{run_id}/start", headers=headers
    ).status_code == (409), "a refused confirmation did not quietly widen the scope"

    confirmed = client.post(
        f"/stores/{store}/bulk-runs/{run_id}/scope",
        json={"confirmed": True, "expected_size": 5},
        headers=headers,
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["scope_confirmation_required"] is False
    assert confirmed.json()["resolution"]["snapshot_size"] == 5
    assert confirmed.json()["can_fan_out"] is True

    started = client.post(f"/stores/{store}/bulk-runs/{run_id}/start", headers=headers)
    assert started.status_code == 200, started.text
    assert started.json()["state"] == "running"


# --- run-time re-resolution ----------------------------------------------------------------------
def test_the_run_report_re_resolves_the_rule_against_the_catalog_now(scenario):
    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    assert action["snapshot_size"] == 4
    run_id = _open_run(scenario, action["id"]).json()["id"]

    db = scenario["db"]
    db.add(
        Pdp(
            store_id=uuid.UUID(store),
            platform_product_id="gid://shopify/Product/B-NEW",
            sku="B-NEW",
            title="Added after the save",
            url="https://bulk.example/products/b-new",
            template_ref="pagefly",
        )
    )
    db.commit()

    resolution = scenario["client"].get(f"/stores/{store}/bulk-runs/{run_id}").json()["resolution"]
    assert resolution["snapshot_size"] == 4
    assert resolution["size"] == 5, "the rule re-resolves at run time, never replaying a snapshot"
    assert resolution["added"] == 1 and resolution["removed"] == 0
    assert resolution["changed"] is True


# --- buckets -------------------------------------------------------------------------------
def test_buckets_are_derived_disjoint_and_ordered_from_the_exemplars_bucket(scenario):
    store = scenario["store_id"]
    action = _put_autosave(
        scenario, {"kind": "catalog"}, exemplar=scenario["exemplar_version_id"]
    ).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    scenario["client"].post(
        f"/stores/{store}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": scenario["exemplar_version_id"], "approved": True},
        headers=_headers(scenario),
    )

    derived = scenario["client"].post(
        f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=_headers(scenario)
    )
    assert derived.status_code == 200, derived.text
    plan = derived.json()

    # The tags of the fixture products are the natural break pdpd found.
    assert plan["derivation"] == "tag"
    assert plan["size_fallback"] is False
    assert plan["total_pages"] == 4, "every page in the selection is in exactly one bucket"
    assert sum(b["size"] for b in plan["buckets"]) == 4
    assert all(b["size"] > 0 for b in plan["buckets"])
    assert [b["user_order"] for b in plan["buckets"]] == list(range(len(plan["buckets"])))
    assert plan["announcement"]

    # Default order: the exemplar's own bucket first, then rising measured uncertainty.
    assert [b["value"] for b in plan["buckets"]] == ["brakes", "filters", "air"]
    assert [b["uncertainty"] for b in plan["buckets"]] == [0.5, 0.0, 1.0]

    read_back = scenario["client"].get(f"/stores/{store}/bulk-runs/{run_id}/buckets").json()
    assert [b["id"] for b in read_back] == [b["id"] for b in plan["buckets"]]


def test_the_bucket_announcement_names_only_dimensions_pdpd_measured(scenario):
    """pdpd may not report a *finding* about a dimension it never read.

    The size-fallback copy used to recite the whole candidate list — *"no collection, tag, URL
    shape, product type, vendor or template splits it cleanly"* — while the route passes no
    ``collections_by_pdp`` at all (pdpd ingests no collection membership; issue #80). For a Shopify
    store whose collections are the obvious break, that is a fabricated negative finding, the same
    defect ``SelectionRuleUnresolvable`` exists to refuse on the rule side.
    """
    store = scenario["store_id"]
    # One page: every dimension has at most one value, so nothing splits it and the plan falls back.
    action = _put_autosave(scenario, {"kind": "title_pattern", "value": "product 0"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    plan = (
        scenario["client"]
        .post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=_headers(scenario))
        .json()
    )

    assert plan["size_fallback"] is True
    assert "collection" in plan["unavailable_dimensions"], "pdpd measured no collection membership"
    assert "collection" not in plan["examined_dimensions"]
    assert plan["examined_dimensions"], "and it did measure something — this is not vacuous"

    announcement = plan["announcement"]
    assert "no collection, tag, URL shape, product type, vendor or template" not in announcement
    # Every dimension pdpd had no data for is named ONLY in the sentence that says so.
    for dimension in plan["unavailable_dimensions"]:
        label = DIMENSION_LABELS[dimension]
        for sentence in [s for s in announcement.split(". ") if s.strip()]:
            if label in sentence:
                assert "no data for" in sentence, (dimension, sentence)
    for dimension in plan["examined_dimensions"]:
        assert DIMENSION_LABELS[dimension] in announcement


def test_the_user_may_reorder_buckets_but_not_redefine_them(scenario):
    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    plan = (
        scenario["client"]
        .post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=_headers(scenario))
        .json()
    )
    ids = [b["id"] for b in plan["buckets"]]
    assert len(ids) >= 2

    reordered = scenario["client"].post(
        f"/stores/{store}/bulk-runs/{run_id}/buckets/order",
        json={"bucket_ids": list(reversed(ids))},
        headers=_headers(scenario),
    )
    assert reordered.status_code == 200, reordered.text
    assert [b["id"] for b in reordered.json()] == list(reversed(ids))

    # A partial order, or one naming a bucket pdpd did not derive, is refused.
    for bad in ([ids[0]], ids + [str(uuid.uuid4())]):
        r = scenario["client"].post(
            f"/stores/{store}/bulk-runs/{run_id}/buckets/order",
            json={"bucket_ids": bad},
            headers=_headers(scenario),
        )
        assert r.status_code == 422, r.text
        assert "you order them" in r.text
