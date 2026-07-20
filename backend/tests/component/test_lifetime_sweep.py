"""Component: the draft/WIP lifetime sweeps as queue jobs (spec 01 §4.3/§13, issue #34).

The 30-day saved-draft and 3-day abandoned-WIP sweeps run as ordinary ``lifetime`` queue jobs,
claimed and driven by the worker runtime. Both are **clock-injectable** — a test advances the
clock via the job payload (or the sweep functions directly) instead of waiting real days. A swept
draft cascades its media away; a swept WIP loses nothing durable; the pristine baseline and
recent drafts/WIPs are never touched.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.catalog import css as css_mod
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.media import MediaItem
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.workers.lifetime import (
    enqueue_lifetime_sweep,
    sweep_abandoned_wips,
    sweep_expired_drafts,
)
from pdpd.workers.runtime import Worker

pytestmark = pytest.mark.component

BASELINE_BODY = '<p class="prose">Nordic wool throw.</p>'
STYLESHEET = ".prose{color:#111}"
PNG_B64 = "iVBORw0KGgo="  # a short valid base64 payload (bytes are opaque to the blob seam)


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


# --- the sweep as a queue job (clock injected via the payload) -------------------------------
def test_lifetime_job_sweeps_expired_drafts_and_wips_and_cascades_media(
    wired_app, migrated_instance
):
    engine = migrated_instance.engine
    c = TestClient(wired_app)
    csrf = _signup(c, "lt-sweep@app.example")
    store_id = _connect(c, csrf)
    pdp_id = _seed_pdp_and_baseline(engine, store_id, migrated_instance.seams.blobs)
    base = f"/stores/{store_id}/editor/pdps/{pdp_id}"

    c.get(f"{base}/load")  # creates the WIP (3-day horizon)
    draft_id = c.post(f"{base}/draft", headers={"X-CSRF-Token": csrf}).json()["version_id"]
    media = c.post(
        f"/stores/{store_id}/editor/media/image",
        json={
            "content_base64": PNG_B64,
            "filename": "throw.png",
            "content_type": "image/png",
            "target": "this_pdp",
            "pdp_id": str(pdp_id),
            "draft_version_id": draft_id,
        },
        headers={"X-CSRF-Token": csrf},
    ).json()

    # Enqueue the sweep with the clock advanced past both horizons (30 d / 3 d).
    future = dt.datetime.now(dt.UTC) + dt.timedelta(days=31)
    with build_sessionmaker(engine)() as db:
        jobs = enqueue_lifetime_sweep(db, now=future)
        assert len(jobs) == 1 and jobs[0].kind == "lifetime"
        db.commit()

    # A worker claims and runs the lifetime job — as a queue job, like any other.
    worker = Worker(engine, kinds=("lifetime",))
    assert worker.run_once() is True

    with build_sessionmaker(engine)() as db:
        assert db.get(PdpVersion, uuid.UUID(draft_id)) is None  # 30-day draft swept
        assert db.get(MediaItem, uuid.UUID(media["id"])) is None  # its media cascaded
        assert db.scalar(select(func.count()).select_from(WipState)) == 0  # 3-day WIP swept
        # The pristine baseline is permanent — never swept.
        baselines = db.scalar(
            select(func.count()).select_from(PdpVersion).where(PdpVersion.kind == "baseline")
        )
        assert baselines == 1


def test_lifetime_job_leaves_recent_drafts_and_wips_untouched(wired_app, migrated_instance):
    engine = migrated_instance.engine
    c = TestClient(wired_app)
    csrf = _signup(c, "lt-recent@app.example")
    store_id = _connect(c, csrf)
    pdp_id = _seed_pdp_and_baseline(engine, store_id, migrated_instance.seams.blobs)
    base = f"/stores/{store_id}/editor/pdps/{pdp_id}"

    c.get(f"{base}/load")
    draft_id = c.post(f"{base}/draft", headers={"X-CSRF-Token": csrf}).json()["version_id"]

    # Sweep at the real clock — nothing is past its horizon yet.
    with build_sessionmaker(engine)() as db:
        enqueue_lifetime_sweep(db, now=dt.datetime.now(dt.UTC))
        db.commit()
    assert Worker(engine, kinds=("lifetime",)).run_once() is True

    with build_sessionmaker(engine)() as db:
        assert db.get(PdpVersion, uuid.UUID(draft_id)) is not None  # young draft survives
        assert db.scalar(select(func.count()).select_from(WipState)) == 1  # young WIP survives


# --- clock injection at the sweep functions --------------------------------------------------
def test_sweep_functions_honor_the_injected_clock(wired_app, migrated_instance):
    engine = migrated_instance.engine
    c = TestClient(wired_app)
    csrf = _signup(c, "lt-fns@app.example")
    store_id = _connect(c, csrf)
    pdp_id = _seed_pdp_and_baseline(engine, store_id, migrated_instance.seams.blobs)
    sid = uuid.UUID(store_id)
    base = f"/stores/{store_id}/editor/pdps/{pdp_id}"
    c.get(f"{base}/load")
    c.post(f"{base}/draft", headers={"X-CSRF-Token": csrf})

    now = dt.datetime.now(dt.UTC)
    with build_sessionmaker(engine)() as db:
        # At the real clock nothing is due.
        assert sweep_expired_drafts(db, now=now, store_id=sid) == 0
        assert sweep_abandoned_wips(db, now=now, store_id=sid) == 0
        db.rollback()

    with build_sessionmaker(engine)() as db:
        # Past the horizons, exactly the one draft and the one WIP are due.
        assert sweep_expired_drafts(db, now=now + dt.timedelta(days=31), store_id=sid) == 1
        assert sweep_abandoned_wips(db, now=now + dt.timedelta(days=4), store_id=sid) == 1
        db.commit()


# --- enqueue: one job per connected store ----------------------------------------------------
def test_enqueue_lifetime_sweep_is_one_job_per_connected_store(wired_app, migrated_instance):
    engine = migrated_instance.engine
    a = TestClient(wired_app)
    _connect(a, _signup(a, "lt-a@app.example"))
    b = TestClient(wired_app)
    _connect(b, _signup(b, "lt-b@app.example"))

    with build_sessionmaker(engine)() as db:
        jobs = enqueue_lifetime_sweep(db)
        db.commit()
        # One lifetime job per connected store, all carrying the lifetime kind.
        assert len(jobs) == 2
        assert {j.kind for j in jobs} == {"lifetime"}
        assert len({j.store_id for j in jobs}) == 2
