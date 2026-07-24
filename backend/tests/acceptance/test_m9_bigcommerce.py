"""THE M9 acceptance test — the milestone lens (spec 04 §1/§3/§5; ADR 0001/0007/0008; issue #106).

Milestone 9 is the plugin claim made real: the **BigCommerce** adapter is the second platform
through the exact interface the Shopify adapter implements, and the whole of M1–M8's machinery
(connect → proof → edit → judge → publish → read-back → auto-revert → version → metering) runs
against it **unchanged**. This test drives the real app over HTTP against the **mock BigCommerce**
adapter and the deterministic model-gateway **stub** — no network egress anywhere — and asserts on
**database rows**, the milestone lens the issue names: append-only versions, exactly one credit
event per published page, and store tenancy.

The rungs, in the order a merchant meets them:

1. Connect a BigCommerce store → the connection proof degrades to the **units** rung — BigCommerce's
   honestly-thinner reporting (spec 04 §3), the platform-2 half of the F2 ladder.
2. The **F2 ladder** is driven into all three states (revenue → units → catalog signal) and each
   asserted — on the declared ``capabilities()``, never the platform name.
3. The core loop **publishes** a mapped-field change to the mock BigCommerce storefront: the §5
   write-back sequence (pre-read → conflict → judge → field-scoped write → **read-back** → version)
   commits an append-only ``published`` version closing its predecessor, in the store's own tenancy.
4. The §5 **read-back + auto-revert** holds on the new adapter: a platform that mangles the write is
   caught and rolled back, and **nothing commits** — for the description **and** (rung 4b) for
   BigCommerce's other native writes (``meta_description`` / ``search_keywords``), each restored to
   its pre-read original so the live store never diverges from pdpd's record.
5. **Billing:** a hand publish records a usage event but **no** credit debit (the subscription
   pays); a bulk publish writes **exactly one** ``meter_debit`` for the one published page.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from conftest import set_store_tier
from pdpd.adapters.bigcommerce import MockBigCommerceAdapter, MockBigCommerceTransport
from pdpd.adapters.bigcommerce.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.bulk import APPROVED, BulkRun, SavedBulkAction
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.identity import Store, User
from pdpd.db.models.money import METER_DEBIT, CreditLedgerEntry
from pdpd.db.models.usage import UsageEvent
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.seams.model_gateway import StubModelGateway
from pdpd.stores import publish as publish_service
from pdpd.stores.proof import ProofKind, connection_proof
from pdpd.stores.publish import PublishIntent

pytestmark = pytest.mark.acceptance

# BigCommerce fixture products on the DEFAULT template (odd ids carry "product.html"; even carry the
# custom layout). The paid path needs a page pdpd can write through cleanly.
PAID_ID = "1001"
SEO_TAGS_ID = "1003"
BULK_ID = "1005"
MANGLE_ID = "1007"
EXEMPLAR_ID = "1009"


class CountingGateway:
    """The deterministic stub, wrapped so the run can count real model calls."""

    def __init__(self) -> None:
        self._inner = StubModelGateway()
        self.calls = 0

    def complete(self, prompt: str, *, system: str | None = None):
        self.calls += 1
        return self._inner.complete(prompt, system=system)


class Storefront:
    """One pinned mock BigCommerce storefront every route reads and writes, swappable mid-run."""

    def __init__(self) -> None:
        self.transport = MockBigCommerceTransport()

    def build(self, platform: str, *, budget=None):
        assert platform == "bigcommerce"
        return MockBigCommerceAdapter(budget, transport=self.transport)

    def adapter(self) -> MockBigCommerceAdapter:
        return MockBigCommerceAdapter(transport=self.transport)

    def set_mangling(self) -> None:
        self.transport = MockBigCommerceTransport(mangle=True)


def _pin(monkeypatch, storefront: Storefront) -> None:
    for module in ("publish", "free_publish"):
        monkeypatch.setattr(f"pdpd.app.routers.{module}.build_adapter", storefront.build)


def _signup(client: TestClient, email: str) -> str:
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return r.json()["csrf_token"]


def _connect(client: TestClient, csrf: str) -> dict:
    r = client.post(
        "/connect/read",
        json={
            "platform": "bigcommerce",
            "consenting_email": STORE_ACCOUNT_EMAIL,
            "granted_scopes": ["store_v2_products_read_only"],
            "shop_domain": "store-fixture01.mybigcommerce.com",
            "public_base_url": "https://shop.aicoaching.wolfpackfixture.example",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _seed_pdp(engine, store_id, storefront: Storefront, pid: str, candidate: str) -> str:
    """Seed one PDP whose baseline **is** the live description, plus the merchant's WIP option."""
    product = storefront.adapter().read_product(pid)
    live = product.description_html or ""
    sid = uuid.UUID(store_id)
    with build_sessionmaker(engine)() as db:
        user_id = db.scalar(select(User.id))
        pdp = Pdp(store_id=sid, platform_product_id=pid, url=product.identifiers.url)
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
        db.add(
            WipState(
                store_id=sid,
                pdp_id=pdp.id,
                user_id=user_id,
                current_fields={"description": candidate},
                undo_stack=[],
            )
        )
        db.commit()
        return str(pdp.id)


def _map_description(engine, store_id: str) -> None:
    # BigCommerce's native description address is literally ``description`` (spec 04 §3) — the same
    # publish pipeline that maps Shopify's ``descriptionHtml`` writes it, unchanged.
    _map_field(engine, store_id, "description", "description")


def _map_field(engine, store_id: str, pdp_field: str, platform_address: str) -> None:
    with build_sessionmaker(engine)() as db:
        db.add(
            FieldMapping(
                store_id=uuid.UUID(store_id),
                pdp_field=pdp_field,
                platform_address=platform_address,
            )
        )
        db.commit()


def _seed_pdp_multi(engine, store_id, storefront: Storefront, pid: str, fields: dict) -> str:
    """Seed one PDP whose baseline is the live description, plus a multi-field WIP option.

    Unlike :func:`_seed_pdp` (description-only), the WIP carries several mapped fields at once, so a
    publish writes more than the description — the setup the §5 auto-revert must roll back in full.
    """
    product = storefront.adapter().read_product(pid)
    live = product.description_html or ""
    sid = uuid.UUID(store_id)
    with build_sessionmaker(engine)() as db:
        user_id = db.scalar(select(User.id))
        pdp = Pdp(store_id=sid, platform_product_id=pid, url=product.identifiers.url)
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
        db.add(
            WipState(
                store_id=sid,
                pdp_id=pdp.id,
                user_id=user_id,
                current_fields=dict(fields),
                undo_stack=[],
            )
        )
        db.commit()
        return str(pdp.id)


def _clean_rewrite(pid: str, storefront: Storefront) -> str:
    live = storefront.adapter().read_product(pid).description_html or ""
    return live.replace("fits a wide range of vehicles", "fits a genuinely wide range of vehicles")


def _versions(engine, pdp_id: str) -> list[PdpVersion]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(PdpVersion)
                .where(PdpVersion.pdp_id == uuid.UUID(pdp_id))
                .order_by(PdpVersion.live_from.asc())
            )
        )


def _meter_debits(engine, sid) -> list[CreditLedgerEntry]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(CreditLedgerEntry).where(
                    CreditLedgerEntry.store_id == sid, CreditLedgerEntry.kind == METER_DEBIT
                )
            )
        )


def test_m9_bigcommerce_acceptance_flow(wired_app, migrated_instance, monkeypatch):
    engine = migrated_instance.engine
    storefront = Storefront()
    _pin(monkeypatch, storefront)
    gateway = CountingGateway()
    wired_app.state.seams = replace(migrated_instance.seams, model=gateway)
    client = TestClient(wired_app)

    # --- the instance under test IS a fresh test instance (spec 07 seam) -----------------------
    health = client.get("/health").json()
    assert health["instance"]["is_production_default"] is False
    assert health["database"]["connected"] is True

    csrf = _signup(client, "m9-bigcommerce@app.example")

    # === RUNG 1: connect a BigCommerce store — the proof degrades to the units rung =============
    connected = _connect(client, csrf)
    store_id = connected["store_id"]
    sid = uuid.UUID(store_id)
    proof = connected["proof"]
    assert proof["available"] is True
    assert proof["kind"] == "units_best_seller"  # BigCommerce's honest thinner default (spec 04 §3)
    assert proof["product_title"] and proof["units"] is not None
    assert proof["revenue"] is None  # revenue isn't declared by default — never fabricated

    # Store tenancy: the store is a real tenant on this platform, born on free.
    with build_sessionmaker(engine)() as db:
        store = db.get(Store, sid)
        assert store.platform == "bigcommerce"
        assert store.tier == "free"

    # === RUNG 2: the F2 ladder driven into all three states, asserted on capabilities ==========
    ladder = {
        connection_proof(
            MockBigCommerceAdapter(transport=MockBigCommerceTransport(report_kpis=frozenset()))
        ).kind: "catalog",
        connection_proof(
            MockBigCommerceAdapter(transport=MockBigCommerceTransport())
        ).kind: "units",
        connection_proof(
            MockBigCommerceAdapter(
                transport=MockBigCommerceTransport(
                    report_kpis=frozenset({"revenue", "units"}), supports_proof_query=True
                )
            )
        ).kind: "revenue",
    }
    assert ladder == {
        ProofKind.CATALOG_SIGNAL: "catalog",
        ProofKind.UNITS_BEST_SELLER: "units",
        ProofKind.REVENUE_BEST_SELLER: "revenue",
    }

    # === RUNG 3: the core loop publishes a mapped-field change through the §5 sequence ==========
    set_store_tier(engine, store_id, "tier_3")  # publishing to the live store is a paid capability
    _map_description(engine, store_id)
    paid_pdp = _seed_pdp(engine, store_id, storefront, PAID_ID, _clean_rewrite(PAID_ID, storefront))

    pre = client.get(f"/stores/{store_id}/publish/preflight").json()
    assert pre["can_publish"] is True and pre["write_consent_granted"] is False

    # The write authorization (D-013): BigCommerce's write scope is ``store_v2_products`` — never a
    # theme scope, on any platform (hard constraint 3). The same consent seam, a different scope.
    blocked = client.post(
        f"/stores/{store_id}/publish/pdps/{paid_pdp}", headers={"X-CSRF-Token": csrf}
    )
    assert blocked.status_code == 402
    granted = client.post(
        f"/stores/{store_id}/publish/consent",
        json={"consenting_email": STORE_ACCOUNT_EMAIL, "granted_scopes": ["store_v2_products"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert granted.status_code == 201, granted.text
    assert granted.json()["scope"] == "write"

    published = client.post(
        f"/stores/{store_id}/publish/pdps/{paid_pdp}", headers={"X-CSRF-Token": csrf}
    )
    assert published.status_code == 200, published.text
    body = published.json()
    assert body["status"] == "published" and body["judge_outcome"] == "pass"
    assert body["snapshot_ref"] is not None  # the pre-read whole-page snapshot was filed

    # Append-only versions, predecessor closed, in the store's own tenancy.
    versions = _versions(engine, paid_pdp)
    assert [v.kind for v in versions] == ["baseline", "published"]
    live_version = versions[-1]
    assert live_version.provenance == "pdpd_push"
    assert live_version.live_until is None
    assert versions[0].live_until is not None
    assert all(v.store_id == sid for v in versions)  # store tenancy: no cross-store version

    # The write actually landed on the mock storefront (the read-back was real).
    assert "genuinely wide range" in (
        storefront.adapter().read_product(PAID_ID).description_html or ""
    )

    # Billing: a hand publish records exactly one usage event and NO credit debit (spec 03 §5).
    with build_sessionmaker(engine)() as db:
        usage = db.scalars(
            select(UsageEvent).where(UsageEvent.store_id == sid, UsageEvent.kind == "publish")
        ).all()
        assert len(usage) == 1
    assert _meter_debits(engine, sid) == []  # the subscription pays for hand publishing

    # === RUNG 4: the §5 read-back + auto-revert holds on the new adapter ========================
    mangle_candidate = (
        "<p>Intro sentence that stays intact.</p>"
        "<ul><li>DISTINCTIVE-BC-TAIL-MARKER preserved in the rewrite</li></ul>"
    )
    mangle_pdp = _seed_pdp(engine, store_id, storefront, MANGLE_ID, mangle_candidate)
    mangle_live_before = storefront.adapter().read_product(MANGLE_ID).description_html or ""
    storefront.set_mangling()  # the platform silently alters what pdpd wrote

    reverted = client.post(
        f"/stores/{store_id}/publish/pdps/{mangle_pdp}", headers={"X-CSRF-Token": csrf}
    )
    assert reverted.status_code == 409, reverted.text
    rb = reverted.json()
    assert rb["status"] == "auto_reverted" and rb["reverted"] is True
    assert [v.kind for v in _versions(engine, mangle_pdp)] == ["baseline"]  # nothing committed
    assert (
        storefront.adapter().read_product(MANGLE_ID).description_html or ""
    ) == mangle_live_before  # restored to the pre-read original
    storefront.transport = MockBigCommerceTransport()  # back to an honest platform

    # === RUNG 4b: auto-revert restores EVERY native field pdpd wrote, not just the description ====
    # D-025 pin for the M9 fix (issue #106): BigCommerce's non-description native writes
    # (``seo_description`` → ``meta_description``, ``tags`` → ``search_keywords``) must be captured
    # and rolled back on a read-back failure, exactly as the description is. The rollback capture is
    # driven off the adapter's *declared* native addresses, so a BigCommerce SEO/tags write is
    # restored the same way Shopify's is and the live store never diverges from pdpd's record
    # (spec 04 §5). Regression this pins: capture keyed off hardcoded Shopify address strings left
    # ``meta_description`` / ``search_keywords`` written on the live store while committing nothing.
    _map_field(engine, store_id, "seo_description", "meta_description")
    _map_field(engine, store_id, "tags", "search_keywords")
    storefront.set_mangling()  # the platform silently alters what pdpd wrote → read-back fails
    seo_before = storefront.adapter().read_product(SEO_TAGS_ID).seo_description
    tags_before = storefront.adapter().read_product(SEO_TAGS_ID).tags
    seo_written = "PDPD-WROTE-THIS-META-DESCRIPTION-that-auto-revert-must-undo"
    tags_written = "pdpd-should-roll-this-back,never-persist-this"
    assert seo_before != seo_written and ", ".join(tags_before) != tags_written  # observable delta
    multi_pdp = _seed_pdp_multi(
        engine,
        store_id,
        storefront,
        SEO_TAGS_ID,
        {
            "description": mangle_candidate,
            "seo_description": seo_written,
            "tags": tags_written,
        },
    )
    reverted_multi = client.post(
        f"/stores/{store_id}/publish/pdps/{multi_pdp}", headers={"X-CSRF-Token": csrf}
    )
    assert reverted_multi.status_code == 409, reverted_multi.text
    assert reverted_multi.json()["status"] == "auto_reverted"
    assert [v.kind for v in _versions(engine, multi_pdp)] == ["baseline"]  # nothing committed
    after = storefront.adapter().read_product(SEO_TAGS_ID)
    # The SEO description AND tags were restored to their pre-read originals — not left at the
    # pdpd-written value. (Description is restored too; the point of this rung is the OTHER fields.)
    assert after.seo_description == seo_before
    assert after.tags == tags_before
    storefront.transport = MockBigCommerceTransport()  # back to an honest platform

    # === RUNG 5: a bulk publish writes EXACTLY ONE credit event for the one published page =======
    _run_bulk_billing(engine, migrated_instance.seams, storefront, store_id)


def _run_bulk_billing(engine, seams, storefront: Storefront, store_id: str) -> None:
    """One bulk-metered publish → exactly one meter debit, for the one published page (spec 03).

    The M6 evidence gate the bulk pipeline enforces requires a hand-verified exemplar behind an
    approved run (the human sign-off). This reuses that machinery unchanged: publish an exemplar by
    hand (which writes a usage event but **no** credit debit — the subscription pays), then approve
    a run over it and publish the one member with the run's ``bulk_run_id`` set — the single path
    that appends a ``meter_debit`` (ADR 0002 / spec 03 §5).
    """
    sid = uuid.UUID(store_id)
    adapter = storefront.adapter()
    product = adapter.read_product(BULK_ID)
    candidate = (product.description_html or "") + "<p>Bulk-published addendum.</p>"
    bulk_pdp = _seed_pdp(engine, store_id, storefront, BULK_ID, candidate)

    exemplar_prod = adapter.read_product(EXEMPLAR_ID)
    exemplar_candidate = (exemplar_prod.description_html or "") + "<p>Exemplar addendum.</p>"
    exemplar_pdp = _seed_pdp(engine, store_id, storefront, EXEMPLAR_ID, exemplar_candidate)

    with build_sessionmaker(engine)() as db:
        uid = db.scalar(select(User.id))
        # The exemplar is published BY HAND (no bulk_run_id) — the human sign-off, and NO debit.
        exemplar_outcome = publish_service.publish_pdp(
            db,
            store_id=sid,
            pdp_id=uuid.UUID(exemplar_pdp),
            user_id=uid,
            adapter=adapter,
            blobs=seams.blobs,
            gateway=seams.model,
            candidate_fields={"description": exemplar_candidate},
        )
        assert exemplar_outcome.committed, exemplar_outcome.status
        ev_version_id = exemplar_outcome.version.id
        ev_hash = exemplar_outcome.version.content_hash
        db.commit()
    assert _meter_debits(engine, sid) == []  # the hand-verified exemplar bills nothing

    with build_sessionmaker(engine)() as db:
        uid = db.scalar(select(User.id))
        # A minimal approved bulk run carrying the evidence triple (the M6 evidence gate) — the FK a
        # metered publish's debit hangs off (ADR 0002).
        saved = SavedBulkAction(
            store_id=sid,
            created_by=uid,
            status="run_snapshot",
            selection_rule_kind="catalog",
        )
        db.add(saved)
        db.flush()
        run = BulkRun(
            store_id=sid,
            saved_bulk_action_id=saved.id,
            state=APPROVED,
            selection_rule_kind="catalog",
            approved_snapshot={"pdp_ids": [bulk_pdp, exemplar_pdp], "size": 2},
            exemplar_version_id=ev_version_id,
            exemplar_pdp_id=uuid.UUID(exemplar_pdp),
            evidence_content_hash=ev_hash,
            approved_by=uid,
            verified_at=dt.datetime.now(dt.UTC),
            created_by=uid,
        )
        db.add(run)
        db.commit()
        run_id = run.id

    with build_sessionmaker(engine)() as db:
        uid = db.scalar(select(User.id))
        outcome = publish_service.publish_pdp(
            db,
            store_id=sid,
            pdp_id=uuid.UUID(bulk_pdp),
            user_id=uid,
            adapter=adapter,
            blobs=seams.blobs,
            gateway=seams.model,
            candidate_fields={"description": candidate},
            intent=PublishIntent(bulk_run_id=run_id),
        )
        assert outcome.committed, outcome.status
        published_version_id = outcome.version.id
        db.commit()

    with build_sessionmaker(engine)() as db:
        debits = _meter_debits_db(db, sid)
        # EXACTLY ONE debit, for the one published page — the money invariant (spec 03, ADR 0002).
        assert len(debits) == 1
        assert debits[0].version_id == published_version_id
        assert debits[0].bulk_run_id == run_id and debits[0].entry_micros < 0
        # The version and its debit are in the same store's tenancy, and the version is append-only.
        assert debits[0].store_id == sid
        assert (
            db.scalar(
                select(func.count())
                .select_from(PdpVersion)
                .where(PdpVersion.pdp_id == uuid.UUID(bulk_pdp), PdpVersion.kind == "published")
            )
            == 1
        )


def _meter_debits_db(db, sid) -> list[CreditLedgerEntry]:
    return list(
        db.scalars(
            select(CreditLedgerEntry).where(
                CreditLedgerEntry.store_id == sid, CreditLedgerEntry.kind == METER_DEBIT
            )
        )
    )
