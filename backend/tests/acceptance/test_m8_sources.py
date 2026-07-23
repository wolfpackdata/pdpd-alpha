"""THE M8 acceptance test — the milestone lens (spec 01 §16; issue #99).

Milestone 8 seen through one store standing up the external-source add-on end to end: subscribe the
add-on, bind a manufacturer source to a *group* of products, let the group grow, judge relevance at
scale without a model call per page, and bill without double-charging. The real app is driven over
HTTP against the **mock** Shopify adapter and the deterministic model **stub** — no egress, no live
key, no card. The milestone lens is *recurring detection work merchants keep paying for*, so every
rung is asserted on **database rows** (the links, the verdict cache, the review queue, the credit
ledger), never on a screen.

The rungs, in the order a merchant lives them:

1. The **add-on gates** the feature — a group rule is refused **through the API** until the store
   holds the add-on, and the placeholder price is never rendered as decided.
2. A **group rule** resolves membership from its predicate; the source **auto-inherits** to every
   matching product's PDP.
3. The **catalog grows** — a newly-added matching product auto-inherits the source on re-resolution.
4. The **relevance cascade**: an identifier match resolves with **zero** model calls; only the
   ambiguous middle reaches the stub; an **unchanged pair re-judges nothing**; an uncertain verdict
   **lands in the needs-review queue**, surfaced over the API and resolvable by a human.
5. **Billing:** a detection writes **no** meter debit; a publish from the group apply writes
   **exactly one**; never both on one page.

The HTTP-drivable surfaces are driven over HTTP; the relevance cascade and the evidence-gated group
apply (which have no standalone HTTP endpoint) are driven by their services in the same store, still
asserted on rows — the M7 file mixes the two the same way.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.db.models.bulk import APPROVED, BulkRun, SavedBulkAction
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.group_rules import RelevanceVerdict, SourceGroupRule
from pdpd.db.models.identity import Store, StoreConnection, User
from pdpd.db.models.money import METER_DEBIT, CreditLedgerEntry
from pdpd.db.models.sources import ExternalSource
from pdpd.db.models.versions import PdpVersion
from pdpd.db.models.watch import SourcePdpLink
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.seams.model_gateway import ModelResult
from pdpd.sources import group_apply, relevance
from pdpd.sources.binding import confirm_binding

pytestmark = pytest.mark.acceptance


class Storefront:
    """One pinned mock storefront every route (and this test's mutations) reads and writes."""

    def __init__(self) -> None:
        self.transport = MockShopifyTransport()

    def build(self, platform: str, *, budget=None):
        assert platform == "shopify"
        return MockShopifyAdapter(budget, transport=self.transport)

    def adapter(self) -> MockShopifyAdapter:
        return MockShopifyAdapter(transport=self.transport)


def _pin(monkeypatch, storefront: Storefront) -> None:
    # The group-rule resolve route builds the store's adapter; pin it to our one storefront so a
    # membership change we drive is the same catalog the route re-resolves against.
    monkeypatch.setattr("pdpd.app.routers.group_rules.build_adapter", storefront.build)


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
            "public_base_url": "https://fixture-parts.example.com",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 201, r.text
    return r.json()["store_id"]


def _source_payload(*, identifiers=None, text: str = "") -> dict:
    return {
        "identifiers": identifiers or {},
        "fields": {},
        "rows": [],
        "text": text,
        "warnings": [],
    }


def _make_source(db, store_id, user_id, payload: dict) -> ExternalSource:
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    row = ExternalSource(
        store_id=store_id,
        kind="spreadsheet",
        origin="manufacturer.csv",
        content_hash=hashlib.sha256(raw).hexdigest(),
        extractor="csv",
        status="ingested",
        payload=payload,
        attestation_version="placeholder-v0",
        attested_by=user_id,
    )
    db.add(row)
    db.flush()
    return row


def _seed_pdp(db, store_id, gid, *, url=None, live_body="") -> Pdp:
    pdp = Pdp(store_id=store_id, platform_product_id=gid, url=url)
    db.add(pdp)
    db.flush()
    db.add(
        PdpVersion(
            store_id=store_id,
            pdp_id=pdp.id,
            content_hash=content_hash({"description": live_body}),
            fields={"description": live_body},
            kind="baseline",
            provenance="pdpd_push",
        )
    )
    db.flush()
    return pdp


def _hdr(csrf: str) -> dict:
    return {"X-CSRF-Token": csrf}


def test_m8_sources_flow(wired_app, migrated_instance, monkeypatch):
    engine = migrated_instance.engine
    seams = migrated_instance.seams
    storefront = Storefront()
    _pin(monkeypatch, storefront)
    adapter = storefront.adapter()
    client = TestClient(wired_app)

    # The instance under test IS a fresh test instance (the spec 07 seam) — real data untouched.
    assert client.get("/health").json()["instance"]["is_production_default"] is False

    csrf = _signup(client, "m8-sources@app.example")
    store_id = _connect(client, csrf)
    sid = uuid.UUID(store_id)

    # Seed the Bosch group's PDPs and a manufacturer source (the ingest wizard has its own coverage;
    # here we need a connected store with a catalog to apply a rule across).
    bosch_gids = storefront.transport.resolve("brand", "Bosch")
    with build_sessionmaker(engine)() as db:
        user_id = db.scalar(select(User.id))
        for gid in bosch_gids:
            _seed_pdp(db, sid, gid)
        # Text sharing only the brand token with the products → the ambiguous middle at rung 4.
        source = _make_source(
            db, sid, user_id, _source_payload(text="Bosch supplier catalog reference document")
        )
        db.commit()
        source_id = str(source.id)

    # === RUNG 1: the add-on GATES the feature — refused through the API until held ==============
    refused = client.put(
        f"/stores/{store_id}/sources/{source_id}/group-rule",
        json={"predicate_kind": "brand", "predicate_value": "Bosch"},
        headers=_hdr(csrf),
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"]["error"] == "addon_not_subscribed"

    # The add-on view shows the placeholder price as data behind a flag — never decided (D-024).
    view = client.get(f"/stores/{store_id}/addons/external-sources").json()
    assert view["held"] is False
    assert view["price"]["is_placeholder"] is True

    # Subscribe (no card taken), and the same call now succeeds.
    sub = client.post(f"/stores/{store_id}/addons/external-sources/subscribe", headers=_hdr(csrf))
    assert sub.status_code == 200 and sub.json()["held"] is True
    with build_sessionmaker(engine)() as db:
        assert db.scalar(select(CreditLedgerEntry).where(CreditLedgerEntry.store_id == sid)) is None

    # === RUNG 2: the group rule resolves membership; the source auto-inherits ===================
    made = client.put(
        f"/stores/{store_id}/sources/{source_id}/group-rule",
        json={"predicate_kind": "brand", "predicate_value": "Bosch"},
        headers=_hdr(csrf),
    )
    assert made.status_code == 200, made.text
    rule_id = made.json()["id"]

    resolved = client.post(f"/stores/{store_id}/group-rules/{rule_id}/resolve", headers=_hdr(csrf))
    assert resolved.status_code == 200, resolved.text
    assert len(resolved.json()["member_pdp_ids"]) == len(bosch_gids)
    with build_sessionmaker(engine)() as db:
        links = db.scalars(
            select(SourcePdpLink).where(SourcePdpLink.source_id == uuid.UUID(source_id))
        ).all()
        assert len(links) == len(bosch_gids)  # every matching product's PDP auto-inherited

    # === RUNG 3: the catalog grows — a new matching product auto-inherits on re-resolution ======
    new_gid = "gid://shopify/Product/9100"
    storefront.transport.add_product(new_gid, vendor="Bosch", product_type="Brake Pads")
    with build_sessionmaker(engine)() as db:
        _seed_pdp(db, sid, new_gid)  # the catalog now indexes the new product
        db.commit()
    reresolved = client.post(
        f"/stores/{store_id}/group-rules/{rule_id}/resolve", headers=_hdr(csrf)
    )
    assert reresolved.status_code == 200
    member_pids = {
        e["platform_product_id"]
        for e in reresolved.json()["entries"]
        if e["outcome"] in ("linked", "already_linked")
    }
    assert new_gid in member_pids  # the product added AFTER the first resolution inherited
    with build_sessionmaker(engine)() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(SourcePdpLink)
                .where(SourcePdpLink.source_id == uuid.UUID(source_id))
            )
            == len(bosch_gids) + 1
        )

    # === RUNG 4: the relevance cascade — free heuristics, one call for the middle, cached ========
    member = adapter.read_product(bosch_gids[0])

    class _Spy:
        def __init__(self):
            self.calls = 0

        def complete(self, prompt, *, system=None):
            self.calls += 1
            return ModelResult(text="[stub digest]", input_tokens=1, output_tokens=1, model="spy")

    spy = _Spy()
    with build_sessionmaker(engine)() as db:
        user_id = db.scalar(select(User.id))
        member_pdp = db.scalar(
            select(Pdp).where(Pdp.store_id == sid, Pdp.platform_product_id == bosch_gids[0])
        )
        src = db.get(ExternalSource, uuid.UUID(source_id))

        # An identifier-matched source resolves at stage 0 — ZERO model calls.
        id_src = _make_source(
            db,
            sid,
            user_id,
            _source_payload(identifiers={"sku": member.identifiers.sku}),
        )
        id_verdict = relevance.judge_pair(
            db,
            store_id=sid,
            source_id=id_src.id,
            pdp_id=member_pdp.id,
            source_content_hash=id_src.content_hash,
            source_payload=id_src.payload,
            product=member,
            gateway=spy,
        )
        assert id_verdict.stage == 0 and id_verdict.outcome is relevance.Outcome.ACCEPT
        assert spy.calls == 0  # an identifier match never pays for the model

        # The original Bosch source shares only the brand token with the product → the ambiguous
        # middle → exactly one stub call → uncertain → the needs-review queue.
        amb_verdict = relevance.judge_pair(
            db,
            store_id=sid,
            source_id=src.id,
            pdp_id=member_pdp.id,
            source_content_hash=src.content_hash,
            source_payload=src.payload,
            product=member,
            gateway=spy,
        )
        db.commit()
        member_pdp_id = member_pdp.id
    assert amb_verdict.stage == 2 and amb_verdict.outcome is relevance.Outcome.UNCERTAIN
    assert spy.calls == 1  # only the ambiguous middle reached the stub

    # The unchanged pair re-judges nothing on a second pass (cache hit) — zero new calls.
    with build_sessionmaker(engine)() as db:
        src = db.get(ExternalSource, uuid.UUID(source_id))
        relevance.judge_pair(
            db,
            store_id=sid,
            source_id=src.id,
            pdp_id=member_pdp_id,
            source_content_hash=src.content_hash,
            source_payload=src.payload,
            product=member,
            gateway=spy,
        )
        db.commit()
        verdict_rows = db.scalar(
            select(func.count())
            .select_from(RelevanceVerdict)
            .where(RelevanceVerdict.store_id == sid)
        )
    assert spy.calls == 1  # STILL one — the cache hit, nothing re-judged
    assert verdict_rows == 2  # the identifier verdict + the ambiguous verdict, no duplicates

    # The uncertain verdict is in the needs-review queue, surfaced over the API and resolvable.
    reviews = client.get(f"/stores/{store_id}/relevance/reviews").json()
    assert reviews["open_count"] == 1
    review_id = reviews["reviews"][0]["id"]
    assert reviews["reviews"][0]["reason_code"] == relevance.REASON_MODEL_UNCERTAIN
    done = client.post(
        f"/stores/{store_id}/relevance/reviews/{review_id}/resolve",
        json={"resolution": "reject"},
        headers=_hdr(csrf),
    )
    assert done.status_code == 200 and done.json()["status"] == "resolved"
    assert client.get(f"/stores/{store_id}/relevance/reviews").json()["open_count"] == 0

    # === RUNG 5: billing — a detection wrote no debit; a group apply publish writes exactly one ==
    # No meter debit exists from any of the detection work above (membership + relevance).
    with build_sessionmaker(engine)() as db:
        assert _meter_debits(db, sid) == []

    _run_group_apply_billing(engine, seams, adapter, sid)


def _meter_debits(db, store_id):
    return list(
        db.scalars(
            select(CreditLedgerEntry).where(
                CreditLedgerEntry.store_id == store_id, CreditLedgerEntry.kind == METER_DEBIT
            )
        )
    )


def _run_group_apply_billing(engine, seams, adapter, sid) -> None:
    """The evidence-gated group apply publishes one relevant member → exactly one meter debit."""
    member_gid = "gid://shopify/Product/1001"  # odd → default template, publishes cleanly
    exemplar_gid = "gid://shopify/Product/1003"
    member_prod = adapter.read_product(member_gid)
    exemplar_prod = adapter.read_product(exemplar_gid)
    from pdpd.stores import publish as publish_service

    with build_sessionmaker(engine)() as db:
        user_id = db.scalar(select(User.id))
        db.get(Store, sid).tier = "tier_1"  # bulk is a paid capability
        db.add(
            StoreConnection(
                store_id=sid,
                scope="write",
                platform_identity_email=STORE_ACCOUNT_EMAIL,
                token_ref=f"store/{sid}/connection/write/token",
                granted_by=user_id,
                status="active",
            )
        )
        db.add(
            FieldMapping(store_id=sid, pdp_field="description", platform_address="descriptionHtml")
        )
        member = _seed_pdp(
            db,
            sid,
            member_gid,
            url=member_prod.identifiers.url,
            live_body=member_prod.description_html or "",
        )
        exemplar = _seed_pdp(
            db,
            sid,
            exemplar_gid,
            url=exemplar_prod.identifiers.url,
            live_body=exemplar_prod.description_html or "",
        )
        source = _make_source(
            db,
            sid,
            user_id,
            _source_payload(identifiers={"sku": member_prod.identifiers.sku}, text="spec"),
        )
        confirm_binding(
            db,
            store_id=sid,
            source_id=source.id,
            source_key="sku",
            pdp_field="description",
            user_id=user_id,
        )
        from pdpd.sources import group_rule as gr

        rule = gr.create_group_rule(
            db,
            store_id=sid,
            source_id=source.id,
            user_id=user_id,
            predicate_kind="identifier",
            predicate_value=member_prod.identifiers.sku,
        )
        db.commit()
        member_id, exemplar_id, rule_id, user = member.id, exemplar.id, rule.id, user_id

    # Publish the exemplar by hand (no bulk_run_id → NO ledger debit).
    with build_sessionmaker(engine)() as db:
        outcome = publish_service.publish_pdp(
            db,
            store_id=sid,
            pdp_id=exemplar_id,
            user_id=user,
            adapter=adapter,
            blobs=seams.blobs,
            gateway=seams.model,
            candidate_fields={"description": (exemplar_prod.description_html or "") + "<p>x</p>"},
        )
        assert outcome.committed, outcome.status
        ev_version, ev_hash = outcome.version.id, outcome.version.content_hash
        db.commit()
    with build_sessionmaker(engine)() as db:
        assert _meter_debits(db, sid) == []  # a hand publish bills no credit; the subscription pays

    # Build the evidence-approved run and apply the source across the group.
    with build_sessionmaker(engine)() as db:
        saved = SavedBulkAction(
            store_id=sid,
            created_by=user,
            status="run_snapshot",
            selection_rule_kind="catalog",
            selection_rule_params={},
            resolved_snapshot={"pdp_ids": [str(member_id)], "size": 1},
        )
        db.add(saved)
        db.flush()
        run = BulkRun(
            store_id=sid,
            saved_bulk_action_id=saved.id,
            state=APPROVED,
            selection_rule_kind="catalog",
            selection_rule_params={},
            approved_snapshot={
                "pdp_ids": [str(member_id), str(exemplar_id)],
                "size": 2,
                "resolved_at": dt.datetime.now(dt.UTC).isoformat(),
            },
            exemplar_version_id=ev_version,
            exemplar_pdp_id=exemplar_id,
            evidence_content_hash=ev_hash,
            approved_by=user,
            verified_at=dt.datetime.now(dt.UTC),
            created_by=user,
        )
        db.add(run)
        db.commit()
        run_id = run.id

    with build_sessionmaker(engine)() as db:
        rule = db.get(SourceGroupRule, rule_id)
        run = db.get(BulkRun, run_id)
        result = group_apply.apply_source_to_group(
            db,
            store_id=sid,
            rule=rule,
            run=run,
            adapter=adapter,
            blobs=seams.blobs,
            gateway=seams.model,
            user_id=user,
        )
        db.commit()
        published = result.published_version_ids

    assert len(published) == 1
    with build_sessionmaker(engine)() as db:
        debits = _meter_debits(db, sid)
        # EXACTLY ONE debit, for the one published page — a detection was never billed, and the
        # page is never billed twice (the uq index forbids a second debit for the same version).
        assert len(debits) == 1
        assert debits[0].version_id == published[0]
        assert debits[0].bulk_run_id == run_id and debits[0].entry_micros < 0
