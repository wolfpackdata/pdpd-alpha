"""Component: group rules, relevance cache, needs-review queue, the add-on, and billing (#99).

Over a real Postgres cluster and the **mock** Shopify adapter (no egress, no live key), the M8
unit-4 acceptance asserted on **database rows**:

* a group rule resolves membership from its predicate and a **newly-added matching product
  auto-inherits** the source — the mock's catalog is grown, and the new PDP is linked;
* the relevance cascade **caches its verdict** — an unchanged pair re-judges nothing on the second
  pass (zero new model calls, no second verdict row);
* an **uncertain** verdict lands in the **needs-review queue**, never silently dropped;
* the **add-on gates** the feature — a store without it is refused; bundling tiers hold it for free;
* **billing:** a detection writes **no** meter debit; a publish from the group apply writes
  **exactly one**; a single page is never billed twice.

Every assertion is measured from rows, and the counterfactuals are recorded in the build report.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json

import pytest
from seed import seed_connected_store
from sqlalchemy import func, select

from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.db.models.bulk import APPROVED, BulkRun, SavedBulkAction
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.group_rules import (
    RelevanceReview,
    RelevanceVerdict,
    SourceGroupRule,
    StoreAddonSubscription,
)
from pdpd.db.models.identity import Store, StoreConnection
from pdpd.db.models.money import METER_DEBIT, CreditLedgerEntry
from pdpd.db.models.sources import ExternalSource
from pdpd.db.models.versions import PdpVersion
from pdpd.db.models.watch import SourcePdpLink
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.entitlements import addons as addon_entitlements
from pdpd.seams.model_gateway import ModelResult
from pdpd.sources import group_apply, group_rule, relevance
from pdpd.stores import addon as addon_service
from pdpd.stores import publish as publish_service

pytestmark = pytest.mark.component


class _SpyGateway:
    """A deterministic non-JSON reply that counts calls (uncertain in the ambiguous middle)."""

    def __init__(self, reply: str = "[spy digest]") -> None:
        self.calls = 0
        self._reply = reply

    def complete(self, prompt: str, *, system: str | None = None) -> ModelResult:
        self.calls += 1
        return ModelResult(text=self._reply, input_tokens=1, output_tokens=1, model="spy")


def _source_payload(*, identifiers=None, text: str = "", fields=None) -> dict:
    return {
        "identifiers": identifiers or {},
        "fields": fields or {},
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


def _seed_pdp(db, store_id, gid: str, *, url: str | None = None, live_body: str = "") -> Pdp:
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


# ============================================================================================
# 1. Group membership auto-inherits, and a newly-added matching product inherits too.
# ============================================================================================
def test_group_membership_auto_inherits_and_a_new_product_inherits_too(migrated_instance):
    engine = migrated_instance.engine
    transport = MockShopifyTransport()
    adapter = MockShopifyAdapter(transport=transport)
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)

    # The four Bosch products in the fixture — the group the rule will resolve.
    bosch_gids = transport.resolve("brand", "Bosch")
    assert len(bosch_gids) >= 2

    with build_sessionmaker(engine)() as db:
        for gid in bosch_gids:
            _seed_pdp(db, seeded.store_id, gid)
        source = _make_source(
            db, seeded.store_id, seeded.user_id, _source_payload(text="Bosch brake pads")
        )
        rule = group_rule.create_group_rule(
            db,
            store_id=seeded.store_id,
            source_id=source.id,
            user_id=seeded.user_id,
            predicate_kind="brand",
            predicate_value="Bosch",
        )
        result = group_rule.resolve_group_membership(
            db, store_id=seeded.store_id, rule=rule, adapter=adapter
        )
        db.commit()
        source_id = source.id
        rule_id = rule.id

    # Every fixture Bosch product's PDP is now linked to the source (auto-inherit).
    with build_sessionmaker(engine)() as db:
        links = db.scalars(
            select(SourcePdpLink).where(
                SourcePdpLink.store_id == seeded.store_id, SourcePdpLink.source_id == source_id
            )
        ).all()
        assert len(links) == len(bosch_gids)
    assert len(result.linked_pdp_ids) == len(bosch_gids)

    # --- drive a membership change: the catalog GROWS with a new Bosch product ---------------
    new_gid = "gid://shopify/Product/9001"
    transport.add_product(new_gid, vendor="Bosch", product_type="Brake Pads", title="Bosch New Pad")
    with build_sessionmaker(engine)() as db:
        _seed_pdp(db, seeded.store_id, new_gid)  # the catalog now indexes the new product
        db.commit()

    # The webhook-kept-fresh seam re-resolves every rule; the new product auto-inherits.
    with build_sessionmaker(engine)() as db:
        rule = db.get(SourceGroupRule, rule_id)
        results = group_rule.refresh_store_rules(db, store_id=seeded.store_id, adapter=adapter)
        db.commit()

    with build_sessionmaker(engine)() as db:
        linked_pids = {
            db.get(Pdp, link.pdp_id).platform_product_id
            for link in db.scalars(
                select(SourcePdpLink).where(SourcePdpLink.source_id == source_id)
            )
        }
    # Non-vacuous: the new product was added to the platform's filter results AFTER the first
    # resolution, so a static membership snapshot would never include it. Re-resolution does.
    assert new_gid in linked_pids
    assert len(linked_pids) == len(bosch_gids) + 1
    assert any(new_gid in [e.platform_product_id for e in r.entries] for r in results)


# ============================================================================================
# 2. The relevance verdict is cached — an unchanged pair re-judges nothing.
# ============================================================================================
def test_relevance_verdict_is_cached_and_an_unchanged_pair_rejudges_nothing(migrated_instance):
    engine = migrated_instance.engine
    transport = MockShopifyTransport()
    adapter = MockShopifyAdapter(transport=transport)
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)

    gid = transport.resolve("brand", "Bosch")[0]
    product = adapter.read_product(gid)
    spy = _SpyGateway()  # a digest → uncertain in the ambiguous middle

    # A source whose tokens partly overlap the product → the ambiguous middle → one model call.
    # Share exactly one of the product's three specificity tokens (the brand) → coverage 0.33,
    # squarely in the ambiguous middle band (0.2, 0.6) that reaches the model tier.
    ambiguous_text = f"{product.vendor} generic spec sheet document"

    with build_sessionmaker(engine)() as db:
        pdp = _seed_pdp(db, seeded.store_id, gid)
        source = _make_source(
            db, seeded.store_id, seeded.user_id, _source_payload(text=ambiguous_text)
        )
        first = relevance.judge_pair(
            db,
            store_id=seeded.store_id,
            source_id=source.id,
            pdp_id=pdp.id,
            source_content_hash=source.content_hash,
            source_payload=source.payload,
            product=product,
            gateway=spy,
        )
        db.commit()
        source_hash = source.content_hash
        source_id, pdp_id = source.id, pdp.id

    assert first.stage == 2  # the ambiguous middle reached the model
    assert spy.calls == 1  # exactly one call on the first pass

    with build_sessionmaker(engine)() as db:
        verdicts = db.scalar(
            select(func.count())
            .select_from(RelevanceVerdict)
            .where(RelevanceVerdict.store_id == seeded.store_id)
        )
        assert verdicts == 1  # one cached verdict row

        # Second pass over the UNCHANGED pair — the cache hits, the gateway is never touched again.
        reloaded = db.get(ExternalSource, source_id)
        second = relevance.judge_pair(
            db,
            store_id=seeded.store_id,
            source_id=source_id,
            pdp_id=pdp_id,
            source_content_hash=source_hash,
            source_payload=reloaded.payload,
            product=product,
            gateway=spy,
        )
        db.commit()

    # Non-vacuous: the cache is the whole "a growing catalog never re-judges an unchanged pair"
    # guarantee. Without the cache lookup, the second pass would make a second model call and write
    # a second verdict row — the uq index would even raise. It hits instead.
    assert second.outcome is first.outcome
    assert spy.calls == 1  # STILL one — zero new judge calls on the second pass
    with build_sessionmaker(engine)() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(RelevanceVerdict)
                .where(RelevanceVerdict.store_id == seeded.store_id)
            )
            == 1
        )  # still one row — nothing re-judged


# ============================================================================================
# 3. An uncertain verdict lands in the needs-review queue, never silently dropped.
# ============================================================================================
def test_an_uncertain_verdict_lands_in_the_needs_review_queue(migrated_instance):
    engine = migrated_instance.engine
    transport = MockShopifyTransport()
    adapter = MockShopifyAdapter(transport=transport)
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)

    gid = transport.resolve("brand", "Bosch")[0]
    product = adapter.read_product(gid)
    spy = _SpyGateway()  # non-JSON → uncertain
    # Share exactly one of the product's three specificity tokens (the brand) → coverage 0.33,
    # squarely in the ambiguous middle band (0.2, 0.6) that reaches the model tier.
    ambiguous_text = f"{product.vendor} generic spec sheet document"

    with build_sessionmaker(engine)() as db:
        pdp = _seed_pdp(db, seeded.store_id, gid)
        source = _make_source(
            db, seeded.store_id, seeded.user_id, _source_payload(text=ambiguous_text)
        )
        assessment = relevance.judge_pair(
            db,
            store_id=seeded.store_id,
            source_id=source.id,
            pdp_id=pdp.id,
            source_content_hash=source.content_hash,
            source_payload=source.payload,
            product=product,
            gateway=spy,
        )
        db.commit()
        pdp_id, source_id = pdp.id, source.id

    assert assessment.outcome is relevance.Outcome.UNCERTAIN
    with build_sessionmaker(engine)() as db:
        reviews = db.scalars(
            select(RelevanceReview).where(RelevanceReview.store_id == seeded.store_id)
        ).all()
        # Non-vacuous: an uncertain verdict must not be a silent skip. Exactly one open review item
        # names this pair, with the machine reason code.
        assert len(reviews) == 1
        review = reviews[0]
        assert review.status == "open"
        assert review.reason_code == relevance.REASON_MODEL_UNCERTAIN
        assert review.pdp_id == pdp_id and review.source_id == source_id

        # A human resolves it — accept/reject, recorded (who, when). The pile becomes a decision.
        relevance.resolve_review(
            db,
            store_id=seeded.store_id,
            review_id=review.id,
            resolution=relevance.Outcome.ACCEPT,
            user_id=seeded.user_id,
        )
        db.commit()
    with build_sessionmaker(engine)() as db:
        row = db.scalar(select(RelevanceReview).where(RelevanceReview.store_id == seeded.store_id))
        assert row.status == "resolved" and row.resolution == "accept"
        assert row.resolved_by == seeded.user_id and row.resolved_at is not None


# ============================================================================================
# 4. The add-on gates the feature.
# ============================================================================================
def test_addon_gates_the_feature_and_bundling_tiers_hold_it_free(migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)

    # A born-free store holds neither the bundling tier nor a subscription → refused.
    with build_sessionmaker(engine)() as db:
        assert addon_entitlements.has_addon(db, store_id=seeded.store_id) is False
        with pytest.raises(addon_entitlements.AddonRequired) as exc:
            addon_entitlements.assert_addon(db, store_id=seeded.store_id)
        assert exc.value.code == addon_entitlements.ADDON_NOT_SUBSCRIBED

    # Subscribing grants it.
    with build_sessionmaker(engine)() as db:
        addon_service.subscribe_addon(db, store_id=seeded.store_id, user_id=seeded.user_id)
        db.commit()
    with build_sessionmaker(engine)() as db:
        assert addon_entitlements.has_addon(db, store_id=seeded.store_id) is True
        addon_entitlements.assert_addon(db, store_id=seeded.store_id)  # no raise
        # Cancel → refused again (the row is kept, flagged cancelled — history not erased).
        addon_service.cancel_addon(db, store_id=seeded.store_id)
        db.commit()
    with build_sessionmaker(engine)() as db:
        assert addon_entitlements.has_addon(db, store_id=seeded.store_id) is False
        sub = db.scalar(
            select(StoreAddonSubscription).where(StoreAddonSubscription.store_id == seeded.store_id)
        )
        assert sub is not None and sub.status == "cancelled"  # kept, not deleted

    # A tier-3 store holds the add-on with NO subscription row — bundled (planning 05).
    with build_sessionmaker(engine)() as db:
        db.get(Store, seeded.store_id).tier = "tier_3"
        db.commit()
    with build_sessionmaker(engine)() as db:
        view = addon_entitlements.addon_view(db, store_id=seeded.store_id)
        assert view["held"] is True and view["included_in_tier"] is True
        # And the price rides behind the placeholder flag — never rendered as decided (D-024).
        assert view["price"]["is_placeholder"] is True


# ============================================================================================
# 5. Billing: a detection writes no debit; a group apply publish writes exactly one; never both.
# ============================================================================================
def _seed_write_connection(db, store_id, user_id) -> None:
    db.add(
        StoreConnection(
            store_id=store_id,
            scope="write",
            platform_identity_email=STORE_ACCOUNT_EMAIL,
            token_ref=f"store/{store_id}/connection/write/token",
            granted_by=user_id,
            status="active",
        )
    )


def _meter_debits(db, store_id) -> list[CreditLedgerEntry]:
    return list(
        db.scalars(
            select(CreditLedgerEntry).where(
                CreditLedgerEntry.store_id == store_id, CreditLedgerEntry.kind == METER_DEBIT
            )
        )
    )


def test_detection_writes_no_debit_and_group_apply_publish_writes_exactly_one(migrated_instance):
    engine = migrated_instance.engine
    seams = migrated_instance.seams
    transport = MockShopifyTransport()
    adapter = MockShopifyAdapter(transport=transport)
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)

    # Two odd (default-template) fixture products: the group member, and the evidence exemplar.
    member_gid = "gid://shopify/Product/1001"
    exemplar_gid = "gid://shopify/Product/1003"
    member_prod = adapter.read_product(member_gid)
    exemplar_prod = adapter.read_product(exemplar_gid)
    member_sku = member_prod.identifiers.sku
    assert member_sku  # the identifier the group rule and the relevance stage-0 both key on

    with build_sessionmaker(engine)() as db:
        db.get(Store, seeded.store_id).tier = "tier_1"  # a paid store (bulk is a paid capability)
        _seed_write_connection(db, seeded.store_id, seeded.user_id)
        db.add(
            FieldMapping(
                store_id=seeded.store_id,
                pdp_field="description",
                platform_address="descriptionHtml",
                mapped_by=seeded.user_id,
            )
        )
        # The add-on the group apply requires.
        addon_service.subscribe_addon(db, store_id=seeded.store_id, user_id=seeded.user_id)

        member = _seed_pdp(
            db,
            seeded.store_id,
            member_gid,
            url=member_prod.identifiers.url,
            live_body=member_prod.description_html or "",
        )
        exemplar = _seed_pdp(
            db,
            seeded.store_id,
            exemplar_gid,
            url=exemplar_prod.identifiers.url,
            live_body=exemplar_prod.description_html or "",
        )

        # A source with the member's identifier (stage-0 accept) and a bound description fact.
        source = _make_source(
            db,
            seeded.store_id,
            seeded.user_id,
            _source_payload(identifiers={"sku": member_sku}, text="manufacturer spec"),
        )
        from pdpd.sources.binding import confirm_binding

        confirm_binding(
            db,
            store_id=seeded.store_id,
            source_id=source.id,
            source_key="sku",
            pdp_field="description",
            user_id=seeded.user_id,
        )
        rule = group_rule.create_group_rule(
            db,
            store_id=seeded.store_id,
            source_id=source.id,
            user_id=seeded.user_id,
            predicate_kind="identifier",
            predicate_value=member_sku,
        )
        db.commit()
        member_id, exemplar_id, rule_id = member.id, exemplar.id, rule.id

    # --- publish the exemplar by hand (no bulk_run_id → NO ledger debit), then approve a run ---
    with build_sessionmaker(engine)() as db:
        outcome = publish_service.publish_pdp(
            db,
            store_id=seeded.store_id,
            pdp_id=exemplar_id,
            user_id=seeded.user_id,
            adapter=adapter,
            blobs=seams.blobs,
            gateway=seams.model,
            candidate_fields={
                "description": (exemplar_prod.description_html or "") + "<p>hand edit</p>"
            },
        )
        assert outcome.committed, outcome.status
        exemplar_version_id = outcome.version.id
        exemplar_hash = outcome.version.content_hash
        db.commit()

    # A hand publish appended a usage event, but NO meter debit (the subscription pays for it).
    with build_sessionmaker(engine)() as db:
        assert _meter_debits(db, seeded.store_id) == []

    # Build the evidence-approved run: a SavedBulkAction + a BulkRun in APPROVED with the exemplar
    # as its hand-verified evidence — the same triple the M6 gate reads.
    with build_sessionmaker(engine)() as db:
        saved = SavedBulkAction(
            store_id=seeded.store_id,
            created_by=seeded.user_id,
            status="run_snapshot",
            selection_rule_kind="catalog",
            selection_rule_params={},
            resolved_snapshot={"pdp_ids": [str(member_id)], "size": 1},
        )
        db.add(saved)
        db.flush()
        run = BulkRun(
            store_id=seeded.store_id,
            saved_bulk_action_id=saved.id,
            state=APPROVED,
            selection_rule_kind="catalog",
            selection_rule_params={},
            approved_snapshot={
                "pdp_ids": [str(member_id), str(exemplar_id)],
                "size": 2,
                "resolved_at": dt.datetime.now(dt.UTC).isoformat(),
            },
            exemplar_version_id=exemplar_version_id,
            exemplar_pdp_id=exemplar_id,
            evidence_content_hash=exemplar_hash,
            approved_by=seeded.user_id,
            verified_at=dt.datetime.now(dt.UTC),
            created_by=seeded.user_id,
        )
        db.add(run)
        db.commit()
        run_id = run.id

    # --- DETECTION: resolve membership + judge relevance. This writes NO meter debit. ---------
    with build_sessionmaker(engine)() as db:
        rule = db.get(SourceGroupRule, rule_id)
        membership = group_rule.resolve_group_membership(
            db, store_id=seeded.store_id, rule=rule, adapter=adapter
        )
        db.commit()
        assert member_id in membership.member_pdp_ids
    with build_sessionmaker(engine)() as db:
        # A detection is not a publish (M6/M7): the ledger has no debit after membership resolution.
        assert _meter_debits(db, seeded.store_id) == []

    # --- GROUP APPLY: the accepted member is published under the run → exactly one debit. ------
    with build_sessionmaker(engine)() as db:
        rule = db.get(SourceGroupRule, rule_id)
        run = db.get(BulkRun, run_id)
        result = group_apply.apply_source_to_group(
            db,
            store_id=seeded.store_id,
            rule=rule,
            run=run,
            adapter=adapter,
            blobs=seams.blobs,
            gateway=seams.model,
            user_id=seeded.user_id,
        )
        db.commit()
        published_ids = result.published_version_ids

    assert len(published_ids) == 1, [m.outcome for m in result.members]
    # Relevance accepted the member at stage 0 (identifier match) — zero model calls.
    assert result.model_calls == 0

    with build_sessionmaker(engine)() as db:
        debits = _meter_debits(db, seeded.store_id)
        # EXACTLY ONE debit, for the published version, and never a second for the same version
        # (the uq index would forbid it). Never both a detection and a publish debit on one page.
        assert len(debits) == 1
        assert debits[0].version_id == published_ids[0]
        assert debits[0].entry_micros < 0 and debits[0].bulk_run_id == run_id
        # The published version is a real live row under the run.
        version = db.get(PdpVersion, published_ids[0])
        assert version.kind == "published" and version.bulk_run_id == run_id


# ============================================================================================
# 6. The approved-snapshot boundary: an auto-inherited member OUTSIDE the run's approved
#    snapshot is never published and never billed — invariant (d), pinned (D-025).
# ============================================================================================
def test_group_apply_never_publishes_a_member_outside_the_approved_snapshot(migrated_instance):
    """A group member the human sign-off never covered is skipped, not published or billed.

    The run re-resolves group membership (auto-inherit), so a member can be *in the current group*
    yet *outside* the set the human approved (``approved_snapshot``). Both members here are group
    members and both would relevance-accept, so absent the boundary the apply would publish and bill
    **both**. The run's approved snapshot covers only the first, so the apply publishes exactly one
    and writes exactly one debit; the second is reported ``OUTSIDE_APPROVED_SCOPE`` — never
    published, never billed, and never even judged (the gate is *before* the relevance cascade).

    Mutation this pins: drop the ``if pdp_id not in approved`` gate in ``apply_source_to_group`` and
    the out-of-scope member publishes to the live store under this run and writes a second meter
    debit — this test then fails on the published count, the debit count, and the member outcome.
    """
    engine = migrated_instance.engine
    seams = migrated_instance.seams
    transport = MockShopifyTransport()
    adapter = MockShopifyAdapter(transport=transport)
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)

    # The Bosch group: fixture products 0/10/20/30. Two of them are the members; both are "Bosch
    # Brake Pads NN", so they carry the same relevance tokens and both accept at stage 1 (lexical).
    bosch_gids = transport.resolve("brand", "Bosch")
    assert len(bosch_gids) >= 2
    in_scope_gid, out_scope_gid = bosch_gids[0], bosch_gids[1]
    exemplar_gid = "gid://shopify/Product/1003"  # K&N air filter — NOT Bosch, not a group member
    assert exemplar_gid not in bosch_gids

    in_prod = adapter.read_product(in_scope_gid)
    out_prod = adapter.read_product(out_scope_gid)
    exemplar_prod = adapter.read_product(exemplar_gid)
    # Source text carries the members' identity tokens → lexical coverage 1.0 → both ACCEPT.
    relevant_text = f"{in_prod.vendor} {in_prod.product_type} spec document"

    with build_sessionmaker(engine)() as db:
        db.get(Store, seeded.store_id).tier = "tier_1"  # a paid store (bulk is a paid capability)
        _seed_write_connection(db, seeded.store_id, seeded.user_id)
        db.add(
            FieldMapping(
                store_id=seeded.store_id,
                pdp_field="description",
                platform_address="descriptionHtml",
                mapped_by=seeded.user_id,
            )
        )
        addon_service.subscribe_addon(db, store_id=seeded.store_id, user_id=seeded.user_id)

        in_member = _seed_pdp(
            db,
            seeded.store_id,
            in_scope_gid,
            url=in_prod.identifiers.url,
            live_body=in_prod.description_html or "",
        )
        out_member = _seed_pdp(
            db,
            seeded.store_id,
            out_scope_gid,
            url=out_prod.identifiers.url,
            live_body=out_prod.description_html or "",
        )
        exemplar = _seed_pdp(
            db,
            seeded.store_id,
            exemplar_gid,
            url=exemplar_prod.identifiers.url,
            live_body=exemplar_prod.description_html or "",
        )

        # A source with a bound description fact (something to publish) and the members' tokens.
        source = _make_source(
            db,
            seeded.store_id,
            seeded.user_id,
            _source_payload(
                fields={"spec": "OEM brake pad torque and fitment detail"}, text=relevant_text
            ),
        )
        from pdpd.sources.binding import confirm_binding

        confirm_binding(
            db,
            store_id=seeded.store_id,
            source_id=source.id,
            source_key="spec",
            pdp_field="description",
            user_id=seeded.user_id,
        )
        rule = group_rule.create_group_rule(
            db,
            store_id=seeded.store_id,
            source_id=source.id,
            user_id=seeded.user_id,
            predicate_kind="brand",
            predicate_value="Bosch",
        )
        db.commit()
        in_member_id, out_member_id, exemplar_id = in_member.id, out_member.id, exemplar.id
        rule_id = rule.id

    # Publish the exemplar by hand (no bulk_run_id → no debit) — the run's hand-verified evidence.
    with build_sessionmaker(engine)() as db:
        outcome = publish_service.publish_pdp(
            db,
            store_id=seeded.store_id,
            pdp_id=exemplar_id,
            user_id=seeded.user_id,
            adapter=adapter,
            blobs=seams.blobs,
            gateway=seams.model,
            candidate_fields={
                "description": (exemplar_prod.description_html or "") + "<p>hand edit</p>"
            },
        )
        assert outcome.committed, outcome.status
        exemplar_version_id, exemplar_hash = outcome.version.id, outcome.version.content_hash
        db.commit()

    # The approved run covers ONLY the in-scope member (+ the exemplar) — the out-scope member,
    # though it is in the group, was never signed off on.
    with build_sessionmaker(engine)() as db:
        saved = SavedBulkAction(
            store_id=seeded.store_id,
            created_by=seeded.user_id,
            status="run_snapshot",
            selection_rule_kind="catalog",
            selection_rule_params={},
            resolved_snapshot={"pdp_ids": [str(in_member_id)], "size": 1},
        )
        db.add(saved)
        db.flush()
        run = BulkRun(
            store_id=seeded.store_id,
            saved_bulk_action_id=saved.id,
            state=APPROVED,
            selection_rule_kind="catalog",
            selection_rule_params={},
            approved_snapshot={
                "pdp_ids": [str(in_member_id), str(exemplar_id)],
                "size": 2,
                "resolved_at": dt.datetime.now(dt.UTC).isoformat(),
            },
            exemplar_version_id=exemplar_version_id,
            exemplar_pdp_id=exemplar_id,
            evidence_content_hash=exemplar_hash,
            approved_by=seeded.user_id,
            verified_at=dt.datetime.now(dt.UTC),
            created_by=seeded.user_id,
        )
        db.add(run)
        db.commit()
        run_id = run.id

    with build_sessionmaker(engine)() as db:
        rule = db.get(SourceGroupRule, rule_id)
        run = db.get(BulkRun, run_id)
        result = group_apply.apply_source_to_group(
            db,
            store_id=seeded.store_id,
            rule=rule,
            run=run,
            adapter=adapter,
            blobs=seams.blobs,
            gateway=seams.model,
            user_id=seeded.user_id,
        )
        db.commit()
        by_pdp = {m.pdp_id: m for m in result.members}
        published_ids = result.published_version_ids

    # BOTH members were resolved into the apply (non-vacuous: the out-scope member is a real group
    # member the re-resolution returned) — the boundary, not membership, is what excluded it.
    assert in_member_id in by_pdp and out_member_id in by_pdp
    assert by_pdp[in_member_id].outcome is group_apply.MemberOutcome.PUBLISHED
    assert by_pdp[out_member_id].outcome is group_apply.MemberOutcome.OUTSIDE_APPROVED_SCOPE
    assert by_pdp[out_member_id].published_version_id is None
    assert len(published_ids) == 1  # exactly the one in-scope member

    with build_sessionmaker(engine)() as db:
        # Exactly one debit — the in-scope publish. The out-scope member cost nothing.
        debits = _meter_debits(db, seeded.store_id)
        assert len(debits) == 1
        assert debits[0].bulk_run_id == run_id

        # The out-scope member has NO published version at all — it never reached the live store.
        out_published = db.scalar(
            select(func.count())
            .select_from(PdpVersion)
            .where(PdpVersion.pdp_id == out_member_id, PdpVersion.kind == "published")
        )
        assert out_published == 0

        # And it was never even judged — the gate sits before the relevance cascade, so only the
        # in-scope member wrote a verdict row.
        verdicts = db.scalar(
            select(func.count())
            .select_from(RelevanceVerdict)
            .where(RelevanceVerdict.store_id == seeded.store_id)
        )
        assert verdicts == 1
