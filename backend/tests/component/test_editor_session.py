"""Component: the editor session end to end (spec 01 §4, spec 02 §3, issue #33).

Over a wired app + real Postgres + the deterministic stub gateway: load a PDP, run NL turns
(SSE), overwrite + undo, save-as-draft, and the two failure modes that must leave the WIP
untouched (no stylesheet → PreviewBlocked; a model failure). The whole flow is sandboxed — no
adapter is reachable from any editor route (asserted separately in the sandbox test).
"""

from __future__ import annotations

import dataclasses
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from seed import seed_connected_store
from sqlalchemy import select

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.catalog import css as css_mod
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.identity import User
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.stores import editing as editing_service

pytestmark = pytest.mark.component

# A hazard-shaped baseline body: a script, a shortcode, a review widget, an anchor target.
BASELINE_BODY = (
    '<script src="https://cdn.example.com/reviews.js"></script>'
    '<p class="prose">Nordic wool throw — warm, heavy, honest. '
    'See the <a href="#care">care guide</a>.</p>'
    '[size_chart id="7"]'
    '<div class="jdgm-widget"></div>'
    '<div id="care"><p class="prose">Hand wash cold.</p></div>'
)
STYLESHEET = ".prose{color:#111;line-height:1.6}.feature{padding:1rem}.jdgm-widget{display:block}"


# --- setup helpers ---------------------------------------------------------------------------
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


def _user_id(engine, email: str) -> uuid.UUID:
    with build_sessionmaker(engine)() as db:
        return db.scalar(select(User.id).where(User.email == email))


def _seed_pdp_and_baseline(engine, store_id: str, blobs, *, with_css: bool = True) -> uuid.UUID:
    """Seed a PDP + a pristine baseline version (+ optionally the session stylesheet)."""
    with build_sessionmaker(engine)() as db:
        sid = uuid.UUID(store_id)
        pdp = Pdp(store_id=sid, platform_product_id="prod-1", url="https://seed.example/p/1")
        db.add(pdp)
        db.flush()
        db.add(
            PdpVersion(
                store_id=sid,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": BASELINE_BODY}),
                fields={"description": BASELINE_BODY},
                kind="baseline",
                provenance="pdpd_push",
            )
        )
        if with_css:
            css_mod.ingest_uploaded_css(db, sid, blobs, [STYLESHEET])
        db.commit()
        return pdp.id


def _parse_sse(text: str) -> list[dict]:
    events = []
    for block in text.strip().split("\n\n"):
        if not block.strip():
            continue
        event = {"event": None, "data": None}
        for line in block.splitlines():
            if line.startswith("event: "):
                event["event"] = line[len("event: ") :]
            elif line.startswith("data: "):
                event["data"] = json.loads(line[len("data: ") :])
        events.append(event)
    return events


# --- load ------------------------------------------------------------------------------------
def test_load_is_blocked_without_a_stylesheet(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c, "ed-noblcss@app.example")
    store_id = _connect(c, csrf)
    pdp_id = _seed_pdp_and_baseline(
        migrated_instance.engine, store_id, migrated_instance.seams.blobs, with_css=False
    )
    r = c.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/load")
    assert r.status_code == 409  # PreviewBlocked — the editor will not render without CSS
    assert "stylesheet" in r.json()["detail"]


def test_load_returns_version_css_and_both_contexts(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c, "ed-load@app.example")
    store_id = _connect(c, csrf)
    c.put(
        f"/stores/{store_id}/context/store",
        json={"text": "Part-number table first."},
        headers={"X-CSRF-Token": csrf},
    )
    pdp_id = _seed_pdp_and_baseline(
        migrated_instance.engine, store_id, migrated_instance.seams.blobs
    )

    r = c.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/load")
    assert r.status_code == 200, r.text
    body = r.json()
    assert "Nordic wool throw" in body["body"]
    assert body["version_kind"] == "baseline"
    # Exactly one CSS loaded, with its defined classes surfaced (the emission bound's allowlist).
    assert set(body["css"]["defined_classes"]) >= {"prose", "feature", "jdgm-widget"}
    assert body["admin_context"] == "Part-number table first."
    assert body["turn_count"] == 0 and body["undo_available"] is False
    assert body["greyed_media"] == []


# --- turn: overwrite + undo ------------------------------------------------------------------
def test_turn_overwrites_preserving_hazards_then_undo_restores(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c, "ed-turn@app.example")
    store_id = _connect(c, csrf)
    pdp_id = _seed_pdp_and_baseline(
        migrated_instance.engine, store_id, migrated_instance.seams.blobs
    )

    loaded = c.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/load").json()
    base_body = loaded["body"]

    # Turn 1 — SSE stream, applied.
    r1 = c.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/turn",
        json={"prompt": "make it punchier"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r1.status_code == 200
    events = _parse_sse(r1.text)
    kinds = [e["event"] for e in events]
    assert kinds[0] == "accepted" and "delta" in kinds and kinds[-1] == "complete"
    complete = next(e for e in events if e["event"] == "complete")["data"]
    assert complete["status"] == "applied"
    body1 = complete["body"]
    assert body1 != base_body
    # The load-bearing entities survived the turn verbatim (fence-and-mask did its job).
    assert '<script src="https://cdn.example.com/reviews.js"></script>' in body1
    assert '[size_chart id="7"]' in body1
    assert "@@PDPD" not in body1  # no mask sentinel leaks into the WIP
    assert complete["turn_count"] == 1

    # Turn 2 — overwrites again.
    r2 = c.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/turn",
        json={"prompt": "add a warmth note"},
        headers={"X-CSRF-Token": csrf},
    )
    body2 = next(e for e in _parse_sse(r2.text) if e["event"] == "complete")["data"]
    assert body2["turn_count"] == 2 and body2["body"] != body1

    # Undo → back to turn 1's body.
    u1 = c.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/undo", headers={"X-CSRF-Token": csrf}
    ).json()
    assert u1["undone"] is True and u1["turn_count"] == 1 and u1["body"] == body1

    # Undo → back to the pristine base.
    u2 = c.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/undo", headers={"X-CSRF-Token": csrf}
    ).json()
    assert u2["undone"] is True and u2["turn_count"] == 0 and u2["body"] == base_body

    # Undo on an empty stack — says so, does not error.
    u3 = c.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/undo", headers={"X-CSRF-Token": csrf}
    ).json()
    assert u3["undone"] is False and u3["message"] == "nothing to undo"


def test_a_model_failure_leaves_the_wip_unchanged(wired_app, migrated_instance):
    """A gateway error streams an error event and does not mutate the WIP (spec 01 §4)."""

    class BoomGateway:
        model_name = "boom"

        def complete(self, prompt, *, system=None):
            raise TimeoutError("the model did not respond")

    # Swap only the model seam; the blob/secret seams (and the seeded blobs) stay intact.
    wired_app.state.seams = dataclasses.replace(migrated_instance.seams, model=BoomGateway())

    c = TestClient(wired_app)
    csrf = _signup(c, "ed-boom@app.example")
    store_id = _connect(c, csrf)
    pdp_id = _seed_pdp_and_baseline(
        migrated_instance.engine, store_id, migrated_instance.seams.blobs
    )

    base = c.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/load").json()["body"]

    r = c.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/turn",
        json={"prompt": "rewrite everything"},
        headers={"X-CSRF-Token": csrf},
    )
    error = next(e for e in _parse_sse(r.text) if e["event"] == "error")["data"]
    assert error["status"] == "model_failed"
    assert error["turn_count"] == 0

    # The WIP is byte-for-byte what it was; no undo entry was created.
    after = c.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/load").json()
    assert after["body"] == base
    assert after["turn_count"] == 0 and after["undo_available"] is False


# --- save as draft ---------------------------------------------------------------------------
def test_save_as_draft_forks_a_draft_version(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c, "ed-draft@app.example")
    store_id = _connect(c, csrf)
    pdp_id = _seed_pdp_and_baseline(
        migrated_instance.engine, store_id, migrated_instance.seams.blobs
    )

    c.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/load")
    c.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/turn",
        json={"prompt": "punch it up"},
        headers={"X-CSRF-Token": csrf},
    )

    r = c.post(f"/stores/{store_id}/editor/pdps/{pdp_id}/draft", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200, r.text
    draft = r.json()
    assert draft["kind"] == "draft" and draft["turn_count"] == 1

    # A real pdp_version row exists, kind=draft, and it is deletable (draft economics, unit 3).
    with build_sessionmaker(migrated_instance.engine)() as db:
        row = db.get(PdpVersion, uuid.UUID(draft["version_id"]))
        assert row is not None and row.kind == "draft"
        assert row.pdp_id == pdp_id
        # The WIP itself is not a version — only the fork is.
        wip = db.scalar(select(WipState).where(WipState.pdp_id == pdp_id))
        assert wip is not None and wip.turn_count == 1


# --- guards ----------------------------------------------------------------------------------
def test_turn_and_draft_require_csrf(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c, "ed-csrf@app.example")
    store_id = _connect(c, csrf)
    pdp_id = _seed_pdp_and_baseline(
        migrated_instance.engine, store_id, migrated_instance.seams.blobs
    )
    c.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/load")
    assert (
        c.post(f"/stores/{store_id}/editor/pdps/{pdp_id}/turn", json={"prompt": "x"}).status_code
        == 403
    )
    assert c.post(f"/stores/{store_id}/editor/pdps/{pdp_id}/draft").status_code == 403


def test_editor_is_store_scoped(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c, "ed-owner@app.example")
    store_id = _connect(c, csrf)
    pdp_id = _seed_pdp_and_baseline(
        migrated_instance.engine, store_id, migrated_instance.seams.blobs
    )

    outsider = TestClient(wired_app)
    _signup(outsider, "ed-outsider@app.example")
    assert outsider.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/load").status_code == 403


# --- PDP-ownership guard (cross-tenant disclosure, issue #102) --------------------------------
# A body only the victim's store should ever see; if a guard is missing, it surfaces verbatim.
VICTIM_SECRET = '<p class="prose">VICTIM SECRET: margin is 4 percent. Part AW-3000.</p>'


def _seed_victim_pdp(engine, store_id, body: str) -> uuid.UUID:
    """A PDP + a live baseline in another store, carrying a recognisable body."""
    with build_sessionmaker(engine)() as db:
        sid = uuid.UUID(str(store_id))
        pdp = Pdp(store_id=sid, platform_product_id="victim-prod", url="https://victim.example/p/1")
        db.add(pdp)
        db.flush()
        db.add(
            PdpVersion(
                store_id=sid,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": body}),
                fields={"description": body},
                kind="baseline",
                provenance="pdpd_push",
            )
        )
        db.commit()
        return pdp.id


def test_every_editor_route_refuses_a_foreign_stores_pdp_and_writes_no_wip(
    wired_app, migrated_instance
):
    """Membership on the path store is not ownership of the path PDP (issue #102).

    The attacker is a *real member* of their own store, which even has a stylesheet — so a missing
    guard would 200, not 409 for lack of CSS. Every editor route under
    ``/stores/{attacker}/editor/pdps/{victim_pdp}/…`` must answer 404, exactly as the versions
    route already does, and none may leak the victim's body. Counterfactuals (non-vacuous):
    reverting the router ``_require_pdp`` guard makes ``/drafts`` return 200 with an (empty) body;
    reverting the service store-scoping makes ``/load`` return 200 carrying ``VICTIM_SECRET``.
    """
    engine = migrated_instance.engine
    blobs = migrated_instance.seams.blobs

    c = TestClient(wired_app)
    csrf = _signup(c, "ed-attacker@app.example")
    attacker_store = _connect(c, csrf)
    # Give the attacker a real editing-ready store (its own PDP + a stylesheet).
    _seed_pdp_and_baseline(engine, attacker_store, blobs, with_css=True)
    headers = {"X-CSRF-Token": csrf}

    victim = seed_connected_store(engine, email="ed-victim@seed.example")
    victim_pdp = _seed_victim_pdp(engine, victim.store_id, VICTIM_SECRET)

    base = f"/stores/{attacker_store}/editor/pdps/{victim_pdp}"
    responses = {
        "load": c.get(f"{base}/load"),
        "turn": c.post(f"{base}/turn", json={"prompt": "leak it"}, headers=headers),
        "undo": c.post(f"{base}/undo", headers=headers),
        "drafts": c.get(f"{base}/drafts"),
        "draft": c.post(f"{base}/draft", headers=headers),
        "discard": c.delete(f"{base}/drafts/{uuid.uuid4()}", headers=headers),
    }
    for name, r in responses.items():
        assert r.status_code == 404, f"{name}: expected 404, got {r.status_code} — {r.text}"
        assert "VICTIM SECRET" not in r.text, f"{name} leaked the victim's body"

    # A rejected load must not create the WIP row that the turn/draft routes would then read from.
    with build_sessionmaker(engine)() as db:
        wip = db.scalar(select(WipState).where(WipState.pdp_id == victim_pdp))
        assert wip is None, "a rejected load left a wip_state row keyed to the foreign PDP"


def test_load_pdp_service_refuses_a_foreign_store_and_writes_no_wip(migrated_instance):
    """The data-layer half (issue #102): ``load_pdp``'s version read is store-scoped.

    Even reached directly — without the route's ``_require_pdp`` in front — a PDP owned by another
    store reads as "no loadable version", never that store's body, and creates no WIP row.
    Counterfactual: routing the read back through the un-scoped ``_live_version`` returns the
    foreign store's session here instead of raising.
    """
    engine = migrated_instance.engine
    blobs = migrated_instance.seams.blobs

    store_a = seed_connected_store(engine, email="svc-a@seed.example")
    store_b = seed_connected_store(engine, email="svc-b@seed.example")
    with build_sessionmaker(engine)() as db:
        css_mod.ingest_uploaded_css(db, store_a.store_id, blobs, [STYLESHEET])  # A can preview
        db.commit()
    victim_pdp = _seed_victim_pdp(engine, store_b.store_id, VICTIM_SECRET)

    with build_sessionmaker(engine)() as db:
        with pytest.raises(editing_service.NoLoadableVersionError):
            editing_service.load_pdp(
                db,
                store_id=store_a.store_id,
                pdp_id=victim_pdp,
                user_id=store_a.user_id,
                blobs=blobs,
            )
        db.commit()

    with build_sessionmaker(engine)() as db:
        assert db.scalar(select(WipState).where(WipState.pdp_id == victim_pdp)) is None
