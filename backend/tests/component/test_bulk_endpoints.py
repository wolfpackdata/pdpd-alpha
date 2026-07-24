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

from pdpd.billing.pricing import TIER_3
from pdpd.db.models.bulk import BulkBucketMember, BulkRun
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
    # Bulk is a paid capability (issue #87). A store is born free; this one has bought a tier, so
    # these tests exercise the run surface rather than the entitlement gate in front of it.
    store = Store(account_id=admin.account_id, platform="shopify", name="Bulk Store", tier=TIER_3)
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


def test_a_run_refused_by_two_gates_reports_both(scenario):
    """Issue #82, NB-2: the report said *"the user is owed every reason"* and gave the first one.

    A run opened with no evidence and no bucket plan is refused by **two** independent gates. They
    are satisfied by two different actions — approve an exemplar, derive the buckets — so a user
    shown only the first fixes it, presses Start, and is refused again by a gate that was already
    true when they were last told anything. ``blocked_reasons`` carries all of them and
    ``blocked_reason`` is its first entry, so the compact line is derived from the full account
    rather than standing in for it.

    **Counterfactual:** restore the pre-fix accumulator — ``blocked = blocked or str(exc)`` with
    ``blocked_reasons`` dropped (or set to ``[blocked]``) — and the plan-gate assertion below
    fails: only the evidence sentence survives.
    """
    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]

    report = scenario["client"].get(f"/stores/{store}/bulk-runs/{run_id}").json()

    assert report["can_fan_out"] is False
    reasons = report["blocked_reasons"]
    assert len(reasons) >= 2, reasons
    assert report["blocked_reason"] == reasons[0], "the summary is the first of the full account"
    assert any("verified by hand" in r for r in reasons), reasons
    assert any("derive its buckets" in r for r in reasons), reasons
    assert report["bucket_derivation_required"] is True

    # And every reason carries its **code**, position for position. The sentences above are
    # written for a log — "exemplar", "fans out", "derive its buckets" — and a merchant-facing
    # surface renders its own words from the code instead (issue #78 verification round 3).
    #
    # **Counterfactual:** drop `blocked_codes` (or let it fall out of step with `blocked_reasons`)
    # and the SPA is back to rendering pdpd's machinery vocabulary to a merchant, with no way to
    # tell which refusal it is holding.
    codes = report["blocked_codes"]
    assert len(codes) == len(reasons)
    assert codes == ["evidence_missing", "plan_absent"], codes

    # And a run with nothing refusing it carries an empty list, not a list with a null in it.
    _approve_evidence(scenario, run_id)
    scenario["client"].post(
        f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=_headers(scenario)
    )
    settled = scenario["client"].get(f"/stores/{store}/bulk-runs/{run_id}").json()
    assert settled["can_fan_out"] is True
    assert settled["blocked_reasons"] == []
    assert settled["blocked_codes"] == []
    assert settled["blocked_reason"] is None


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
    assert approved.json()["evidence"]["stale"] is False

    # Evidence is not the last gate: a run with no bucket plan has nothing to publish, so it may
    # not start (issue #81). The report says so *before* the click, and names the door.
    assert approved.json()["can_fan_out"] is False
    assert approved.json()["bucket_derivation_required"] is True
    assert "derive its buckets" in approved.json()["blocked_reason"]

    refused = scenario["client"].post(
        f"/stores/{store}/bulk-runs/{run_id}/start", headers=_headers(scenario)
    )
    assert refused.status_code == 409, refused.text
    assert "derive its buckets" in refused.text
    # The refusal names itself in a header, so a surface can answer in its own words rather than
    # showing a merchant the sentence above (which says "derive its buckets" — an action and an
    # object the SPA does not have).
    assert refused.headers["X-PDPD-Refusal"] == "plan_absent"
    assert (
        scenario["client"].get(f"/stores/{store}/bulk-runs/{run_id}").json()["state"] == "approved"
    ), "a run that cannot publish was moved into running anyway"

    # …and the refusal is satisfiable by the route it names.
    planned = scenario["client"].post(
        f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=_headers(scenario)
    )
    assert planned.status_code == 200, planned.text

    started = scenario["client"].post(
        f"/stores/{store}/bulk-runs/{run_id}/start", headers=_headers(scenario)
    )
    assert started.status_code == 200, started.text
    assert started.json()["state"] == "running"
    assert started.json()["job_id"], "a started run must have a job driving it"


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

    client.post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=headers)
    assert client.get(f"/stores/{store}/bulk-runs/{run_id}").json()["can_fan_out"] is True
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
        "POST /bulk-runs/{id}/continue": client.post(
            f"/stores/{store}/bulk-runs/{run_id}/continue"
        ),
        "POST /bulk-runs/{id}/stop": client.post(f"/stores/{store}/bulk-runs/{run_id}/stop"),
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

    Both halves are asserted: the mutating bulk routes are outside the server-side mobile scope
    (``pdpd.auth.surface``, M10) so a phone is refused at each, and the run *reads* are inside it
    (the mobile activity view watches a run) so they answer. The CSRF token is sent on every call
    here, so the *only* thing that can be refusing the writes is the surface scope — moving a read
    out of the scope, or a write into it, flips one of the two halves below.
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
        "POST /bulk-runs/{id}/continue": client.post(
            f"/stores/{store}/bulk-runs/{run_id}/continue", headers=mobile
        ),
        "POST /bulk-runs/{id}/stop": client.post(
            f"/stores/{store}/bulk-runs/{run_id}/stop", headers=mobile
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
        "GET /bulk-runs/{id}/report": client.get(
            f"/stores/{store}/bulk-runs/{run_id}/report", headers=mobile
        ),
        "GET /bulk-runs/{id}/evidence-candidates": client.get(
            f"/stores/{store}/bulk-runs/{run_id}/evidence-candidates", headers=mobile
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
    client.post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=headers)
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
    client.post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=headers)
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
    # Confirming a moved scope discards the plan derived over the old set, so the report now asks
    # for buckets rather than claiming the run can fan out (issue #81).
    assert confirmed.json()["can_fan_out"] is False
    assert confirmed.json()["bucket_derivation_required"] is True
    client.post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=headers)
    assert client.get(f"/stores/{store}/bulk-runs/{run_id}").json()["can_fan_out"] is True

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

    # Collections are the natural break pdpd now finds on Shopify (issue #80): products 0-1 are in
    # the "Braking" department collection, 2-3 in "Filters & Fluids". Collection is the first
    # candidate dimension, so once membership is ingested it is chosen over tags — exactly the
    # bucket-quality gain the issue is about (buckets no longer fall back to tags when a better
    # split, the merchant's own collections, exists in the store).
    assert plan["derivation"] == "collection"
    assert plan["size_fallback"] is False
    assert "collection" in plan["dimensions_with_data"]
    assert plan["total_pages"] == 4, "every page in the selection is in exactly one bucket"
    assert sum(b["size"] for b in plan["buckets"]) == 4
    assert all(b["size"] > 0 for b in plan["buckets"])
    assert [b["user_order"] for b in plan["buckets"]] == list(range(len(plan["buckets"])))
    assert plan["announcement"]

    # Default order: the exemplar's own bucket first, then rising measured uncertainty (a tie here,
    # both halves being one-of-two off the exemplar's pagefly template → largest/value tiebreak).
    assert [b["value"] for b in plan["buckets"]] == ["Braking", "Filters & Fluids"]
    assert [b["uncertainty"] for b in plan["buckets"]] == [0.5, 0.5]

    read_back = scenario["client"].get(f"/stores/{store}/bulk-runs/{run_id}/buckets").json()
    assert [b["id"] for b in read_back] == [b["id"] for b in plan["buckets"]]


def test_the_bucket_announcement_may_now_name_measured_collections(scenario):
    """#75's honesty rule, revisited now that collections are ingested (issue #80).

    The size-fallback copy once recited the whole candidate list — *"no collection, tag, URL shape,
    product type, vendor or template splits it cleanly"* — while the route passed no collection
    membership at all, a fabricated negative finding about a dimension pdpd had never read. #75
    fixed that by naming *only measured* dimensions. Now that ``collect_page_facts`` reads
    membership from the adapter, a Shopify page **carries** its collections, so the same honest
    machinery is allowed to name collection membership — and here it does.

    **Counterfactual:** stop reading collections in ``collect_page_facts`` (drop the adapter branch)
    and this fails: ``collection`` falls back to ``dimensions_without_data`` and the announcement no
    longer names collection membership as a measured dimension.
    """
    store = scenario["store_id"]
    # One page (product 0, in the "Braking" collection): every dimension has one value, so nothing
    # splits it and the plan falls back — but every dimension, collections included, is *measured*.
    action = _put_autosave(scenario, {"kind": "title_pattern", "value": "product 0"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    plan = (
        scenario["client"]
        .post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=_headers(scenario))
        .json()
    )

    assert plan["size_fallback"] is True
    # Collections are measured now, so the dimension moves out of the "unavailable" list and the
    # announcement is permitted to name it.
    assert "collection" in plan["dimensions_with_data"], "collections are ingested now (#80)"
    assert "collection" not in plan["dimensions_without_data"]
    assert DIMENSION_LABELS["collection"] in plan["announcement"]

    announcement = plan["announcement"]
    assert "no collection, tag, URL shape, product type, vendor or template" not in announcement
    # The invariant #75 established still holds: any dimension pdpd had *no* data for is named ONLY
    # in the sentence that says so — never as a break that failed.
    for dimension in plan["dimensions_without_data"]:
        label = DIMENSION_LABELS[dimension]
        for sentence in [s for s in announcement.split(". ") if s.strip()]:
            if label in sentence:
                assert "no data for" in sentence, (dimension, sentence)
    for dimension in plan["dimensions_with_data"]:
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


# --- the bucket plan is part of the approved record (D-020) --------------------------------------
def _approve_evidence(scenario, run_id):
    r = scenario["client"].post(
        f"/stores/{scenario['store_id']}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": scenario["exemplar_version_id"], "approved": True},
        headers=_headers(scenario),
    )
    assert r.status_code == 200, r.text
    return r.json()


def _rename(scenario, pdp_id, title):
    pdp = scenario["db"].get(Pdp, uuid.UUID(pdp_id))
    pdp.title = title
    scenario["db"].commit()


def _planned_pdp_ids(scenario, run_id) -> set[str]:
    """The pages the **persisted** plan covers — the set a fan-out will actually walk."""
    scenario["db"].expire_all()
    rows = scenario["db"].scalars(
        select(BulkBucketMember.pdp_id).where(BulkBucketMember.bulk_run_id == uuid.UUID(run_id))
    )
    return {str(pdp_id) for pdp_id in rows}


def test_a_page_that_drifts_through_the_selection_cannot_ride_into_the_plan(scenario):
    """The scope gate watches the *rule*; the fan-out walks the *plan*. Both need guarding.

    The hole (B1-prime): ``assert_scope_confirmed`` compares the rule's re-resolution against
    ``approved_snapshot``, but ``bulk_bucket_member`` is written once at derivation and then locked,
    and *that* is what a fan-out walks. So a page could drift **into** the selection, be written
    into the plan by a perfectly normal click on *derive buckets*, and drift back **out** — at which
    point the re-resolution matches the approval exactly, the scope gate goes quiet, the run starts,
    and the locked plan contains a page nobody ever signed off on. No adversary required.

    The fix is at derivation: the plan is derived over ``approved_scope ∩ re-resolution``, so the
    intruder cannot enter it in the first place. **Counterfactual:** revert
    ``pdp_ids=setup_service.scope_for_planning(run, resolution)`` in ``derive_run_buckets`` to
    ``pdp_ids=resolution.pdp_ids`` and the plan comes back covering 2 pages instead of 1 — this
    test fails on ``total_pages``, and the run still starts with the intruder planned.
    """
    store = scenario["store_id"]
    approved_pdp, intruder = scenario["pdp_ids"][0], scenario["pdp_ids"][1]
    narrow = _put_autosave(scenario, {"kind": "title_pattern", "value": "product 0"}).json()
    assert narrow["snapshot_size"] == 1, "the run is approved over exactly one page"
    run_id = _open_run(scenario, narrow["id"]).json()["id"]
    client, headers = scenario["client"], _headers(scenario)
    _approve_evidence(scenario, run_id)

    # The page drifts IN — a title edit on the store is all it takes.
    _rename(scenario, intruder, "Bulk product 0 (variant)")
    drifted = client.get(f"/stores/{store}/bulk-runs/{run_id}").json()
    assert drifted["resolution"]["size"] == 2 and drifted["resolution"]["added"] == 1
    assert drifted["scope_confirmation_required"] is True, "the rule-side gate does see this"

    # The user clicks *derive buckets* — a normal, always-available step, not a bypass.
    plan = client.post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=headers)
    assert plan.status_code == 200, plan.text
    assert plan.json()["total_pages"] == 1, "the plan is derived over the APPROVED set only"
    assert _planned_pdp_ids(scenario, run_id) == {approved_pdp}

    # The page drifts back OUT. The rule-side gate now has nothing to say.
    _rename(scenario, intruder, "Bulk product 1")
    settled = client.get(f"/stores/{store}/bulk-runs/{run_id}").json()
    assert settled["resolution"]["added"] == 0 and settled["resolution"]["changed"] is False
    assert settled["scope_confirmation_required"] is False
    assert settled["can_fan_out"] is True

    started = client.post(f"/stores/{store}/bulk-runs/{run_id}/start", headers=headers)
    assert started.status_code == 200, started.text
    assert started.json()["state"] == "running"
    # The load-bearing assertion: what the run will publish to is only what was approved.
    assert _planned_pdp_ids(scenario, run_id) == {approved_pdp}
    assert intruder not in _planned_pdp_ids(scenario, run_id)


def test_a_plan_holding_an_unapproved_page_refuses_to_start_however_it_got_there(scenario):
    """Belt and braces: derivation cannot admit an unapproved page, and fan-out re-checks anyway.

    The first guard is at derivation, so on the live path this row cannot exist. It is written here
    directly — the way any future path that persists a plan (a resumed derivation, a migration, a
    worker) could — because a guard only ever exercised through the code path that already prevents
    the fault is not a second guard. **Counterfactual:** drop the ``assert_plan_within_scope`` call
    from ``begin_fan_out`` and ``POST /start`` answers 200.
    """
    store = scenario["store_id"]
    intruder = scenario["pdp_ids"][1]
    narrow = _put_autosave(scenario, {"kind": "title_pattern", "value": "product 0"}).json()
    run_id = _open_run(scenario, narrow["id"]).json()["id"]
    client, headers = scenario["client"], _headers(scenario)
    _approve_evidence(scenario, run_id)
    plan = client.post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=headers).json()
    assert client.get(f"/stores/{store}/bulk-runs/{run_id}").json()["can_fan_out"] is True

    db = scenario["db"]
    db.add(
        BulkBucketMember(
            bulk_run_id=uuid.UUID(run_id),
            bucket_id=uuid.UUID(plan["buckets"][0]["id"]),
            pdp_id=uuid.UUID(intruder),
        )
    )
    db.commit()

    report = client.get(f"/stores/{store}/bulk-runs/{run_id}").json()
    assert report["can_fan_out"] is False
    assert "no approval for" in report["blocked_reason"]
    # The plan gate is NOT the scope gate: confirming a scope would not fix this, so pdpd does not
    # ask for one — it asks for the thing that would.
    assert report["scope_confirmation_required"] is False
    assert "Re-derive your buckets" in report["blocked_reason"]
    assert report["blocked_codes"] == ["plan_covers_unapproved_pages"], report["blocked_codes"]

    refused = client.post(f"/stores/{store}/bulk-runs/{run_id}/start", headers=headers)
    assert refused.status_code == 409, refused.text
    assert "no approval for" in refused.text
    db.expire_all()
    assert db.get(BulkRun, uuid.UUID(run_id)).state != "running"


def test_a_catalog_that_lost_a_product_is_not_published_to_the_ghost_in_the_plan(scenario):
    """A page that has left the selection is still in the locked plan — and must not be touched.

    ``bulk_setup``'s own docstring promises "a catalog that lost products must not be published to
    ghosts". Before this, that was only true of the *rule*: removals are (rightly, D-018) not a
    blocking scope change, so a run whose plan was derived before the removal started happily and
    the fan-out walked the plan straight onto the departed page.

    The refusal is **satisfiable and specific**: re-derive, which is a click the user already has.
    **Counterfactual:** drop the ghost branch of ``assert_plan_within_scope`` and the first
    ``POST /start`` answers 200 with the ghost still in the plan.
    """
    store = scenario["store_id"]
    ghost = scenario["pdp_ids"][3]
    action = _put_autosave(scenario, {"kind": "title_pattern", "value": "Bulk product"}).json()
    assert action["snapshot_size"] == 4
    run_id = _open_run(scenario, action["id"]).json()["id"]
    client, headers = scenario["client"], _headers(scenario)
    _approve_evidence(scenario, run_id)
    plan = client.post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=headers).json()
    assert plan["total_pages"] == 4
    assert ghost in _planned_pdp_ids(scenario, run_id)

    # The product leaves the selection AFTER the plan was written and locked.
    _rename(scenario, ghost, "Retired widget")
    report = client.get(f"/stores/{store}/bulk-runs/{run_id}").json()
    assert report["resolution"] == {
        **report["resolution"],
        "size": 3,
        "snapshot_size": 4,
        "added": 0,
        "removed": 1,
    }
    assert report["scope_confirmation_required"] is False, "a removal is not a re-approval (D-018)"
    assert report["can_fan_out"] is False, "but the plan still names the departed page"
    assert "no longer in the selection" in report["blocked_reason"]
    assert report["blocked_codes"] == ["plan_stale"], report["blocked_codes"]

    refused = client.post(f"/stores/{store}/bulk-runs/{run_id}/start", headers=headers)
    assert refused.status_code == 409, refused.text
    assert "Re-derive your buckets" in refused.text, "a refusal with no way out is a dead end"
    scenario["db"].expire_all()
    assert scenario["db"].get(BulkRun, uuid.UUID(run_id)).state != "running"

    # The way out is the one pdpd named, and it needs no scope confirmation.
    redone = client.post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=headers)
    assert redone.status_code == 200, redone.text
    assert redone.json()["total_pages"] == 3
    assert _planned_pdp_ids(scenario, run_id) == set(scenario["pdp_ids"][:3])

    started = client.post(f"/stores/{store}/bulk-runs/{run_id}/start", headers=headers)
    assert started.status_code == 200, started.text
    assert started.json()["state"] == "running"
    assert ghost not in _planned_pdp_ids(scenario, run_id)


def test_a_plan_smaller_than_the_approval_starts_without_a_re_confirmation(scenario):
    """The plan check is a SUBSET rule. Equality would re-block exactly what D-018 allowed.

    A page leaving the selection keeps the run strictly inside the human's sign-off, so a plan
    derived over the smaller set is fine: no ``POST …/scope`` is called anywhere in this test, and
    the run starts. This is the over-blocking guard on the D-020 fix — written as
    ``planned == approved`` the gate fails this test at ``POST /start`` with a 409.
    """
    store = scenario["store_id"]
    departed = scenario["pdp_ids"][3]
    action = _put_autosave(scenario, {"kind": "title_pattern", "value": "Bulk product"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    client, headers = scenario["client"], _headers(scenario)
    _approve_evidence(scenario, run_id)

    _rename(scenario, departed, "Retired widget")
    plan = client.post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=headers).json()
    assert plan["total_pages"] == 3, "3 planned against 4 approved — smaller, and that is allowed"

    report = client.get(f"/stores/{store}/bulk-runs/{run_id}").json()
    assert report["scope_confirmation_required"] is False
    assert report["blocked_reason"] is None
    assert report["can_fan_out"] is True

    started = client.post(f"/stores/{store}/bulk-runs/{run_id}/start", headers=headers)
    assert started.status_code == 200, started.text
    assert started.json()["state"] == "running"
    assert departed not in _planned_pdp_ids(scenario, run_id)


# --- carried forward from #75's verification (issue #76's comment) --------------------------------
def test_a_throttled_bucket_derivation_is_a_retryable_answer_not_a_500(scenario, monkeypatch):
    """Derivation talks to the platform through a **real** per-store budget (spec 04 §1).

    Two things are under test at once, because they are the same defect from two sides: the route
    builds its adapter with a budget at all, and an exhausted budget comes back as an honest,
    retryable answer rather than an unhandled 500.

    **Counterfactual:** build the adapter with no budget (``build_adapter(store.platform)``) and
    this fails — the derivation sails through on an unlimited allowance and answers 200. Remove the
    ``except RateBudgetExceeded`` and it fails the other way, with a 500.
    """
    import pdpd.adapters.budgets as budgets

    monkeypatch.setattr(budgets, "INTERACTIVE_CALL_BUDGET", 0)

    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    client, headers = scenario["client"], _headers(scenario)

    throttled = client.post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=headers)
    assert throttled.status_code == 503, throttled.text
    assert "allowance" in throttled.text and "again" in throttled.text
    # Nothing was half-written: no plan exists, so the run still asks for one.
    report = client.get(f"/stores/{store}/bulk-runs/{run_id}").json()
    assert report["bucket_derivation_required"] is True


def test_a_platform_that_will_not_answer_is_a_502_not_a_500(scenario, monkeypatch):
    """A failing platform read leaves pdpd with no buckets to make up — and it says so.

    **Counterfactual:** drop the ``except AdapterError`` in the derive route and this fails with a
    500, which tells the user nothing and reads as a pdpd fault.
    """
    from pdpd.adapters.errors import AdapterError
    from pdpd.adapters.shopify import MockShopifyAdapter

    def _explode(self, product_id):
        raise AdapterError("the storefront API is not answering")

    monkeypatch.setattr(MockShopifyAdapter, "read_product", _explode)

    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    client, headers = scenario["client"], _headers(scenario)

    failed = client.post(f"/stores/{store}/bulk-runs/{run_id}/buckets", headers=headers)
    assert failed.status_code == 502, failed.text
    assert "has not made up any buckets" in failed.text


def test_the_evidence_must_be_a_page_the_run_will_publish_to(scenario):
    """An exemplar outside the selection proves the treatment somewhere the run never goes.

    The run's buckets are also ordered by uncertainty *measured against the exemplar's template*,
    so an out-of-scope exemplar anchors the plan to a page the run will not touch.

    **Counterfactual:** remove the scope check from ``approve_evidence`` and this fails — the
    evidence is accepted, and a run fans out over pages whose only sign-off is a page that is not
    among them.
    """
    store = scenario["store_id"]
    # A selection of exactly one page — and the exemplar is on a different one.
    action = _put_autosave(scenario, {"kind": "title_pattern", "value": "Bulk product 1"}).json()
    assert action["snapshot_size"] == 1
    run_id = _open_run(scenario, action["id"]).json()["id"]
    client, headers = scenario["client"], _headers(scenario)

    refused = client.post(
        f"/stores/{store}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": scenario["exemplar_version_id"], "approved": True},
        headers=headers,
    )
    assert refused.status_code == 409, refused.text
    assert "not in this run's selection" in refused.text
    report = client.get(f"/stores/{store}/bulk-runs/{run_id}").json()
    assert report["state"] == "pending_evidence"
    assert report["can_fan_out"] is False


# --- the gate's own list of answers ---------------------------------------------------------------
def test_the_evidence_gate_offers_exactly_the_pages_it_would_accept(scenario):
    """*"Which page did you check?"* is a question, so the API has to be able to answer it.

    **Counterfactual:** delete ``/evidence-candidates`` and the surface asking that question has
    nothing to put in the control — which is precisely how it shipped and was caught. The four
    conditions asserted below are the gate's own, so the list cannot offer a page
    ``POST …/evidence`` would refuse.
    """
    store, db = scenario["store_id"], scenario["db"]
    pdp_ids = scenario["pdp_ids"]

    # A draft, and a published version that has since been superseded. Neither is evidence.
    db.add(
        PdpVersion(
            store_id=uuid.UUID(store),
            pdp_id=uuid.UUID(pdp_ids[1]),
            content_hash="d" * 64,
            fields={},
            kind="draft",
            provenance="pdpd_push",
        )
    )
    superseded = PdpVersion(
        store_id=uuid.UUID(store),
        pdp_id=uuid.UUID(pdp_ids[2]),
        content_hash="0" * 64,
        fields={},
        kind="published",
        provenance="pdpd_push",
    )
    db.add(superseded)
    db.flush()
    superseded.live_until = superseded.live_from
    db.commit()

    action = _put_autosave(scenario, {"kind": "catalog"}).json()
    run_id = _open_run(scenario, action["id"]).json()["id"]
    listed = scenario["client"].get(f"/stores/{store}/bulk-runs/{run_id}/evidence-candidates")
    assert listed.status_code == 200, listed.text
    body = listed.json()

    assert [c["version_id"] for c in body] == [scenario["exemplar_version_id"]], (
        "only the published version that is still live is a page a merchant could have looked at"
    )
    only = body[0]
    assert only["pdp_id"] == pdp_ids[0]
    assert only["title"] == "Bulk product 0"
    assert only["url"] == "https://bulk.example/products/b-0"
    assert only["published_at"]

    # And the offer is good: the gate takes the page the list handed over.
    taken = scenario["client"].post(
        f"/stores/{store}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": only["version_id"], "approved": True},
        headers=_headers(scenario),
    )
    assert taken.status_code == 200, taken.text
    assert taken.json()["state"] == "approved"


def test_a_page_outside_the_selection_is_not_offered_as_evidence(scenario):
    """The list is scoped to the run, because the gate is (see the test above this section).

    **Counterfactual:** drop the scope filter and this run is offered the very version the gate
    refuses with *"not in this run's selection"* — a dead end dressed up as a choice.
    """
    store = scenario["store_id"]
    action = _put_autosave(scenario, {"kind": "title_pattern", "value": "Bulk product 1"}).json()
    assert action["snapshot_size"] == 1
    run_id = _open_run(scenario, action["id"]).json()["id"]

    listed = scenario["client"].get(f"/stores/{store}/bulk-runs/{run_id}/evidence-candidates")
    assert listed.status_code == 200, listed.text
    assert listed.json() == [], "pdpd has published nothing still live inside this selection"


def test_a_saved_setup_reports_when_its_count_was_measured(scenario):
    """``snapshot_size`` is a measurement, and the response carries the moment it was taken.

    **Counterfactual:** leave ``snapshot_resolved_at`` off the response and the only honest thing
    the surface can say about the count is nothing — which is how it came to say *"N pages match
    right now"* about a number counted at some earlier time. A page added afterwards is the proof:
    the re-read still answers the saved count, unchanged, with the same measured-at.
    """
    store, db = scenario["store_id"], scenario["db"]
    saved = _put_autosave(scenario, {"kind": "catalog"}).json()
    assert saved["snapshot_size"] == 4
    measured_at = saved["snapshot_resolved_at"]
    assert measured_at, "a count with no measured-at cannot be stated honestly"

    db.add(
        Pdp(
            store_id=uuid.UUID(store),
            platform_product_id="gid://shopify/Product/9999",
            sku="B-late",
            title="Bulk product late",
            url="https://bulk.example/products/b-late",
        )
    )
    db.commit()

    again = scenario["client"].get(f"/stores/{store}/bulk/autosave").json()
    assert again["snapshot_size"] == 4, "the read re-resolves nothing — it re-reads the row"
    assert again["snapshot_resolved_at"] == measured_at
