"""Component: the paid publish pipeline end to end (spec 01 §8a, spec 04 §5; issue #43).

Over a real cluster + the mock Shopify adapter (the only platform surface, no network): the full
write-back sequence and every §8a failure mode — the your-page-changed refusal, the judge block,
the mangle → auto-revert (D-014), push-failure atomicity, unmapped-fields-untouched at the
adapter boundary, the version-store temporal chain on commit, and media publish/reconciliation.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import pytest
from seed import seed_connected_store
from sqlalchemy import select

from pdpd.adapters.errors import AdapterError
from pdpd.adapters.normalized import MappedFieldWrite
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.db.models.audit import AuditLog
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.identity import StoreConnection
from pdpd.db.models.media import MediaItem
from pdpd.db.models.usage import UsageEvent
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.stores import publish as pub
from pdpd.stores.publish_consent import WriteConnectionRequired

pytestmark = pytest.mark.component

# gid://shopify/Product/1001 → default template (no page builder), published storefront url.
_GID = "gid://shopify/Product/1001"


@dataclass(frozen=True)
class Fixture:
    store_id: uuid.UUID
    user_id: uuid.UUID
    pdp_id: uuid.UUID
    live_desc: str
    url: str


def _seed_publishable(
    engine,
    *,
    baseline_desc: str,
    candidate_desc: str,
    with_write_connection: bool = True,
    extra_mappings: dict[str, str] | None = None,
) -> Fixture:
    """Seed a store + PDP + description mapping + baseline + WIP ready to publish.

    ``baseline_desc`` is the last-known version body (the predecessor); ``candidate_desc`` is the
    approved WIP body. A write connection is seeded unless a test is exercising the consent gate.
    """
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)
    probe = MockShopifyAdapter()
    product = probe.read_product(_GID)
    url = product.identifiers.url
    live_desc = product.description_html or ""

    with build_sessionmaker(engine)() as db:
        pdp = Pdp(
            store_id=seeded.store_id,
            platform_product_id=_GID,
            url=url,
            title=product.identifiers.title,
        )
        db.add(pdp)
        db.flush()

        db.add(
            FieldMapping(
                store_id=seeded.store_id,
                pdp_field="description",
                platform_address="descriptionHtml",
                mapped_by=seeded.user_id,
            )
        )
        for pdp_field, address in (extra_mappings or {}).items():
            db.add(
                FieldMapping(
                    store_id=seeded.store_id,
                    pdp_field=pdp_field,
                    platform_address=address,
                    mapped_by=seeded.user_id,
                )
            )

        db.add(
            PdpVersion(
                store_id=seeded.store_id,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": baseline_desc}),
                fields={"description": baseline_desc},
                kind="baseline",
                provenance="pdpd_push",
            )
        )
        db.add(
            WipState(
                store_id=seeded.store_id,
                pdp_id=pdp.id,
                user_id=seeded.user_id,
                current_fields={"description": candidate_desc},
                undo_stack=[],
            )
        )
        if with_write_connection:
            db.add(
                StoreConnection(
                    store_id=seeded.store_id,
                    scope="write",
                    platform_identity_email=STORE_ACCOUNT_EMAIL,
                    token_ref=f"store/{seeded.store_id}/connection/write/token",
                    granted_by=seeded.user_id,
                    status="active",
                )
            )
        db.commit()
        return Fixture(
            store_id=seeded.store_id,
            user_id=seeded.user_id,
            pdp_id=pdp.id,
            live_desc=live_desc,
            url=url,
        )


def _publish(migrated_instance, fx: Fixture, adapter, **kw):
    with build_sessionmaker(migrated_instance.engine)() as db:
        outcome = pub.publish_pdp(
            db,
            store_id=fx.store_id,
            pdp_id=fx.pdp_id,
            user_id=fx.user_id,
            adapter=adapter,
            blobs=migrated_instance.seams.blobs,
            gateway=migrated_instance.seams.model,
            **kw,
        )
        db.commit()
        return outcome


def _versions(engine, pdp_id: uuid.UUID) -> list[PdpVersion]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(PdpVersion)
                .where(PdpVersion.pdp_id == pdp_id)
                .order_by(PdpVersion.live_from.asc(), PdpVersion.created_at.asc())
            )
        )


# --- happy path ----------------------------------------------------------------------------
def test_publish_commits_a_published_version_and_meters_it(migrated_instance):
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    live = MockShopifyAdapter().read_product(_GID).description_html or ""
    candidate = live + "<p>Now with an improved fit and finish.</p>"
    fx = _seed_publishable(engine, baseline_desc=live, candidate_desc=candidate)

    outcome = _publish(migrated_instance, fx, adapter)
    assert outcome.status == pub.PUBLISHED, outcome.message
    assert outcome.version is not None
    assert outcome.snapshot_ref and outcome.diff_ref

    published = [v for v in _versions(engine, fx.pdp_id) if v.kind == "published"]
    baselines = [v for v in _versions(engine, fx.pdp_id) if v.kind == "baseline"]
    assert len(published) == 1
    v = published[0]
    assert v.provenance == "pdpd_push"
    assert v.live_until is None  # the new version is the open, live one
    assert v.live_from is not None
    assert v.judge_report_ref is not None  # the judge report is linked
    assert v.diff_ref is not None
    # Predecessor (baseline) was closed — the temporal chain (ADR 0002).
    assert baselines[0].live_until is not None

    with build_sessionmaker(engine)() as db:
        # The publish meter event committed in the same transaction (spec 03 §5).
        meters = db.scalars(
            select(UsageEvent).where(
                UsageEvent.store_id == fx.store_id, UsageEvent.kind == "publish"
            )
        ).all()
        assert len(meters) == 1
        # The publish is audited (spec 08 §4).
        actions = set(
            db.scalars(select(AuditLog.action).where(AuditLog.store_id == fx.store_id)).all()
        )
        assert "pdp.publish" in actions
        assert "pdp.publish.preread" in actions
    # The live page now carries the candidate (the write landed and read back).
    assert "improved fit and finish" in adapter.read_public_page(fx.url).html


# --- write consent gate (D-013) ------------------------------------------------------------
def test_publish_without_write_consent_is_refused(migrated_instance):
    engine = migrated_instance.engine
    live = MockShopifyAdapter().read_product(_GID).description_html or ""
    fx = _seed_publishable(
        engine, baseline_desc=live, candidate_desc=live + "<p>edit</p>", with_write_connection=False
    )
    with build_sessionmaker(engine)() as db:
        with pytest.raises(WriteConnectionRequired):
            pub.publish_pdp(
                db,
                store_id=fx.store_id,
                pdp_id=fx.pdp_id,
                user_id=fx.user_id,
                adapter=MockShopifyAdapter(),
                blobs=migrated_instance.seams.blobs,
                gateway=migrated_instance.seams.model,
            )
    # No version committed.
    assert [v for v in _versions(engine, fx.pdp_id) if v.kind == "published"] == []


# --- your-page-changed ---------------------------------------------------------------------
def test_your_page_changed_refuses_and_commits_no_version(migrated_instance):
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    original = adapter.read_product(_GID).description_html or ""
    # The merchant changed the live page underneath us: the live body no longer matches baseline.
    adapter.write_fields(
        _GID,
        (
            MappedFieldWrite(
                field=pub.PdpField.DESCRIPTION,
                platform_address="descriptionHtml",
                value="<p>A completely different body the merchant wrote by hand.</p>",
            ),
        ),
    )
    fx = _seed_publishable(
        engine, baseline_desc=original, candidate_desc=original + "<p>our edit</p>"
    )

    outcome = _publish(migrated_instance, fx, adapter)
    assert outcome.status == pub.YOUR_PAGE_CHANGED
    assert outcome.conflict_reason is not None
    assert [v for v in _versions(engine, fx.pdp_id) if v.kind == "published"] == []


# --- judge hard fail -----------------------------------------------------------------------
def test_judge_hard_fail_blocks_the_publish(migrated_instance):
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    # The live page carries a load-bearing widget (a reviews script + mount).
    widget_body = (
        '<script src="https://cdn.example.com/reviews.js"></script>'
        '<div class="jdgm-widget"></div>'
        "<p>Nordic wool throw — warm, heavy, honest.</p>"
    )
    adapter.write_fields(
        _GID,
        (
            MappedFieldWrite(
                field=pub.PdpField.DESCRIPTION,
                platform_address="descriptionHtml",
                value=widget_body,
            ),
        ),
    )
    # The candidate drops the widget → tier-1 hard fail.
    candidate = "<p>Nordic wool throw — warm, heavy, honest, and beautifully made.</p>"
    fx = _seed_publishable(engine, baseline_desc=widget_body, candidate_desc=candidate)

    outcome = _publish(migrated_instance, fx, adapter)
    assert outcome.status == pub.JUDGE_BLOCKED
    assert outcome.report is not None and outcome.report.blocks_publish
    assert [v for v in _versions(engine, fx.pdp_id) if v.kind == "published"] == []
    # The live page still carries the widget — nothing was written.
    assert "reviews.js" in adapter.read_public_page(fx.url).html


@pytest.mark.parametrize(
    "override",
    [
        pub.PublishOverride(reason="", typed_confirmation=""),
        pub.PublishOverride(reason="", typed_confirmation="PUBLISH ANYWAY"),
        pub.PublishOverride(reason="   ", typed_confirmation="PUBLISH ANYWAY"),
        pub.PublishOverride(reason="widget retired", typed_confirmation=""),
        pub.PublishOverride(reason="widget retired", typed_confirmation="publish anyway"),
        pub.PublishOverride(reason="widget retired", typed_confirmation="yes"),
    ],
    ids=["both-empty", "no-reason", "blank-reason", "no-phrase", "wrong-case", "wrong-phrase"],
)
def test_a_malformed_override_never_bypasses_the_hard_fail(migrated_instance, override):
    """The typed confirmation is the friction, not decoration — an empty form is not consent.

    Validated in the service, so this holds for every caller and not just the HTTP route, and it
    is refused *before* the pipeline touches the adapter: nothing is written, ever.
    """
    engine = migrated_instance.engine
    adapter = _RecordingAdapter()
    widget_body = (
        '<script src="https://cdn.example.com/reviews.js"></script>'
        "<p>Nordic wool throw — warm, heavy, honest.</p>"
    )
    adapter.write_fields(
        _GID,
        (
            MappedFieldWrite(
                field=pub.PdpField.DESCRIPTION,
                platform_address="descriptionHtml",
                value=widget_body,
            ),
        ),
    )
    adapter.written.clear()  # ignore the setup write; only the publish path matters below
    candidate = "<p>Nordic wool throw — warm, heavy, honest, and beautifully made.</p>"
    fx = _seed_publishable(engine, baseline_desc=widget_body, candidate_desc=candidate)

    with pytest.raises(pub.InvalidOverrideError):
        _publish(migrated_instance, fx, adapter, override=override)

    # The veto stands: no write crossed the adapter boundary and no version committed.
    assert adapter.written == []
    assert "reviews.js" in adapter.read_public_page(fx.url).html
    assert [v for v in _versions(engine, fx.pdp_id) if v.kind == "published"] == []


def test_publish_anyway_override_commits_over_a_hard_fail(migrated_instance):
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    widget_body = (
        '<script src="https://cdn.example.com/reviews.js"></script>'
        "<p>Nordic wool throw — warm, heavy, honest.</p>"
    )
    adapter.write_fields(
        _GID,
        (
            MappedFieldWrite(
                field=pub.PdpField.DESCRIPTION,
                platform_address="descriptionHtml",
                value=widget_body,
            ),
        ),
    )
    candidate = "<p>Nordic wool throw — warm, heavy, honest, and beautifully made.</p>"
    fx = _seed_publishable(engine, baseline_desc=widget_body, candidate_desc=candidate)

    outcome = _publish(
        migrated_instance,
        fx,
        adapter,
        override=pub.PublishOverride(reason="widget retired", typed_confirmation="PUBLISH ANYWAY"),
    )
    assert outcome.status == pub.PUBLISHED
    with build_sessionmaker(engine)() as db:
        report = db.get(type(outcome.judge_report), outcome.judge_report.id)
        assert report.outcome == "hard_fail"  # the record keeps the truth
        assert len(report.overrides) == 1
        assert report.overrides[0]["typed_confirmation"] == "PUBLISH ANYWAY"


# --- mangle → auto-revert (D-014) ----------------------------------------------------------
def test_platform_mangle_triggers_auto_revert(migrated_instance):
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter(transport=MockShopifyTransport(mangle=True))
    live = adapter.read_product(_GID).description_html or ""
    candidate = (
        "<p>Intro sentence that stays intact.</p>"
        "<ul><li>DISTINCTIVE-TAIL-MARKER preserved in the rewrite</li></ul>"
    )
    fx = _seed_publishable(engine, baseline_desc=live, candidate_desc=candidate)

    outcome = _publish(migrated_instance, fx, adapter)
    assert outcome.status == pub.AUTO_REVERTED
    assert outcome.reverted is True
    # No version committed.
    assert [v for v in _versions(engine, fx.pdp_id) if v.kind == "published"] == []
    # The live description was restored to its pre-read original (auto-revert).
    assert (adapter.read_product(_GID).description_html or "") == live
    with build_sessionmaker(engine)() as db:
        actions = set(
            db.scalars(select(AuditLog.action).where(AuditLog.store_id == fx.store_id)).all()
        )
        assert "pdp.publish.auto_reverted" in actions


def test_auto_revert_restores_every_written_field_not_just_the_description(migrated_instance):
    """Auto-revert restores the *whole* write set — the "your live site is untouched" promise.

    Regression: the restore used to be gated on a second, hand-maintained address allowlist that
    had drifted out of step with the capture, so a mapped ``tags`` write was captured but never
    restored — pdpd's tags were left on the live store while the user was told nothing changed.
    The restore is now driven off the capture itself, so the two cannot disagree.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter(transport=MockShopifyTransport(mangle=True))
    product_before = adapter.read_product(_GID)
    live = product_before.description_html or ""
    tags_before = list(product_before.tags)
    seo_before = product_before.seo_description or ""
    assert tags_before, "fixture product must carry tags for this regression to mean anything"

    candidate = (
        "<p>Intro sentence that stays intact.</p>"
        "<ul><li>DISTINCTIVE-TAIL-MARKER preserved in the rewrite</li></ul>"
    )
    fx = _seed_publishable(
        engine,
        baseline_desc=live,
        candidate_desc=candidate,
        extra_mappings={"tags": "tags", "seo_description": "seo.description"},
    )
    with build_sessionmaker(engine)() as db:
        wip = db.scalar(select(WipState).where(WipState.pdp_id == fx.pdp_id))
        wip.current_fields = {
            "description": candidate,
            "tags": "pdpd-injected, another-pdpd-tag",
            "seo_description": "a pdpd meta description",
        }
        db.commit()

    outcome = _publish(migrated_instance, fx, adapter)
    assert outcome.status == pub.AUTO_REVERTED
    assert outcome.reverted is True

    after = adapter.read_product(_GID)
    assert (after.description_html or "") == live
    # Every other written field is back to its pre-read original too — not just the body.
    assert list(after.tags) == tags_before
    assert (after.seo_description or "") == seo_before
    assert [v for v in _versions(engine, fx.pdp_id) if v.kind == "published"] == []


# --- push-failure atomicity ----------------------------------------------------------------
class _FailOnSeoAdapter(MockShopifyAdapter):
    """A mock whose second field write (the SEO field) raises — to prove ordered-with-rollback."""

    def _write_fields(self, platform_product_id, payloads):  # type: ignore[override]
        for p in payloads:
            if p.platform_address == "seo.description":
                raise AdapterError("simulated platform push failure")
        return super()._write_fields(platform_product_id, payloads)


def test_push_failure_rolls_back_and_commits_no_version(migrated_instance):
    engine = migrated_instance.engine
    adapter = _FailOnSeoAdapter()
    live = adapter.read_product(_GID).description_html or ""
    candidate = live + "<p>improved</p>"
    fx = _seed_publishable(
        engine,
        baseline_desc=live,
        candidate_desc=candidate,
        extra_mappings={"seo_description": "seo.description"},
    )
    # The WIP must carry the seo value too, so it is part of the write set.
    with build_sessionmaker(engine)() as db:
        wip = db.scalar(select(WipState).where(WipState.pdp_id == fx.pdp_id))
        wip.current_fields = {"description": candidate, "seo_description": "a new meta description"}
        db.commit()

    outcome = _publish(migrated_instance, fx, adapter)
    assert outcome.status == pub.PUSH_FAILED
    assert outcome.reverted is True
    # The description write that DID land was rolled back — no half-published set.
    assert (adapter.read_product(_GID).description_html or "") == live
    assert [v for v in _versions(engine, fx.pdp_id) if v.kind == "published"] == []


# --- unmapped fields untouched (proven at the adapter boundary) ----------------------------
class _RecordingAdapter(MockShopifyAdapter):
    """Records every field-write payload that crosses the adapter boundary."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.written: list[MappedFieldWrite] = []

    def _write_fields(self, platform_product_id, payloads):  # type: ignore[override]
        self.written.extend(payloads)
        return super()._write_fields(platform_product_id, payloads)


def test_only_mapped_fields_reach_the_adapter_never_the_title(migrated_instance):
    engine = migrated_instance.engine
    adapter = _RecordingAdapter()
    live = adapter.read_product(_GID).description_html or ""
    candidate_desc = live + "<p>edit</p>"
    fx = _seed_publishable(engine, baseline_desc=live, candidate_desc=candidate_desc)

    # Candidate carries title, seo, tags too — but only description is mapped.
    outcome = _publish(
        migrated_instance,
        fx,
        adapter,
        candidate_fields={
            "description": candidate_desc,
            "title_readonly": "A NEW TITLE THE USER TYPED",
            "seo_description": "unmapped meta",
            "tags": "unmapped,tags",
        },
    )
    assert outcome.status == pub.PUBLISHED
    addresses = {p.platform_address for p in adapter.written}
    fields = {p.field.value for p in adapter.written}
    # Only the mapped description address was ever written.
    assert addresses == {"descriptionHtml"}
    assert "title_readonly" not in fields
    assert "seo.description" not in addresses and "tags" not in addresses


# --- version-store temporal chain across two publishes -------------------------------------
def test_two_publishes_form_a_temporal_chain(migrated_instance):
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    live = adapter.read_product(_GID).description_html or ""
    candidate1 = live + "<p>First improvement.</p>"
    fx = _seed_publishable(engine, baseline_desc=live, candidate_desc=candidate1)

    first = _publish(migrated_instance, fx, adapter)
    assert first.status == pub.PUBLISHED

    # Approve a second edit on the now-live page.
    candidate2 = candidate1 + "<p>Second improvement.</p>"
    with build_sessionmaker(engine)() as db:
        wip = db.scalar(select(WipState).where(WipState.pdp_id == fx.pdp_id))
        wip.current_fields = {"description": candidate2}
        db.commit()

    second = _publish(migrated_instance, fx, adapter)
    assert second.status == pub.PUBLISHED

    versions = _versions(engine, fx.pdp_id)
    published = [v for v in versions if v.kind == "published"]
    assert len(published) == 2
    # Exactly one open (live) version; every predecessor closed — no overlap (ADR 0002).
    open_versions = [v for v in versions if v.live_until is None]
    assert len(open_versions) == 1
    assert open_versions[0].id == second.version.id


# --- media publish + Published Assets Library ----------------------------------------------
def test_publish_promotes_draft_media_to_the_published_library(migrated_instance):
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    live = adapter.read_product(_GID).description_html or ""
    candidate = live + "<p>edit</p>"
    fx = _seed_publishable(engine, baseline_desc=live, candidate_desc=candidate)

    with build_sessionmaker(engine)() as db:
        db.add(
            MediaItem(
                store_id=fx.store_id,
                pdp_id=fx.pdp_id,
                kind="image",
                blob_ref="blob-abc123",
                added_by_pdpd=True,
                state="draft",
                position=1,
            )
        )
        db.commit()

    outcome = _publish(migrated_instance, fx, adapter)
    assert outcome.status == pub.PUBLISHED
    assert outcome.media_published == 1
    with build_sessionmaker(engine)() as db:
        library = pub.published_assets_library(db, store_id=fx.store_id)
        assert len(library) == 1
        assert library[0].state == "published"


def test_publish_confirms_removal_of_merchant_deleted_media(migrated_instance):
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    live = adapter.read_product(_GID).description_html or ""
    candidate = live + "<p>edit</p>"
    fx = _seed_publishable(engine, baseline_desc=live, candidate_desc=candidate)

    # A previously pdpd-published image that is NOT on the live product (the merchant deleted it).
    with build_sessionmaker(engine)() as db:
        db.add(
            MediaItem(
                store_id=fx.store_id,
                pdp_id=fx.pdp_id,
                kind="image",
                blob_ref="deleted-by-merchant",
                added_by_pdpd=True,
                state="published",
                position=2,
            )
        )
        db.commit()

    outcome = _publish(migrated_instance, fx, adapter)
    assert outcome.status == pub.PUBLISHED
    assert len(outcome.greyed_media_ids) == 1
    with build_sessionmaker(engine)() as db:
        item = db.scalar(select(MediaItem).where(MediaItem.blob_ref == "deleted-by-merchant"))
        # Greyed on pre-read, then publishing confirmed the removal (spec 01 §5).
        assert item.state == "confirmed_removed"
