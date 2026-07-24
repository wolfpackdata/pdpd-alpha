"""THE M10 acceptance test — the milestone lens (ADR 0005; spec 06 §2; issue #109).

Milestone 10 seen through the one journey issue #109 puts at the head of its Acceptance: a person
on the road, on a phone, living the *viewer-and-revert* surface end to end —

    open the phone view (returning login only, mobile-scoped server-side)
      → **check catalog revenue** (the metrics read the mobile scope admits)
      → **fix a teammate's setting** — an admin opening metrics to a regular member — from the phone
      → **spot a bad batch** (browse the pages pdpd changed, and the bulk run behind them)
      → **revert the whole run from the phone** — the sole mobile write, a background job
      → and the batch is undone: **every page appended a `revert_of` version, zero credit debits
        across the whole batch, media pdpd added is untouched, and the activity log carries it**.

Every screen call rides the mobile surface header (``X-PDPD-Surface: mobile``), so the whole flow
is proven *through the server-side scope*, not through UI absence. The batch is driven to
**completion** by the real queue worker over a real per-instance Postgres (the spec-07 test seam),
against the **mock** Shopify adapter — no network egress, no live key.

``tests/component/test_mobile_scope.py`` proves the scope's negative space (every out-of-scope
route refused) and that a phone can *reach* and *enqueue* the batch revert;
``tests/component/test_bulk_revert.py`` proves the per-page revert semantics surface-agnostically.
This file is the milestone's headline: the on-the-road flow, from the mobile surface, driven to
batch-revert completion with the four guarantees measured off the rows.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.audit import AuditLog
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.identity import Store, StoreConnection, StoreUser, User
from pdpd.db.models.media import MediaItem
from pdpd.db.models.money import METER_DEBIT, CreditLedgerEntry
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.workers.runtime import Worker

pytestmark = pytest.mark.acceptance

_MOBILE = {"X-PDPD-Surface": "mobile"}
#: Three products from the mock fixture store — the "bad batch" the traveller reverts.
_GIDS = ("gid://shopify/Product/1001", "gid://shopify/Product/1002", "gid://shopify/Product/1003")


def _signup(client: TestClient, email: str) -> str:
    """Sign up over HTTP (sets the session cookie) and return the CSRF token."""
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return r.json()["csrf_token"]


def _seed_bad_batch(engine, adapter: MockShopifyAdapter, owner_email: str) -> dict:
    """Seed a store the signed-up owner administers, plus a completed 3-page bulk run to revert.

    Each page's live body is the mock storefront's own default; its baseline is that body **plus**
    additive prose (so the revert genuinely lands and the deterministic judge passes). The three
    run versions share one ``bulk_run_id`` — a run is one revertable unit (ADR 0002). A media item
    pdpd added sits on the first page: the fourth hard constraint says the revert must not strip it.
    """
    opened = dt.datetime.now(dt.UTC) - dt.timedelta(days=2)
    ran_at = dt.datetime.now(dt.UTC) - dt.timedelta(days=1)
    bulk_run_id = uuid.uuid4()
    pages: dict[str, dict] = {}

    with build_sessionmaker(engine)() as db:
        owner = db.scalar(select(User).where(User.email == owner_email))
        assert owner is not None, "the HTTP signup did not create the owner user"

        # A second, *regular* member — the teammate whose metrics access the admin will open.
        member = User(
            account_id=owner.account_id, email="road-teammate@example.com", password_hash="seeded"
        )
        db.add(member)
        db.flush()

        store = Store(
            account_id=owner.account_id,
            platform="shopify",
            name="Road Store",
            public_base_url="https://road.example",
        )
        db.add(store)
        db.flush()
        sid = store.id

        db.add(StoreUser(store_id=sid, user_id=owner.id, role="admin"))
        db.add(StoreUser(store_id=sid, user_id=member.id, role="regular"))
        db.add(
            StoreConnection(
                store_id=sid,
                scope="write",
                platform_identity_email=STORE_ACCOUNT_EMAIL,
                token_ref=f"store/{sid}/connection/write/token",
                granted_by=owner.id,
                status="active",
            )
        )
        db.add(
            FieldMapping(store_id=sid, pdp_field="description", platform_address="descriptionHtml")
        )

        for gid in _GIDS:
            product = adapter.read_product(gid)
            live = product.description_html or ""
            # The revert target only *adds* prose over what is live, so the judge passes.
            target = live + "<p>Fitment notes are listed in the manual.</p>"

            pdp = Pdp(
                store_id=sid,
                platform_product_id=gid,
                url=product.identifiers.url,
                title=product.identifiers.title,
            )
            db.add(pdp)
            db.flush()
            db.add(
                PdpVersion(
                    store_id=sid,
                    pdp_id=pdp.id,
                    content_hash=content_hash({"description": target}),
                    fields={"description": target},
                    kind="baseline",
                    provenance="pdpd_push",
                    live_from=opened,
                    live_until=ran_at,  # closed by the run's version at the same instant
                )
            )
            db.add(
                PdpVersion(
                    store_id=sid,
                    pdp_id=pdp.id,
                    content_hash=content_hash({"description": live}),
                    fields={"description": live},
                    kind="published",
                    provenance="pdpd_push",
                    bulk_run_id=bulk_run_id,
                    live_from=ran_at,
                    created_by=owner.id,
                )
            )
            pages[gid] = {"pdp_id": pdp.id, "live": live, "target": target}

        # A media asset pdpd put on the first page (never the primary slot). Seeded here, at the
        # revert boundary, so the claim under test is precisely "the revert leaves media alone".
        first = pages[_GIDS[0]]
        media = MediaItem(
            store_id=sid,
            pdp_id=first["pdp_id"],
            kind="image",
            blob_ref="store/media/road-hero.png",
            filename="road-hero.png",
            content_type="image/png",
            added_by_pdpd=True,
            state="published",
            position=2,
        )
        db.add(media)
        db.commit()

        return {
            "store_id": str(sid),
            "owner_id": owner.id,
            "member_id": member.id,
            "bulk_run_id": bulk_run_id,
            "pages": pages,
            "media_id": media.id,
        }


def _versions(engine, pdp_id: uuid.UUID) -> list[PdpVersion]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(PdpVersion)
                .where(PdpVersion.pdp_id == pdp_id)
                .order_by(PdpVersion.live_from.asc(), PdpVersion.created_at.asc())
            )
        )


def test_the_on_the_road_batch_revert_from_a_phone_end_to_end(app_client, migrated_instance):
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()

    csrf = _signup(app_client, "road-owner@example.com")
    fx = _seed_bad_batch(engine, adapter, "road-owner@example.com")
    s = fx["store_id"]
    run_id = fx["bulk_run_id"]
    write = {**_MOBILE, "X-CSRF-Token": csrf}

    # === on the road: check catalog revenue =====================================================
    metrics = app_client.get(f"/stores/{s}/metrics", headers=_MOBILE)
    assert metrics.status_code == 200, metrics.text

    # === fix a teammate's setting (admin, from the phone) =======================================
    member_id = fx["member_id"]
    grant = app_client.post(
        f"/stores/{s}/team/{member_id}/metrics-visibility",
        json={"metrics_visibility": True},
        headers=write,
    )
    assert grant.status_code == 200, grant.text
    assert grant.json()["metrics_visibility"] is True
    with build_sessionmaker(engine)() as db:
        seat = db.scalar(
            select(StoreUser).where(
                StoreUser.store_id == uuid.UUID(s), StoreUser.user_id == member_id
            )
        )
        assert seat.metrics_visibility is True, "the mobile admin write did not persist"

    # === spot the bad batch =====================================================================
    changed = app_client.get(f"/stores/{s}/changed-products", headers=_MOBILE)
    assert changed.status_code == 200, changed.text
    assert changed.json()["total"] == 3, changed.text
    a_pdp = str(fx["pages"][_GIDS[0]]["pdp_id"])
    versions = app_client.get(f"/stores/{s}/pdps/{a_pdp}/versions", headers=_MOBILE)
    assert versions.status_code == 200, versions.text
    assert any(v.get("bulk_run_id") == str(run_id) for v in versions.json()), "no run to revert"

    # === revert the whole run from the phone ====================================================
    resp = app_client.post(
        f"/stores/{s}/bulk-runs/{run_id}/revert", json={"confirm": True}, headers=write
    )
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["job_id"]

    # The enqueue itself bills nothing…
    with build_sessionmaker(engine)() as db:
        assert (
            db.scalars(select(CreditLedgerEntry).where(CreditLedgerEntry.kind == METER_DEBIT)).all()
            == []
        ), "enqueuing a batch revert wrote a meter debit"

    # …and the job is visible through the mobile jobs view (a mobile-scoped read).
    jobs = app_client.get(f"/stores/{s}/jobs", headers=_MOBILE)
    assert jobs.status_code == 200, jobs.text
    listed = {j["id"]: j for j in jobs.json()["jobs"]}
    assert job_id in listed and listed[job_id]["kind"] == "bulk", listed

    # === drive the batch to completion (the real queue worker) ==================================
    worker = Worker(engine, seams=migrated_instance.seams, adapter_factory=lambda _p, _b: adapter)
    assert worker.run_once() is True, "the worker claimed no job"

    # === the four guarantees, measured off the rows =============================================
    with build_sessionmaker(engine)() as db:
        from pdpd.db.models.jobs import Job

        job = db.get(Job, uuid.UUID(job_id))
        assert job.state == "succeeded", job.progress
        assert job.progress["pages"] == 3
        assert job.progress["reverted"] == 3
        assert job.progress["failed"] == 0

    # 1. Every page appended exactly one revert_of version, and the live body is back to baseline.
    for gid, page in fx["pages"].items():
        rows = _versions(engine, page["pdp_id"])
        assert len(rows) == 3, f"{gid}: a revert appended more than one version"
        appended = rows[-1]
        assert appended.provenance == "revert_of"
        assert appended.kind != "baseline"  # append-only: the baseline itself is never mutated
        assert adapter.read_product(gid).description_html == page["target"], f"{gid} did not revert"

    # 2. Zero credit debits across the whole batch (FR-5: a revert bills nothing).
    with build_sessionmaker(engine)() as db:
        debits = db.scalars(
            select(CreditLedgerEntry).where(CreditLedgerEntry.kind == METER_DEBIT)
        ).all()
        assert debits == [], "the batch revert wrote a meter debit to the credit ledger"

    # 3. Media pdpd added is untouched (the fourth hard constraint).
    with build_sessionmaker(engine)() as db:
        assert db.get(MediaItem, fx["media_id"]) is not None, "the revert stripped media pdpd added"

    # 4. The activity log carries the batch actions (a debugging + security requirement).
    with build_sessionmaker(engine)() as db:
        actions = db.scalars(select(AuditLog.action).where(AuditLog.store_id == uuid.UUID(s))).all()
        revert_actions = [a for a in actions if "revert" in a]
        assert len(revert_actions) >= 3, f"the batch's revert actions are not all logged: {actions}"

    # Append-only, from the other side: the original run still groups exactly its three pushes,
    # and the revert versions are grouped under a *different* run of their own (never folded in).
    with build_sessionmaker(engine)() as db:
        original = db.scalars(select(PdpVersion).where(PdpVersion.bulk_run_id == run_id)).all()
        assert len(original) == 3 and all(v.provenance == "pdpd_push" for v in original)
    revert_run_ids = {_versions(engine, p["pdp_id"])[-1].bulk_run_id for p in fx["pages"].values()}
    assert len(revert_run_ids) == 1 and revert_run_ids.pop() not in (None, run_id)
