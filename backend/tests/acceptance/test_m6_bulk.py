"""THE M6 acceptance test — the milestone lens (spec 01 §12/§15; FR-6; issue #78).

Milestone 6 seen through one end-to-end bulk run on the product's own isolation seam (a fresh
per-instance Postgres in a throwaway data dir — the "test instance" of spec 07), driving the real
app over HTTP against the **mock** Shopify adapter, the deterministic model-gateway **stub** and
the **test-mode** payment stub. No network egress exists anywhere in this file, and no live key.

The flow issue #78 specifies, in the order a merchant lives it:

    fresh test instance + one pinned mock storefront
      → the evidence gate **blocks fan-out** until one page has been taken to the live site and
        approved by hand
      → pdpd derives the buckets; the merchant **reorders** them (and cannot redefine them)
      → the forecast predicts a cap breach and **the three doors appear** — with the same numbers
        the meter will bill
      → the merchant walks the pre-buy door for real (checkout → provider webhook → credit), and
        the breach is gone because the window's ceiling moved, not because pdpd relaxed
      → the run executes **bucket by bucket, stopping between**
      → **the worker is killed mid-run and resumes: no double publish, no double bill**
      → the merchant tightens their cap; the run **halts at the cap** and hands the remainder back
        as a resumable saved bulk action
      → the **confidence sample** is stratified and bills nothing
      → the **review bucket** lists the pages pdpd left alone, with the reason for each
      → the run's **judge escalation rate** is recorded and under the D2 ceiling on this corpus.

Two words are load-bearing throughout.

**Approved.** A run owns an immutable copy of the scope a human signed off on, and the persisted
bucket plan is part of that record. Every assertion about what published is therefore an assertion
about the plan, never about a fresh re-resolution of the selection rule.

**Measured.** Every number checked below is counted from rows — ``bulk_page_outcome`` for pages,
``credit_ledger`` for money — and the two are compared against each other rather than each against
itself. In particular the cap assertions distinguish the merchant's **own cap number** from the
window's **ceiling** (``cap + funded``, ADR 0010): after a pre-buy the first is crossed by design
and the second never is, and this file measures both rather than asserting the comfortable one.

``frontend/src/bulk/*.test.tsx`` proves the surface half at the screen a merchant actually touches.
This one proves it against a real Postgres, the real staged-rollout worker, the real meter and the
real append-only version chain.
"""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from conftest import set_store_tier
from pdpd.adapters.normalized import MappedFieldWrite, PdpField
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.app.routers.billing import WEBHOOK_SECRET_KEY
from pdpd.billing import pricing, stripe
from pdpd.catalog.scan import normalize_template_signal
from pdpd.db.models.bulk import (
    BulkBucket,
    BulkBucketMember,
    BulkPageOutcome,
    BulkRun,
    SavedBulkAction,
)
from pdpd.db.models.catalog import CssTemplate, FieldMapping, Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.identity import User
from pdpd.db.models.jobs import Job
from pdpd.db.models.money import CreditLedgerEntry
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.stores import credits as credit_service
from pdpd.workers.runtime import Worker

pytestmark = pytest.mark.acceptance

#: The page the merchant edits, publishes and verifies by hand — the run's **evidence**. Odd, so
#: on the store's default theme template (an even fixture carries the "pagefly" builder variant).
EXEMPLAR_GID = "gid://shopify/Product/1033"

#: A page whose live copy is nothing like the evidence page's — flag-and-skip, the other half.
DIVERGENT_GID = "gid://shopify/Product/1023"

#: The pages the run publishes to. All odd → all on the default template, so the CSS-consistency
#: check has nothing to object to and they are the run's ordinary work.
WORK_GIDS = tuple(
    f"gid://shopify/Product/{n}"
    for n in range(1001, 1032, 2)
    if f"gid://shopify/Product/{n}" != DIVERGENT_GID
)

#: Pages on the *pagefly* template — the CSS-consistency mismatches, one half of the review bucket.
MISMATCH_GIDS = (
    "gid://shopify/Product/1002",
    "gid://shopify/Product/1004",
    "gid://shopify/Product/1006",
)
DIVERGENT_BODY = (
    "<table><tr><td>SKU</td><td>X-99</td></tr><tr><td>Fit</td><td>n/a</td></tr></table>"
)

#: The store's loaded stylesheet. Without one the CSS-consistency check is *unmeasurable*, and a
#: run over an unmeasurable check is an error on every page rather than the flow under test.
CSS = ".product__description{color:#111}.pdp-note{font-size:14px}"

#: NFR D2 (spec 05 §"Budget targets"; planning 01 §5): tier 1 resolves **≥95%** of bulk pages, so
#: the tier-2 escalation rate must stay at or under 5%. It is the one number that silently breaks
#: the unit economics, so the milestone measures it rather than assuming it.
D2_TIER1_ONLY_FLOOR = 0.95

#: The tier this flow's merchant is on. Bulk is a paid capability (issue #87), so the store has to
#: be on a paid tier for the run to be reachable at all; tier 1 is the one whose economics this
#: flow's cap and forecast assertions are written against ($0.01 a page, a $50 daily default).
ACCEPTANCE_TIER = pricing.TIER_1


class Storefront:
    """One pinned mock storefront every router and the worker share.

    ``build_adapter`` mints a fresh adapter (and fresh fixture state) per call — correct in
    production, wrong for an acceptance run where a page the run published has to still be
    published when the next read goes looking. Pinning one transport makes every path see the
    single storefront a merchant actually has.
    """

    def __init__(self) -> None:
        self.transport = MockShopifyTransport()

    def build(self, platform: str, budget=None):
        # ``budget`` is positional-or-keyword on purpose: the routers pass it by name, the
        # worker positionally, and this one double stands in for both.
        assert platform == "shopify"
        return MockShopifyAdapter(budget, transport=self.transport)

    def adapter(self) -> MockShopifyAdapter:
        return MockShopifyAdapter(transport=self.transport)

    def live(self, gid: str) -> str:
        return self.adapter().read_product(gid).description_html or ""

    def set_live(self, gid: str, body: str) -> None:
        self.adapter().write_fields(
            gid,
            (
                MappedFieldWrite(
                    field=PdpField.DESCRIPTION,
                    platform_address="descriptionHtml",
                    value=body,
                ),
            ),
        )


def _pin(monkeypatch, storefront: Storefront) -> None:
    """Every route that reaches the platform reads the one storefront under test."""
    for module in ("publish", "free_publish", "revert", "bulk"):
        monkeypatch.setattr(f"pdpd.app.routers.{module}.build_adapter", storefront.build)


def _signup(client: TestClient, email: str) -> str:
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return r.json()["csrf_token"]


def _connect(client: TestClient, csrf: str, engine=None) -> str:
    r = client.post(
        "/connect/read",
        json={
            "platform": "shopify",
            "consenting_email": STORE_ACCOUNT_EMAIL,
            "granted_scopes": ["read_products"],
            "shop_domain": "fixture-parts.myshopify.com",
            "public_base_url": "https://fixture-parts.example.com",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 201, r.text
    store_id = r.json()["store_id"]
    # Bulk is a paid capability (issue #87): a store is born free and free runs no bulk. This is a
    # paid merchant's flow, so the tier is bought here rather than assumed.
    if engine is not None:
        set_store_tier(engine, store_id, ACCEPTANCE_TIER)
    return store_id


def _drop_queued_ingest(engine, store_id: str) -> None:
    """Take the connect flow's ingestion job off the queue before the run's own jobs go on.

    Connecting a store enqueues an ingest, and this file is not a test of ingestion — M1's
    acceptance test owns that. Left on the queue it would (a) be the job the first ``run_once``
    claims, so the bulk assertions would be reading a run nothing had touched, and (b) fill the
    catalog with every fixture product, moving the ``catalog`` rule's target set out from under a
    run mid-flight. The pages below are seeded in exactly the post-ingestion shape instead, which
    is what makes the corpus small enough to reason about page by page.
    """
    with build_sessionmaker(engine)() as db:
        for job in db.scalars(select(Job).where(Job.store_id == uuid.UUID(store_id))):
            db.delete(job)
        db.commit()


def _seed_store_shape(engine, blobs, store_id: str) -> None:
    """The field mapping and the loaded stylesheet — the two preconditions a bulk run needs."""
    with build_sessionmaker(engine)() as db:
        db.add(
            FieldMapping(
                store_id=uuid.UUID(store_id),
                pdp_field="description",
                platform_address="descriptionHtml",
            )
        )
        db.add(
            CssTemplate(
                store_id=uuid.UUID(store_id),
                source="api",
                content_hash=blobs.put(CSS.encode("utf-8")),
                variant_signature="fixture-variant",
            )
        )
        db.commit()


def _seed_pdp(engine, store_id: str, storefront: Storefront, gid: str) -> str:
    """One PDP whose baseline **is** its live description — the post-ingestion state."""
    product = storefront.adapter().read_product(gid)
    live = product.description_html or ""
    sid = uuid.UUID(store_id)
    with build_sessionmaker(engine)() as db:
        pdp = Pdp(
            store_id=sid,
            platform_product_id=gid,
            sku=gid.rsplit("/", 1)[-1],
            title=product.identifiers.title,
            url=product.identifiers.url,
            template_ref=normalize_template_signal(product.template_signal),
        )
        db.add(pdp)
        db.flush()
        db.add(
            PdpVersion(
                store_id=sid,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": live}),
                fields={"description": live},
                kind="baseline",
                provenance="pdpd_push",
            )
        )
        db.commit()
        return str(pdp.id)


def _set_wip(engine, store_id: str, pdp_id: str, body: str) -> None:
    """Put the merchant's current option on the WIP side — one "edit" in the editor's terms."""
    sid, pid = uuid.UUID(store_id), uuid.UUID(pdp_id)
    with build_sessionmaker(engine)() as db:
        user_id = db.scalar(select(User.id))
        wip = db.scalar(select(WipState).where(WipState.pdp_id == pid))
        if wip is None:
            db.add(
                WipState(
                    store_id=sid,
                    pdp_id=pid,
                    user_id=user_id,
                    current_fields={"description": body},
                    undo_stack=[],
                )
            )
        else:
            wip.current_fields = {"description": body}
        db.commit()


def _outcomes(engine, run_id: str) -> dict[uuid.UUID, BulkPageOutcome]:
    with build_sessionmaker(engine)() as db:
        rows = db.scalars(
            select(BulkPageOutcome).where(BulkPageOutcome.bulk_run_id == uuid.UUID(run_id))
        ).all()
        for row in rows:
            db.expunge(row)
        return {row.pdp_id: row for row in rows}


def _run_debits(engine, run_id: str) -> list[CreditLedgerEntry]:
    """Every meter debit attributed to this run — the money side, read independently of pages."""
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(CreditLedgerEntry).where(
                    CreditLedgerEntry.bulk_run_id == uuid.UUID(run_id),
                    CreditLedgerEntry.kind == "meter_debit",
                )
            )
        )


def _versions_of_run(engine, run_id: str, pdp_id: uuid.UUID) -> list[PdpVersion]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(PdpVersion).where(
                    PdpVersion.pdp_id == pdp_id,
                    PdpVersion.bulk_run_id == uuid.UUID(run_id),
                )
            )
        )


def _spent_today(engine, store_id: str) -> int:
    with build_sessionmaker(engine)() as db:
        start, end = credit_service.day_window()
        return credit_service.metered_spend_micros(
            db, store_id=uuid.UUID(store_id), since=start, until=end
        )


def _worker(migrated_instance, storefront: Storefront, *, lease_seconds: int = 300) -> Worker:
    return Worker(
        migrated_instance.engine,
        seams=migrated_instance.seams,
        adapter_factory=storefront.build,
        lease_seconds=lease_seconds,
    )


def _pre_buy(client, wired_app, csrf: str, store_id: str, credit_micros: int) -> int:
    """Walk the pre-buy door for real: checkout → provider webhook → credit on the ledger.

    Test mode only, through the stub gateway the instance ships with. Nothing is credited by the
    checkout call — the money is credited when the provider says it moved, which is the property
    that makes this a purchase rather than a button.
    """
    started = client.post(
        f"/stores/{store_id}/billing/credits/checkout",
        json={"credit_micros": credit_micros},
        headers={"X-CSRF-Token": csrf},
    )
    assert started.status_code == 201, started.text
    session_id = started.json()["provider_session_id"]
    assert session_id.startswith("cs_test_"), "a live-mode session must never appear in a test"

    body = json.dumps(
        {
            "id": f"evt_test_{uuid.uuid4().hex}",
            "type": "checkout.session.completed",
            "livemode": False,
            "data": {"object": {"id": session_id}},
        }
    ).encode("utf-8")
    secret = wired_app.state.seams.secrets.get_or_create(WEBHOOK_SECRET_KEY)
    applied = client.post(
        "/billing/webhooks/stripe",
        content=body,
        headers={
            "Content-Type": "application/json",
            stripe.SIGNATURE_HEADER: stripe.sign_payload(body, secret),
        },
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["status"] == "credited"
    return int(applied.json()["credited_micros"])


def test_m6_acceptance_flow(wired_app, migrated_instance, monkeypatch):
    engine = migrated_instance.engine
    storefront = Storefront()
    _pin(monkeypatch, storefront)
    client = TestClient(wired_app)
    unit = pricing.unit_price_micros(ACCEPTANCE_TIER)

    # --- the instance under test IS a fresh test instance (spec 07 seam) -----------------------
    health = client.get("/health").json()
    assert health["instance"]["is_production_default"] is False
    assert health["database"]["connected"] is True

    csrf = _signup(client, "m6-bulk@app.example")
    headers = {"X-CSRF-Token": csrf}
    store_id = _connect(client, csrf, engine)
    _drop_queued_ingest(engine, store_id)
    _seed_store_shape(engine, migrated_instance.seams.blobs, store_id)
    granted = client.post(
        f"/stores/{store_id}/publish/consent",
        json={"consenting_email": STORE_ACCOUNT_EMAIL, "granted_scopes": ["write_products"]},
        headers=headers,
    )
    assert granted.status_code == 201, granted.text

    # The catalog as pdpd holds it after ingestion: the evidence page, the work, and the two pages
    # that will end up in the review bucket.
    storefront.set_live(DIVERGENT_GID, DIVERGENT_BODY)
    all_gids = (EXEMPLAR_GID, *WORK_GIDS, *MISMATCH_GIDS, DIVERGENT_GID)
    pdp_ids = {gid: _seed_pdp(engine, store_id, storefront, gid) for gid in all_gids}
    live_before = {gid: storefront.live(gid) for gid in all_gids}

    # === 1. the setup auto-saves, and a run opens against a frozen copy of it =================
    autosaved = client.put(
        f"/stores/{store_id}/bulk/autosave", json={"rule": {"kind": "catalog"}}, headers=headers
    )
    assert autosaved.status_code == 200, autosaved.text
    assert autosaved.json()["snapshot_size"] == len(all_gids)
    named = client.post(
        f"/stores/{store_id}/bulk/saved-actions",
        json={"label": "Winter description refresh"},
        headers=headers,
    )
    assert named.status_code == 201, named.text

    opened = client.post(
        f"/stores/{store_id}/bulk-runs",
        json={"saved_bulk_action_id": named.json()["id"]},
        headers=headers,
    )
    assert opened.status_code == 201, opened.text
    run_id = opened.json()["id"]
    assert opened.json()["state"] == "pending_evidence", (
        "a run starts, and only starts, un-evidenced"
    )

    # === 2. THE EVIDENCE GATE BLOCKS FAN-OUT =================================================
    # Not "the button is disabled": the server refuses, and it refuses every route that could move
    # a page. The report says so before the click, and names every gate that is refusing.
    blocked = client.get(f"/stores/{store_id}/bulk-runs/{run_id}").json()
    assert blocked["can_fan_out"] is False
    assert any("verified by hand" in reason for reason in blocked["blocked_reasons"])
    refused = client.post(f"/stores/{store_id}/bulk-runs/{run_id}/start", headers=headers)
    assert refused.status_code == 409, refused.text
    assert (
        client.get(f"/stores/{store_id}/bulk-runs/{run_id}").json()["state"] == "pending_evidence"
    )
    assert _outcomes(engine, run_id) == {}, "a run behind the gate touched a page"

    # The merchant takes ONE page through the editor to the live site, by hand.
    exemplar_pdp = pdp_ids[EXEMPLAR_GID]
    approved_body = live_before[EXEMPLAR_GID] + "<p>Free returns for thirty days, no questions.</p>"
    _set_wip(engine, store_id, exemplar_pdp, approved_body)
    hand_publish = client.post(f"/stores/{store_id}/publish/pdps/{exemplar_pdp}", headers=headers)
    assert hand_publish.status_code == 200, hand_publish.text
    assert hand_publish.json()["status"] == "published"
    assert storefront.live(EXEMPLAR_GID) == approved_body, "the exemplar is live, not merely saved"
    exemplar_version_id = hand_publish.json()["version_id"]

    # Approval is explicit — an attestation, not a checkbox pdpd ticks for them.
    unapproved = client.post(
        f"/stores/{store_id}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": exemplar_version_id, "approved": False},
        headers=headers,
    )
    assert unapproved.status_code == 400, unapproved.text
    evidenced = client.post(
        f"/stores/{store_id}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": exemplar_version_id, "approved": True},
        headers=headers,
    )
    assert evidenced.status_code == 200, evidenced.text
    assert evidenced.json()["state"] == "approved"
    assert evidenced.json()["evidence"]["complete"] is True
    assert evidenced.json()["evidence"]["stale"] is False

    # === 3. BUCKETS: DERIVED BY pdpd, ORDERED BY THE MERCHANT ================================
    derived = client.post(f"/stores/{store_id}/bulk-runs/{run_id}/buckets", headers=headers)
    assert derived.status_code == 200, derived.text
    plan = derived.json()
    assert len(plan["buckets"]) >= 2, "a staged rollout needs more than one stage"
    assert plan["total_pages"] == len(all_gids)
    assert sum(b["size"] for b in plan["buckets"]) == len(all_gids), "the buckets partition the set"
    # The size fallback is a value, never a silence — and here it is announced either way.
    assert isinstance(plan["size_fallback"], bool)
    assert plan["announcement"]
    # The two dimension questions are answered separately, so the surface can render both without
    # appearing to disagree with itself (issue #82, NB-4).
    assert set(plan["dimensions_considered"]) | set(plan["dimensions_not_considered"]) == set(
        plan["dimensions_with_data"]
    )
    # Collections are now ingested per product (#80): the departmental fixture products carry
    # membership, so the collection dimension is *measured* here rather than reported unavailable.
    # (It is not the chosen break for this selection: it includes the no-collection pathology
    # products, so it lacks full coverage — but a finding may now name it, which #75's honesty rule
    # forbade while pdpd had never read collections.)
    assert "collection" in plan["dimensions_with_data"], "collections are ingested now (#80)"
    assert "collection" not in plan["dimensions_without_data"]

    # Ordering only. There is no route that redefines a bucket, and a reorder that is not a
    # permutation is refused rather than quietly applied.
    ids = [b["id"] for b in plan["buckets"]]
    not_a_permutation = client.post(
        f"/stores/{store_id}/bulk-runs/{run_id}/buckets/order",
        json={"bucket_ids": ids[:-1]},
        headers=headers,
    )
    assert not_a_permutation.status_code == 422, not_a_permutation.text
    # The merchant's own order. They want the two ranges they are least sure about first — the
    # page whose copy is nothing like the rest, and one range on a different template — so those
    # buckets go to the front. This is exactly the freedom §12.5 gives them: they moved buckets,
    # they did not define one, and the run below walks **their** order.
    with build_sessionmaker(engine)() as db:
        first_ids = list(
            db.scalars(
                select(BulkBucketMember.bucket_id)
                .where(
                    BulkBucketMember.bulk_run_id == uuid.UUID(run_id),
                    BulkBucketMember.pdp_id.in_(
                        [uuid.UUID(pdp_ids[DIVERGENT_GID]), uuid.UUID(pdp_ids[MISMATCH_GIDS[0]])]
                    ),
                )
                .distinct()
            )
        )
    front = [str(b) for b in first_ids]
    merchant_order = front + [b for b in ids if b not in front]
    assert sorted(merchant_order) == sorted(ids)
    reordered = client.post(
        f"/stores/{store_id}/bulk-runs/{run_id}/buckets/order",
        json={"bucket_ids": merchant_order},
        headers=headers,
    )
    assert reordered.status_code == 200, reordered.text
    assert [b["id"] for b in reordered.json()] == merchant_order
    assert [b["user_order"] for b in reordered.json()] == sorted(
        b["user_order"] for b in reordered.json()
    )

    # === 4. THE FORECAST AND THE THREE DOORS =================================================
    generous = client.get(f"/stores/{store_id}/bulk-runs/{run_id}/forecast").json()
    billable = generous["billable_pages"]
    assert generous["plan_pages"] == len(all_gids)
    assert generous["evidence_page_excluded"] is True, "the run publishes nothing to the exemplar"
    assert billable == len(all_gids) - 1
    # THE SAME NUMBER THE METER WILL BILL — the forecast is the meter's own function over the plan.
    assert generous["forecast_micros"] == pricing.charge_micros(ACCEPTANCE_TIER, billable)
    assert generous["breach_predicted"] is False
    assert [d for d in generous["doors"]] == [], "three choices against a cap that will not break"

    # The merchant sets a brake that this run does not fit inside.
    tight_cap = generous["forecast_micros"] - unit
    capped = client.put(
        f"/stores/{store_id}/billing/caps",
        json={"daily_micros": tight_cap, "monthly_micros": 100 * generous["forecast_micros"]},
        headers=headers,
    )
    assert capped.status_code == 200, capped.text

    breach = client.get(f"/stores/{store_id}/bulk-runs/{run_id}/forecast").json()
    assert breach["breach_predicted"] is True
    assert breach["binding_cap"] == "daily"
    assert breach["forecast_micros"] == generous["forecast_micros"], "the forecast is the plan's"
    doors = {d["kind"]: d for d in breach["doors"]}
    assert set(doors) == {"pre_buy", "run_to_cap", "save_for_approval"}, "spec 01 §12.4's three"
    assert doors["pre_buy"]["credit_needed_micros"] == breach["forecast_micros"] - tight_cap
    assert doors["pre_buy"]["price_micros"] < doors["pre_buy"]["credit_needed_micros"], "25% off"
    assert doors["run_to_cap"]["pages_now"] == breach["pages_before_cap"]
    assert doors["run_to_cap"]["pages_now"] + doors["run_to_cap"]["pages_remaining"] == billable, (
        "the door's arithmetic is the run's, not a second opinion"
    )
    assert doors["save_for_approval"]["pages_now"] == 0

    # === 5. THE PRE-BUY DOOR, WALKED FOR REAL ================================================
    # ADR 0010 / D-022: a cap brakes UNFUNDED spend. Buying the shortfall raises **this window's**
    # ceiling by exactly what was bought, so the door delivers the run it promises.
    shortfall = doors["pre_buy"]["credit_needed_micros"]
    credited = _pre_buy(client, wired_app, csrf, store_id, shortfall)
    assert credited == shortfall

    funded = client.get(f"/stores/{store_id}/bulk-runs/{run_id}/forecast").json()
    assert funded["daily_funded_micros"] == shortfall
    assert funded["breach_predicted"] is False, "the pre-buy door promised this run would run"
    assert funded["daily_cap_micros"] == tight_cap, "the merchant's own cap number did not move"
    assert funded["doors"] == []

    usage = client.get(f"/stores/{store_id}/billing/usage").json()
    assert usage["daily"]["funded_micros"] == shortfall
    assert usage["daily"]["cap_micros"] == tight_cap
    # Headroom is measured against cap + funded, which is why it exceeds cap − spent.
    assert (
        usage["daily"]["headroom_micros"] == tight_cap + shortfall - usage["daily"]["spent_micros"]
    )

    # === 6. THE STAGED ROLLOUT: ONE BUCKET, THEN A STOP =======================================
    started = client.post(f"/stores/{store_id}/bulk-runs/{run_id}/start", headers=headers)
    assert started.status_code == 200, started.text
    assert started.json()["state"] == "running"
    assert started.json()["job_id"], "a started run is a queued job, not a synchronous publish"

    worker = _worker(migrated_instance, storefront)
    assert worker.run_once() is True
    first = client.get(f"/stores/{store_id}/bulk-runs/{run_id}").json()
    assert first["state"] == "paused_between_buckets", (
        "the run did not stop for the merchant's look at catalog scale"
    )
    report = client.get(f"/stores/{store_id}/bulk-runs/{run_id}/report").json()
    settled_after_one = sum(b["size"] - b["remaining"] for b in report["buckets"])
    assert 0 < settled_after_one < len(all_gids), "one claim published more than one bucket"
    assert [b["state"] for b in report["buckets"]].count("done") == 1

    # === 7. KILL THE WORKER MID-RUN, RESUME: NO DOUBLE PUBLISH, NO DOUBLE BILL ================
    class _CrashOnceAdapter(MockShopifyAdapter):
        """Dies on one page's read-back — a worker killed mid-bucket, reproducibly."""

        armed = False
        crash_url = ""

        def read_public_page(self, url):  # type: ignore[override]
            if type(self).armed and url == type(self).crash_url:
                type(self).armed = False
                raise RuntimeError("worker killed mid-page")
            return super().read_public_page(url)

    class _CrashingStorefront(Storefront):
        def build(self, platform: str, budget=None):
            assert platform == "shopify"
            return _CrashOnceAdapter(budget, transport=self.transport)

    crashing = _CrashingStorefront()
    crashing.transport = storefront.transport

    resumed = client.post(f"/stores/{store_id}/bulk-runs/{run_id}/continue", headers=headers)
    assert resumed.status_code == 200, resumed.text

    # Crash on the **second** unsettled page of the bucket the resumed claim will walk, so the kill
    # lands with one page of this claim already committed and one page mid-flight — the shape a
    # real worker death has, and the only shape in which "resume without double-publishing" is a
    # claim about anything. The walk order is bucket ``user_order``, then pdp id, so it is read off
    # the persisted plan rather than guessed.
    already = set(_outcomes(engine, run_id))
    with build_sessionmaker(engine)() as db:
        pending = list(
            db.execute(
                select(Pdp.url)
                .join(BulkBucketMember, BulkBucketMember.pdp_id == Pdp.id)
                .join(BulkBucket, BulkBucket.id == BulkBucketMember.bucket_id)
                .where(
                    BulkBucketMember.bulk_run_id == uuid.UUID(run_id),
                    Pdp.id.notin_(already or {uuid.uuid4()}),
                )
                .order_by(BulkBucket.user_order, Pdp.id)
            ).scalars()
        )
    assert len(pending) >= 2, "the corpus left no bucket with two unsettled pages to kill inside"
    _CrashOnceAdapter.crash_url = pending[1]
    _CrashOnceAdapter.armed = True

    # Lease cutoff just behind now: the dead worker's claim is unambiguously expired, which is
    # what a restarted worker sees.
    _worker(migrated_instance, crashing, lease_seconds=-1).run_once()  # dies part-way
    after_crash = set(_outcomes(engine, run_id))
    assert after_crash != already, "the kill landed before the claim did any work"
    _worker(migrated_instance, storefront, lease_seconds=-1).run_once()  # a restart finishes it

    # Exactly one version and exactly one debit per page this run published — anywhere in the run.
    outcomes = _outcomes(engine, run_id)
    published_pdps = [p for p, o in outcomes.items() if o.outcome == "published"]
    assert published_pdps, "the kill/resume proved nothing — no page had published yet"
    for pdp_id in published_pdps:
        # At most one — never two. Exactly-one would be the wrong assertion: the **evidence page**
        # is settled as ``published`` while the run writes nothing to it (it already carries the
        # copy a human published and verified), so it has no version of this run's at all.
        assert len(_versions_of_run(engine, run_id, pdp_id)) <= 1, f"{pdp_id} was published twice"
    debits = _run_debits(engine, run_id)
    assert len({d.version_id for d in debits}) == len(debits), "a version was billed twice"
    assert len({d.attributes["pdp_id"] for d in debits}) == len(debits), "a page was billed twice"

    # === 8. THE CAP HALT LEAVES A RESUMABLE SAVED BULK ACTION =================================
    # The merchant tightens their brake mid-run. The number is derived from what the ledger has
    # actually recorded, not from the forecast: the forecast is an **upper bound on the plan**
    # (skipped, flagged and sampled pages bill nothing), so a cap computed from it would leave
    # headroom and the run would simply finish. Setting the cap to ``spent − funded`` puts the
    # window's ceiling (``cap + funded``) exactly at what has already been spent, so the very next
    # page does not fit — which is the cap **predicted**, one page early, never hit.
    with build_sessionmaker(engine)() as db:
        planned = db.scalar(
            select(func.count())
            .select_from(BulkBucketMember)
            .where(BulkBucketMember.bulk_run_id == uuid.UUID(run_id))
        )

    def _state() -> str:
        return client.get(f"/stores/{store_id}/bulk-runs/{run_id}").json()["state"]

    # The merchant keeps looking and carrying on, bucket by bucket, until they have spent enough
    # for the tightened cap below to be a number they could plausibly type.
    while (
        _state() == "paused_between_buckets"
        and _spent_today(engine, store_id) < 2 * shortfall
        and len(_outcomes(engine, run_id)) < planned
    ):
        again = client.post(f"/stores/{store_id}/bulk-runs/{run_id}/continue", headers=headers)
        assert again.status_code == 200, again.text
        assert worker.run_once() is True

    spent_at_halt = _spent_today(engine, store_id)
    outcomes = _outcomes(engine, run_id)
    assert _state() == "paused_between_buckets", (
        f"the run is {_state()!r} already; there is no cap halt left to test"
    )
    assert planned > len(outcomes), "every planned page is settled; nothing is left to halt"
    assert spent_at_halt > shortfall, "the cap below would be non-positive"

    lowered = client.put(
        f"/stores/{store_id}/billing/caps",
        json={"daily_micros": spent_at_halt - shortfall},
        headers=headers,
    )
    assert lowered.status_code == 200, lowered.text

    carried = client.post(f"/stores/{store_id}/bulk-runs/{run_id}/continue", headers=headers)
    assert carried.status_code == 200, carried.text
    assert worker.run_once() is True

    final_state = client.get(f"/stores/{store_id}/bulk-runs/{run_id}").json()["state"]
    assert final_state == "stopped_at_cap", (
        f"the run ended {final_state!r}; the tightened cap should have halted it"
    )

    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, uuid.UUID(run_id))
        assert run.remainder_saved_action_id is not None, "the remainder was not handed back"
        remainder = db.get(SavedBulkAction, run.remainder_saved_action_id)
        assert remainder.status == "named"
        assert remainder.selection_rule_kind == run.selection_rule_kind
        assert remainder.exemplar_version_id == run.exemplar_version_id
        remainder_size = remainder.resolved_snapshot["size"]
        remainder_id = str(remainder.id)
        assert run.totals["stopped_at_cap"] is True
        assert run.totals["remaining_at_cap"] == remainder_size
    assert remainder_size > 0

    # Resumable means resumable: a fresh run opens against it, back at the evidence gate — the
    # remainder is a new approval, which is the point of handing it back rather than queueing it.
    reopened = client.post(
        f"/stores/{store_id}/bulk-runs",
        json={"saved_bulk_action_id": remainder_id},
        headers=headers,
    )
    assert reopened.status_code == 201, reopened.text
    assert reopened.json()["state"] == "pending_evidence"
    assert reopened.json()["can_fan_out"] is False

    # === 9. THE CAP WAS PREDICTED, NEVER HIT — and D-022 is measured, not asserted ============
    spent = _spent_today(engine, store_id)
    with build_sessionmaker(engine)() as db:
        cap_row = credit_service.spend_cap_for(db, store_id=uuid.UUID(store_id))
        own_cap = cap_row.daily_micros
    ceiling = own_cap + shortfall
    assert spent <= ceiling, "the ledger crossed the window's ceiling — the brake failed"
    assert spent > own_cap, (
        "this run never exceeded the merchant's own cap number, so it does not exercise the "
        "pre-buy case the surface has to explain (D-022)"
    )
    assert spent - own_cap <= shortfall, "spend exceeded the cap by more than was pre-bought"

    # === 10. THE CONFIDENCE SAMPLE — a sample, and free =======================================
    # Re-read: the ledger has moved since the kill/resume check, and the sample assertions are
    # about the run as it finally stands.
    debits = _run_debits(engine, run_id)
    sample = client.get(f"/stores/{store_id}/bulk-runs/{run_id}/sample").json()
    assert sample["billed_micros"] == 0, "a page shown for confidence was billed for"
    assert sample["size"] > 0
    assert sample["size"] <= sample["cap"]
    assert all(page["stratum"] for page in sample["pages"]), "a sampled page with no reason"
    assert set(sample["strata_represented"]) == {p["stratum"] for p in sample["pages"]}
    assert set(sample["strata_represented"]) & set(sample["strata_absent"]) == set()
    sampled_ids = {uuid.UUID(p["pdp_id"]) for p in sample["pages"]}
    billed_ids = {
        uuid.UUID(str((d.attributes or {}).get("pdp_id"))) for d in debits if d.attributes
    }
    with build_sessionmaker(engine)() as db:
        billed_ids |= {
            uuid.UUID(str((row.attributes or {}).get("pdp_id")))
            for row in db.scalars(
                select(CreditLedgerEntry).where(
                    CreditLedgerEntry.bulk_run_id == uuid.UUID(run_id),
                    CreditLedgerEntry.kind == "meter_debit",
                )
            )
            if row.attributes and row.attributes.get("pdp_id")
        }
    assert sampled_ids & billed_ids == set(), "a sampled page has a debit against it"

    # === 11. THE REVIEW BUCKET, LISTED WITH REASONS ==========================================
    review = client.get(f"/stores/{store_id}/bulk-runs/{run_id}/review").json()
    final_report = client.get(f"/stores/{store_id}/bulk-runs/{run_id}/report").json()
    assert review["size"] == final_report["review_bucket_pages"], (
        "the list the merchant is routed to and the number on the report disagree"
    )
    reviewed = {p["pdp_id"]: p for p in review["pages"]}
    # The two kinds the merchant ordered first, so a cap halt later cannot make this vacuous: a
    # page on another template, and a page whose live copy the evidence describes nothing about.
    assert pdp_ids[MISMATCH_GIDS[0]] in reviewed, "a page on another template was published anyway"
    assert reviewed[pdp_ids[MISMATCH_GIDS[0]]]["outcome"] == "css_mismatch"
    assert pdp_ids[DIVERGENT_GID] in reviewed, "a wildly different page was published anyway"
    assert reviewed[pdp_ids[DIVERGENT_GID]]["outcome"] == "flagged_skipped"
    # And the list is **exactly** the run's own record of pages it left alone — no more, no fewer.
    # Read from the outcome rows independently of the endpoint, so the two can disagree and be
    # caught rather than being the same read twice.
    expected_review = {
        str(pdp_id)
        for pdp_id, outcome in _outcomes(engine, run_id).items()
        if outcome.outcome in ("flagged_skipped", "css_mismatch", "judge_failed")
    }
    assert set(reviewed) == expected_review
    for page in review["pages"]:
        assert page["detail"], "a review page with no reason surfaces nothing"
        assert page["title"] and page["url"], "a merchant cannot go and look at an id"
    # And those pages are UNTOUCHED on the storefront, not merely annotated.
    for gid in (MISMATCH_GIDS[0], DIVERGENT_GID):
        assert storefront.live(gid) == live_before[gid]

    # === 12. THE JUDGE ESCALATION RATE IS RECORDED AND UNDER THE D2 CEILING ===================
    judge = final_report["judge"]
    assert judge["judged"] > 0, "a rate over zero judged pages is unmeasured, not 100%"
    assert judge["judged"] == judge["tier1"] + judge["tier2"]
    assert judge["tier1_only_rate"] is not None
    assert judge["tier1_only_rate"] >= D2_TIER1_ONLY_FLOOR, (
        f"tier-2 escalation is {1 - judge['tier1_only_rate']:.1%} on this corpus, over the D2 "
        f"ceiling of {1 - D2_TIER1_ONLY_FLOOR:.0%} — the number that silently breaks the economics"
    )

    # === 13. THE PAGE RECORD AND THE MONEY RECORD AGREE ======================================
    reconciliation = client.get(f"/stores/{store_id}/bulk-runs/{run_id}/reconciliation").json()
    assert reconciliation["agrees"] is True, reconciliation
    assert reconciliation["billed_pages"] == len(debits)
    # Every published page that carries no debit is accounted for: it is either in the confidence
    # sample or it is the evidence page, which the run settles without writing to. There is no
    # third kind, and an unexplained one would be a page pdpd published and did not charge for.
    assert reconciliation["unbilled_published_pages"] == reconciliation["sampled_pages"] + (
        1 if reconciliation["evidence_page_carried"] else 0
    ), "a published page was neither billed, sampled, nor the evidence page"
    with build_sessionmaker(engine)() as db:
        ledger_rows = db.scalar(
            select(func.count())
            .select_from(CreditLedgerEntry)
            .where(
                CreditLedgerEntry.bulk_run_id == uuid.UUID(run_id),
                CreditLedgerEntry.kind == "meter_debit",
            )
        )
    published_now = sum(1 for o in _outcomes(engine, run_id).values() if o.outcome == "published")
    assert reconciliation["published_pages"] == published_now
    assert ledger_rows == published_now - reconciliation["sampled_pages"] - (
        1 if reconciliation["evidence_page_carried"] else 0
    ), "exactly one credit event per successfully published page, sample and evidence excepted"
