"""Component: single-PDP revert as a re-push (FR-5, spec 01 §11; issue #56).

Over a real cluster + the mock Shopify adapter. The properties under test are the ones the
product *promises* about revert, not the mechanics of the write-back (that is
``test_publish_pipeline.py`` — revert deliberately reuses it):

* a revert **appends** and never mutates: history grows, every prior row is byte-identical after;
* the restored content matches the stored version **byte for byte** on the live page after
  read-back;
* **zero credit events** — the one publish path that bills nothing;
* **media pdpd added survives** — reverting content removes no asset;
* the safety judges run **invisibly**, and a hard fail **surfaces** rather than proceeding;
* the candidate is a **stored, never-fenced** body and is still judged with full manifest
  coverage (the #53 dependency).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import pytest
from seed import seed_connected_store
from sqlalchemy import select

from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.audit import AuditLog
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.identity import StoreConnection
from pdpd.db.models.media import MediaItem
from pdpd.db.models.usage import UsageEvent
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.stores import publish as pub
from pdpd.stores import revert as rev

pytestmark = pytest.mark.component

_GID = "gid://shopify/Product/1001"

#: A stored version body carrying load-bearing entities that ``fence_and_mask`` never masks —
#: prose-bearing wrappers, and a hook nested inside one (issue #53). Reverting pushes this exact
#: markup back at a live page having never fenced it.
_ENTITY_BODY = (
    "<p>A low oak stool, hand-shaped and oiled, steady enough to stand on for years.</p>"
    '<div data-widget="reviews" data-shop="acme">Customer reviews load here.</div>'
    '<div data-section="sizing"><p>Runs small; size up.</p>'
    '<span data-fit="true">Order one size up.</span></div>'
    "<div data-reviews>Verified buyer reviews load here.</div>"
)


@dataclass(frozen=True)
class Fixture:
    store_id: uuid.UUID
    user_id: uuid.UUID
    pdp_id: uuid.UUID
    url: str
    #: The stored version a revert restores (the pre-edit content).
    target_version_id: uuid.UUID
    target_desc: str


def _seed_edited_page(engine, *, original_desc: str, current_desc: str) -> Fixture:
    """Seed a page whose live state is ``current_desc`` and whose history holds ``original_desc``.

    The baseline is the revert target; a published version sits on top of it (closed predecessor,
    open successor) exactly as a real publish would have left the chain. The live storefront is
    set to ``current_desc`` so the page and the version store agree — otherwise every revert would
    (correctly) refuse as a your-page-changed conflict.
    """
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)
    probe = MockShopifyAdapter()
    product = probe.read_product(_GID)
    url = product.identifiers.url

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

        import datetime as dt

        opened = dt.datetime.now(dt.UTC) - dt.timedelta(days=2)
        closed = dt.datetime.now(dt.UTC) - dt.timedelta(days=1)
        baseline = PdpVersion(
            store_id=seeded.store_id,
            pdp_id=pdp.id,
            content_hash=content_hash({"description": original_desc}),
            fields={"description": original_desc},
            kind="baseline",
            provenance="pdpd_push",
            live_from=opened,
            live_until=closed,
        )
        db.add(baseline)
        db.add(
            PdpVersion(
                store_id=seeded.store_id,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": current_desc}),
                fields={"description": current_desc},
                kind="published",
                provenance="pdpd_push",
                live_from=closed,
                created_by=seeded.user_id,
            )
        )
        db.commit()
        fx = Fixture(
            store_id=seeded.store_id,
            user_id=seeded.user_id,
            pdp_id=pdp.id,
            url=url,
            target_version_id=baseline.id,
            target_desc=original_desc,
        )

    return fx


def _sync_live(adapter: MockShopifyAdapter, desc: str) -> None:
    """Put the mock storefront in the state the version chain says is live."""
    from pdpd.adapters.normalized import MappedFieldWrite, PdpField

    adapter.write_fields(
        _GID,
        (
            MappedFieldWrite(
                field=PdpField.DESCRIPTION, platform_address="descriptionHtml", value=desc
            ),
        ),
    )


def _revert(migrated_instance, fx: Fixture, adapter, *, confirmed: bool = True, **kw):
    with build_sessionmaker(migrated_instance.engine)() as db:
        outcome = rev.revert_pdp_to_version(
            db,
            store_id=fx.store_id,
            version_id=fx.target_version_id,
            user_id=fx.user_id,
            adapter=adapter,
            blobs=migrated_instance.seams.blobs,
            gateway=migrated_instance.seams.model,
            confirmed=confirmed,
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


def _standard(engine, adapter) -> Fixture:
    """The common shape: an original that was later expanded, live page synced to the expansion."""
    original = "<p>The original two-line description of a low oak stool.</p>"
    current = original + "<p>" + ("A long marketing expansion. " * 20) + "</p>"
    fx = _seed_edited_page(engine, original_desc=original, current_desc=current)
    _sync_live(adapter, current)
    return fx


# --- append, never mutate ---------------------------------------------------------------------
def test_revert_appends_a_version_and_never_mutates_history(migrated_instance):
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _standard(engine, adapter)

    before = _versions(engine, fx.pdp_id)
    before_ids = [v.id for v in before]
    before_hashes = {v.id: v.content_hash for v in before}
    before_fields = {v.id: dict(v.fields or {}) for v in before}

    outcome = _revert(migrated_instance, fx, adapter)
    assert outcome.status == pub.PUBLISHED, outcome.message
    assert outcome.committed

    after = _versions(engine, fx.pdp_id)
    assert len(after) == len(before) + 1, "a revert appends exactly one version"
    # Every pre-existing row is untouched in content — the sole permitted mutation is closing
    # live_until, which is enforced by a database trigger, not by this assertion.
    for v in after:
        if v.id in before_hashes:
            assert v.content_hash == before_hashes[v.id]
            assert dict(v.fields or {}) == before_fields[v.id]
    # The restored version itself is still there, still immutable — history never rewinds.
    assert fx.target_version_id in [v.id for v in after]

    new = [v for v in after if v.id not in before_ids]
    assert len(new) == 1
    appended = new[0]
    assert appended.kind == "published"
    assert appended.provenance == "revert_of"
    assert appended.revert_of_version_id == fx.target_version_id
    assert appended.id != fx.target_version_id, "a revert is a new row, never the old one re-lived"
    assert appended.live_until is None  # the appended version is the open, live one


def test_the_reverted_content_matches_the_stored_version_byte_for_byte(migrated_instance):
    """The whole promise: what comes back is what was stored, not an approximation of it."""
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _standard(engine, adapter)

    outcome = _revert(migrated_instance, fx, adapter)
    assert outcome.status == pub.PUBLISHED, outcome.message

    # On the platform, after the write and the read-back.
    assert adapter.read_product(_GID).description_html == fx.target_desc
    # And in the appended version's own payload.
    appended = outcome.publish.version
    with build_sessionmaker(engine)() as db:
        row = db.get(PdpVersion, appended.id)
        from pdpd.stores import versions as version_service

        assert (
            version_service.rehydrate_fields(row, migrated_instance.seams.blobs)["description"]
            == fx.target_desc
        )


def test_the_temporal_chain_closes_the_predecessor(migrated_instance):
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _standard(engine, adapter)

    _revert(migrated_instance, fx, adapter)
    rows = _versions(engine, fx.pdp_id)
    open_rows = [v for v in rows if v.live_until is None]
    assert len(open_rows) == 1, "exactly one version is live after a revert"
    assert open_rows[0].provenance == "revert_of"


# --- costs nothing --------------------------------------------------------------------------
def test_a_revert_records_no_credit_event(migrated_instance):
    """FR-5: a revert costs no credits. The publish meter is the thing that must not fire."""
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _standard(engine, adapter)

    outcome = _revert(migrated_instance, fx, adapter)
    assert outcome.status == pub.PUBLISHED, outcome.message

    with build_sessionmaker(engine)() as db:
        meters = db.scalars(
            select(UsageEvent).where(
                UsageEvent.store_id == fx.store_id, UsageEvent.kind == "publish"
            )
        ).all()
        assert meters == [], "a revert must record no publish meter event"
        # It is still audited — free is not the same as unrecorded (spec 08 §4).
        actions = set(
            db.scalars(select(AuditLog.action).where(AuditLog.store_id == fx.store_id)).all()
        )
        assert "pdp.revert" in actions
        assert "pdp.publish" not in actions


# --- media survives -------------------------------------------------------------------------
def test_a_revert_never_strips_media_pdpd_added(migrated_instance):
    """Reverting *content* removes no asset — removal is always its own act (FR-5)."""
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _standard(engine, adapter)

    live_media_before = {m.url for m in adapter.read_product(_GID).media}
    with build_sessionmaker(engine)() as db:
        db.add(
            MediaItem(
                store_id=fx.store_id,
                pdp_id=fx.pdp_id,
                kind="youtube_link",
                youtube_url="https://www.youtube.com/watch?v=pdpd-added",
                added_by_pdpd=True,
                state="published",
                position=3,
            )
        )
        db.commit()

    outcome = _revert(migrated_instance, fx, adapter)
    assert outcome.status == pub.PUBLISHED, outcome.message

    with build_sessionmaker(engine)() as db:
        item = db.scalar(
            select(MediaItem).where(
                MediaItem.store_id == fx.store_id, MediaItem.added_by_pdpd.is_(True)
            )
        )
        assert item is not None, "the pdpd-added asset row survived the revert"
        # Not published→greyed_out either: greying is *recording a removal*, and a revert may not
        # change an asset's state as a side effect. The next publish reconciles that (FR-5).
        assert item.state == "published", f"state became {item.state!r} — a revert touched media"
    # And nothing was removed from the live product either.
    assert {m.url for m in adapter.read_product(_GID).media} >= live_media_before


def test_a_revert_does_not_sweep_unrelated_draft_media_onto_the_page(migrated_instance):
    """The mirror of the rule above: a revert neither strips *nor* adds assets."""
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _standard(engine, adapter)

    with build_sessionmaker(engine)() as db:
        db.add(
            MediaItem(
                store_id=fx.store_id,
                pdp_id=fx.pdp_id,
                kind="image",
                blob_ref="blob-work-in-progress",
                added_by_pdpd=True,
                state="draft",
                position=1,
            )
        )
        db.commit()

    outcome = _revert(migrated_instance, fx, adapter)
    assert outcome.status == pub.PUBLISHED, outcome.message
    assert outcome.publish.media_published == 0

    with build_sessionmaker(engine)() as db:
        item = db.scalar(select(MediaItem).where(MediaItem.blob_ref == "blob-work-in-progress"))
        assert item.state == "draft", "the revert published an unrelated draft asset"


# --- confirmation ---------------------------------------------------------------------------
def test_revert_without_confirmation_is_refused_before_any_write(migrated_instance):
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _standard(engine, adapter)
    live_before = adapter.read_product(_GID).description_html

    with pytest.raises(rev.RevertConfirmationRequired):
        _revert(migrated_instance, fx, adapter, confirmed=False)

    assert adapter.read_product(_GID).description_html == live_before
    assert len(_versions(engine, fx.pdp_id)) == 2, "no version was appended"


def test_a_version_from_another_store_cannot_be_reverted_to(migrated_instance):
    """The store is the tenant boundary (ADR 0002) — revert does not get to cross it."""
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _standard(engine, adapter)
    other = seed_connected_store(engine, email="other@seed.example")

    with build_sessionmaker(engine)() as db:
        with pytest.raises(rev.RevertTargetError):
            rev.revert_pdp_to_version(
                db,
                store_id=other.store_id,
                version_id=fx.target_version_id,
                user_id=other.user_id,
                adapter=adapter,
                blobs=migrated_instance.seams.blobs,
                gateway=migrated_instance.seams.model,
                confirmed=True,
            )


# --- idempotency ----------------------------------------------------------------------------
def test_reverting_twice_appends_only_one_version(migrated_instance):
    """Per-item idempotency, checked against the version store rather than a ledger."""
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _standard(engine, adapter)

    first = _revert(migrated_instance, fx, adapter)
    assert first.status == pub.PUBLISHED, first.message
    after_first = len(_versions(engine, fx.pdp_id))

    second = _revert(migrated_instance, fx, adapter)
    assert second.status == rev.ALREADY_REVERTED
    assert second.settled and not second.committed
    assert len(_versions(engine, fx.pdp_id)) == after_first, "a second revert double-pushed"


# --- the judge runs invisibly, and failures surface ------------------------------------------
def test_a_judge_hard_fail_during_revert_surfaces_and_blocks(migrated_instance):
    """Spec 01 §11: judge failure on the stored version vs today's page → surfaced, revert blocked.

    Today's page carries a mount hook the stored version predates, so restoring that version
    *loses* it. The deterministic veto is absolute and applies to revert exactly as it applies to
    a publish — the revert must not proceed silently.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()

    original = "<p>The original description, written before the reviews app was installed.</p>"
    # The live page has since gained a load-bearing widget the stored version cannot carry back.
    current = original + '<div data-widget="reviews" data-shop="acme">Customer reviews.</div>'
    fx = _seed_edited_page(engine, original_desc=original, current_desc=current)
    _sync_live(adapter, current)

    outcome = _revert(migrated_instance, fx, adapter)

    assert outcome.status == pub.JUDGE_BLOCKED, f"got {outcome.status}: {outcome.message}"
    assert outcome.publish is not None and outcome.publish.report is not None, (
        "the failure surfaced without its Preservation Report"
    )
    assert not outcome.committed
    # Nothing was written: the live page still carries the widget.
    assert "data-widget" in (adapter.read_product(_GID).description_html or "")
    assert len(_versions(engine, fx.pdp_id)) == 2, "a blocked revert appended a version"


def test_a_stored_version_with_nested_entities_is_judged_with_full_manifest_coverage(
    migrated_instance,
):
    """The #53 dependency, exercised through a real revert (issue #56).

    Revert's candidate is a **stored** body — it never passed through ``fence_and_mask``, so its
    load-bearing entities are protected by manifest keying alone. Here the *live* page has had a
    hook stripped out of a prose-bearing wrapper and one nested inside another wrapper deleted:
    restoring the stored version is safe (it only adds them back), but the same comparison run the
    other way is what protects a page. Both directions are asserted, so a manifest that stopped
    keying nested entities would fail here rather than silently pass every revert.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()

    # Today's page: the reviews hooks stripped and the nested fit hook's element deleted — the
    # exact shapes an ordinary "tidy this up" turn produces on a prose-bearing wrapper.
    stripped = _ENTITY_BODY.replace(
        '<div data-widget="reviews" data-shop="acme">Customer reviews load here.</div>',
        "<div>Customer reviews load here.</div>",
    ).replace('<span data-fit="true">Order one size up.</span>', "")

    fx = _seed_edited_page(engine, original_desc=_ENTITY_BODY, current_desc=stripped)
    _sync_live(adapter, stripped)

    # Restoring is a pure *gain* of entities, so it passes and lands byte-for-byte.
    outcome = _revert(migrated_instance, fx, adapter)
    assert outcome.status == pub.PUBLISHED, outcome.message
    restored = adapter.read_product(_GID).description_html
    assert restored == _ENTITY_BODY
    assert 'data-fit="true"' in restored
    assert 'data-widget="reviews"' in restored

    # And the reverse comparison — the one that guards a page — still hard-fails on the very
    # entities this stored version carries, proving the manifest keyed them without any fencing.
    from pdpd.judge import judge_tier1
    from pdpd.judge.report import HARD_FAIL

    assert judge_tier1(_ENTITY_BODY, stripped).outcome == HARD_FAIL
    hard_kinds = {f.kind for f in judge_tier1(_ENTITY_BODY, stripped).hard_findings}
    assert "hooked_wrapper" in hard_kinds, f"hard findings were {sorted(hard_kinds)}"
