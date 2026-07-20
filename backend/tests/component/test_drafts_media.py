"""Component: draft economics + additive-only media, end to end (spec 01 §4.3/§5, issue #34).

Over a wired app + real Postgres + the blob seam: the 10-draft cap and its discard prompt
(oldest = one-click default), draft delete cascading its media away, the media backend
(video refusal + the YouTube path, provenance always set, append-only positions, the primary
slot untouchable, reorder for non-primary items only, store-for-later). The whole surface is
sandboxed — no adapter is reachable from any media route (asserted in the sandbox unit test).
"""

from __future__ import annotations

import base64
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.catalog import css as css_mod
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.media import MediaItem
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash

pytestmark = pytest.mark.component

BASELINE_BODY = '<p class="prose">Nordic wool throw — warm, heavy, honest.</p>'
STYLESHEET = ".prose{color:#111;line-height:1.6}"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"fake-image-bytes"
PNG_B64 = base64.b64encode(PNG_BYTES).decode("ascii")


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


def _seed_pdp_and_baseline(engine, store_id: str, blobs) -> uuid.UUID:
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
        css_mod.ingest_uploaded_css(db, sid, blobs, [STYLESHEET])
        db.commit()
        return pdp.id


def _bootstrap(wired_app, migrated_instance, email: str):
    """A signed-in client with a connected store, a seeded PDP, and a loaded editor session."""
    c = TestClient(wired_app)
    csrf = _signup(c, email)
    store_id = _connect(c, csrf)
    pdp_id = _seed_pdp_and_baseline(
        migrated_instance.engine, store_id, migrated_instance.seams.blobs
    )
    c.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/load")
    return c, csrf, store_id, pdp_id


def _h(csrf: str) -> dict:
    return {"X-CSRF-Token": csrf}


# --- the 10-draft cap + discard prompt -------------------------------------------------------
def test_eleventh_draft_prompts_a_discard_then_saves_after_discarding(wired_app, migrated_instance):
    c, csrf, store_id, pdp_id = _bootstrap(wired_app, migrated_instance, "dm-cap@app.example")
    base = f"/stores/{store_id}/editor/pdps/{pdp_id}"

    saved_ids = []
    for _ in range(10):
        r = c.post(f"{base}/draft", headers=_h(csrf))
        assert r.status_code == 200, r.text
        saved_ids.append(r.json()["version_id"])

    listed = c.get(f"{base}/drafts").json()
    assert listed["cap"] == 10 and listed["count"] == 10

    # The 11th is refused with the discard prompt — oldest is the one-click default.
    over = c.post(f"{base}/draft", headers=_h(csrf))
    assert over.status_code == 409, over.text
    prompt = over.json()["detail"]
    assert prompt["reason"] == "draft_cap_reached" and prompt["cap"] == 10
    assert len(prompt["drafts"]) == 10
    default_discard = prompt["default_discard_version_id"]
    assert default_discard == prompt["drafts"][0]["version_id"]  # oldest, one-click default
    assert default_discard in saved_ids

    # Re-submit discarding the oldest → the save now succeeds, and the discarded draft is gone.
    ok = c.post(f"{base}/draft", json={"discard_version_id": default_discard}, headers=_h(csrf))
    assert ok.status_code == 200, ok.text
    after = c.get(f"{base}/drafts").json()
    assert after["count"] == 10  # discarded one, saved one
    assert default_discard not in {d["version_id"] for d in after["drafts"]}


def test_draft_delete_is_allowed_and_cascades_its_media(wired_app, migrated_instance):
    c, csrf, store_id, pdp_id = _bootstrap(wired_app, migrated_instance, "dm-cascade@app.example")
    base = f"/stores/{store_id}/editor/pdps/{pdp_id}"

    draft_id = c.post(f"{base}/draft", headers=_h(csrf)).json()["version_id"]

    # Attach media to that draft (its lifetime follows the draft).
    r = c.post(
        f"/stores/{store_id}/editor/media/image",
        json={
            "content_base64": PNG_B64,
            "filename": "throw.png",
            "content_type": "image/png",
            "target": "this_pdp",
            "pdp_id": str(pdp_id),
            "draft_version_id": draft_id,
        },
        headers=_h(csrf),
    )
    assert r.status_code == 200, r.text
    media_id = uuid.UUID(r.json()["id"])

    # Discard the draft → the media cascades away in the same act.
    dele = c.delete(f"{base}/drafts/{draft_id}", headers=_h(csrf))
    assert dele.status_code == 204, dele.text
    with build_sessionmaker(migrated_instance.engine)() as db:
        assert db.get(PdpVersion, uuid.UUID(draft_id)) is None
        assert db.get(MediaItem, media_id) is None  # cascade


# --- media backend ---------------------------------------------------------------------------
def test_video_file_is_refused_with_the_youtube_alternative(wired_app, migrated_instance):
    c, csrf, store_id, pdp_id = _bootstrap(wired_app, migrated_instance, "dm-video@app.example")
    r = c.post(
        f"/stores/{store_id}/editor/media/image",
        json={
            "content_base64": base64.b64encode(b"not really a video").decode("ascii"),
            "filename": "demo.mp4",
            "content_type": "video/mp4",
            "target": "store_for_later",
        },
        headers=_h(csrf),
    )
    assert r.status_code == 415, r.text
    assert "YouTube" in r.json()["detail"]


def test_youtube_link_is_accepted_as_its_own_kind(wired_app, migrated_instance):
    c, csrf, store_id, pdp_id = _bootstrap(wired_app, migrated_instance, "dm-yt@app.example")
    r = c.post(
        f"/stores/{store_id}/editor/media/youtube",
        json={
            "youtube_url": "https://www.youtube.com/watch?v=abc123",
            "target": "this_pdp",
            "pdp_id": str(pdp_id),
        },
        headers=_h(csrf),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "youtube_link"
    assert body["youtube_url"].endswith("abc123") and body["blob_ref"] is None
    assert body["added_by_pdpd"] is True and body["position"] == 1


def test_uploads_are_provenance_flagged_and_append_only_never_primary(wired_app, migrated_instance):
    c, csrf, store_id, pdp_id = _bootstrap(wired_app, migrated_instance, "dm-append@app.example")

    def _add_image(name: str) -> dict:
        r = c.post(
            f"/stores/{store_id}/editor/media/image",
            json={
                "content_base64": PNG_B64,
                "filename": name,
                "content_type": "image/png",
                "target": "this_pdp",
                "pdp_id": str(pdp_id),
            },
            headers=_h(csrf),
        )
        assert r.status_code == 200, r.text
        return r.json()

    one, two, three = _add_image("a.png"), _add_image("b.png"), _add_image("c.png")
    # Every pdpd upload carries the provenance flag; positions append after existing, never 0.
    assert all(m["added_by_pdpd"] is True for m in (one, two, three))
    assert [one["position"], two["position"], three["position"]] == [1, 2, 3]
    assert one["blob_ref"] is not None  # image bytes went to the blob seam

    listed = c.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/media").json()["items"]
    assert [m["position"] for m in listed] == [1, 2, 3]

    # Reorder the last item to the front — non-primary reorder renumbers, primary stays at 1..n.
    ro = c.post(
        f"/stores/{store_id}/editor/media/{three['id']}/reorder",
        json={"new_position": 1},
        headers=_h(csrf),
    )
    assert ro.status_code == 200, ro.text
    reordered = {
        m["id"]: m["position"]
        for m in c.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/media").json()["items"]
    }
    assert reordered[three["id"]] == 1
    assert sorted(reordered.values()) == [1, 2, 3]  # contiguous, none at the primary slot 0


def test_reorder_cannot_touch_the_primary_slot(wired_app, migrated_instance):
    c, csrf, store_id, pdp_id = _bootstrap(wired_app, migrated_instance, "dm-primary@app.example")
    item = c.post(
        f"/stores/{store_id}/editor/media/image",
        json={
            "content_base64": PNG_B64,
            "filename": "a.png",
            "content_type": "image/png",
            "target": "this_pdp",
            "pdp_id": str(pdp_id),
        },
        headers=_h(csrf),
    ).json()
    # Position 0 is the frozen primary slot — a reorder there is refused.
    r = c.post(
        f"/stores/{store_id}/editor/media/{item['id']}/reorder",
        json={"new_position": 0},
        headers=_h(csrf),
    )
    assert r.status_code == 409, r.text


def test_store_for_later_is_unplaced(wired_app, migrated_instance):
    c, csrf, store_id, pdp_id = _bootstrap(wired_app, migrated_instance, "dm-later@app.example")
    r = c.post(
        f"/stores/{store_id}/editor/media/image",
        json={
            "content_base64": PNG_B64,
            "filename": "later.png",
            "content_type": "image/png",
            "target": "store_for_later",
        },
        headers=_h(csrf),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pdp_id"] is None and body["position"] is None
    assert body["added_by_pdpd"] is True
    # It is not placed on the PDP's carousel.
    assert c.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/media").json()["items"] == []


def test_media_delete_renumbers_and_is_store_scoped(wired_app, migrated_instance):
    c, csrf, store_id, pdp_id = _bootstrap(wired_app, migrated_instance, "dm-del@app.example")

    ids = []
    for name in ("a.png", "b.png", "c.png"):
        r = c.post(
            f"/stores/{store_id}/editor/media/image",
            json={
                "content_base64": PNG_B64,
                "filename": name,
                "content_type": "image/png",
                "target": "this_pdp",
                "pdp_id": str(pdp_id),
            },
            headers=_h(csrf),
        )
        ids.append(r.json()["id"])

    # Delete the middle one → remaining positions stay contiguous.
    assert (
        c.delete(f"/stores/{store_id}/editor/media/{ids[1]}", headers=_h(csrf)).status_code == 204
    )
    positions = [
        m["position"]
        for m in c.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/media").json()["items"]
    ]
    assert positions == [1, 2]

    # An outsider with no seat on the store cannot see the media.
    outsider = TestClient(wired_app)
    _signup(outsider, "dm-outsider@app.example")
    assert outsider.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/media").status_code == 403


def test_media_routes_require_csrf(wired_app, migrated_instance):
    c, csrf, store_id, pdp_id = _bootstrap(wired_app, migrated_instance, "dm-csrf@app.example")
    r = c.post(
        f"/stores/{store_id}/editor/media/youtube",
        json={"youtube_url": "https://youtu.be/x", "target": "this_pdp", "pdp_id": str(pdp_id)},
    )
    assert r.status_code == 403


def test_provenance_flag_set_on_every_pdpd_upload_at_the_db(wired_app, migrated_instance):
    """Belt-and-braces: the DB rows themselves all carry added_by_pdpd = true (spec 03 §3)."""
    c, csrf, store_id, pdp_id = _bootstrap(wired_app, migrated_instance, "dm-prov@app.example")
    for name in ("a.png", "b.png"):
        c.post(
            f"/stores/{store_id}/editor/media/image",
            json={
                "content_base64": PNG_B64,
                "filename": name,
                "content_type": "image/png",
                "target": "this_pdp",
                "pdp_id": str(pdp_id),
            },
            headers=_h(csrf),
        )
    c.post(
        f"/stores/{store_id}/editor/media/youtube",
        json={"youtube_url": "https://youtu.be/x", "target": "store_for_later"},
        headers=_h(csrf),
    )
    with build_sessionmaker(migrated_instance.engine)() as db:
        total = db.scalar(select(func.count()).select_from(MediaItem))
        flagged = db.scalar(
            select(func.count()).select_from(MediaItem).where(MediaItem.added_by_pdpd.is_(True))
        )
        assert total == 3 and flagged == 3
