"""Bulk setup, the evidence gate, and bucket persistence over a real Postgres (#75).

Service-level coverage of the three rules M6 unit 1 exists to make true:

* **The setup auto-saves and there is exactly one autosave per store/user** — enforced by a partial
  unique index, so a racing second save updates the one row rather than creating a second.
* **A saved bulk action is an intention, not a work order** — the rule re-resolves at run time and
  the result differs from the save-time snapshot when the catalog moved. The exemplar is stored as
  a **reference**: the saved row holds a version id and no version content at all.
* **The evidence gate is hard** — a run cannot leave ``pending_evidence`` without the exemplar +
  approval + verified-at triple, and the *database* refuses it even when the service is bypassed.
  Evidence that has gone stale (the page changed since it was verified) blocks fan-out until it is
  re-verified.

Bucket persistence is covered here too, where disjointness is a constraint rather than an
assertion: ``bulk_bucket_member``'s unique ``(bulk_run_id, pdp_id)`` makes a page in two buckets
unrepresentable.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from seed import seed_connected_store
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from pdpd.db.models.bulk import BulkBucket, BulkBucketMember, BulkRun, SavedBulkAction
from pdpd.db.models.catalog import CatalogDimensions, Pdp
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.stores import bulk_buckets as buckets
from pdpd.stores import bulk_evidence as evidence
from pdpd.stores import bulk_setup as setup

pytestmark = pytest.mark.component

_NOW = dt.datetime(2026, 7, 21, 12, 0, tzinfo=dt.UTC)


# --- seeding ------------------------------------------------------------------------------------
def _session(engine):
    return build_sessionmaker(engine)()


def _add_pdp(db, store_id, *, sku=None, url=None, title=None, template=None, gid=None):
    pdp = Pdp(
        store_id=store_id,
        platform_product_id=gid or f"gid://shopify/Product/{uuid.uuid4()}",
        sku=sku,
        url=url,
        title=title,
        template_ref=template,
    )
    db.add(pdp)
    db.flush()
    return pdp


def _publish(db, store_id, pdp_id, *, content_hash=None, live=True):
    version = PdpVersion(
        store_id=store_id,
        pdp_id=pdp_id,
        content_hash=content_hash or uuid.uuid4().hex[:8].ljust(64, "0"),
        fields={"description": "evidence"},
        kind="published",
        provenance="pdpd_push",
        live_until=None if live else _NOW,
    )
    db.add(version)
    db.flush()
    return version


# --- the always-present autosave ------------------------------------------------------------------
def test_autosave_is_upserted_and_there_is_exactly_one_per_store_user(migrated_instance):
    with _session(migrated_instance.engine) as db:
        seeded = seed_connected_store(migrated_instance.engine)
        _add_pdp(db, seeded.store_id, url="https://s.example/products/a")
        _add_pdp(db, seeded.store_id, url="https://s.example/products/b")
        db.commit()

        first = setup.autosave_setup(
            db,
            store_id=seeded.store_id,
            user_id=seeded.user_id,
            rule=setup.SelectionRule("catalog"),
        )
        db.commit()
        assert first.resolved_snapshot["size"] == 2

        second = setup.autosave_setup(
            db,
            store_id=seeded.store_id,
            user_id=seeded.user_id,
            rule=setup.SelectionRule("url_pattern", "/products/a"),
        )
        db.commit()

        assert second.id == first.id, "the autosave is updated in place, never duplicated"
        assert second.selection_rule_kind == "url_pattern"
        assert second.resolved_snapshot["size"] == 1
        count = db.scalar(
            select(func.count())
            .select_from(SavedBulkAction)
            .where(
                SavedBulkAction.store_id == seeded.store_id,
                SavedBulkAction.status == "autosave",
            )
        )
        assert count == 1


def test_a_second_autosave_row_is_refused_by_the_database(migrated_instance):
    """Bypassing the service does not get you a second autosave — the index refuses it."""
    with _session(migrated_instance.engine) as db:
        seeded = seed_connected_store(migrated_instance.engine)
        setup.autosave_setup(
            db,
            store_id=seeded.store_id,
            user_id=seeded.user_id,
            rule=setup.SelectionRule("catalog"),
        )
        db.commit()
        db.add(
            SavedBulkAction(
                store_id=seeded.store_id,
                created_by=seeded.user_id,
                status="autosave",
                selection_rule_kind="catalog",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()


# --- selection rules ------------------------------------------------------------------------------
def test_url_and_title_patterns_resolve_over_the_measured_index(migrated_instance):
    with _session(migrated_instance.engine) as db:
        seeded = seed_connected_store(migrated_instance.engine)
        a = _add_pdp(
            db,
            seeded.store_id,
            url="https://s.example/collections/sale/a",
            title="Winter coat",
        )
        _add_pdp(db, seeded.store_id, url="https://s.example/products/b", title="Summer hat")
        db.commit()

        by_url = setup.resolve_selection(
            db,
            store_id=seeded.store_id,
            rule=setup.SelectionRule("url_pattern", "*/collections/sale/*"),
        )
        by_title = setup.resolve_selection(
            db, store_id=seeded.store_id, rule=setup.SelectionRule("title_pattern", "winter")
        )

        assert by_url == (a.id,)
        assert by_title == (a.id,)


def test_a_collection_rule_pdpd_cannot_measure_refuses_rather_than_returning_zero(
    migrated_instance,
):
    """An unmeasurable selection is a reason, never an empty set dressed up as a measurement."""
    with _session(migrated_instance.engine) as db:
        seeded = seed_connected_store(migrated_instance.engine)
        _add_pdp(db, seeded.store_id, url="https://s.example/products/a")
        db.commit()

        with pytest.raises(setup.SelectionRuleUnresolvable) as exc:
            setup.resolve_selection(
                db, store_id=seeded.store_id, rule=setup.SelectionRule("collection", "Sale")
            )
        assert "has not measured" in str(exc.value)


def test_a_collection_rule_resolves_when_the_platform_surfaces_membership(migrated_instance):
    with _session(migrated_instance.engine) as db:
        seeded = seed_connected_store(migrated_instance.engine)
        a = _add_pdp(db, seeded.store_id, url="https://s.example/products/a")
        _add_pdp(db, seeded.store_id, url="https://s.example/products/b")
        db.add(
            CatalogDimensions(
                store_id=seeded.store_id,
                taxonomy={"tags": [], "collections": ["Sale"], "product_types": [], "vendors": []},
            )
        )
        db.commit()

        resolved = setup.resolve_selection(
            db,
            store_id=seeded.store_id,
            rule=setup.SelectionRule("collection", "Sale"),
            collection_members=lambda value: [a.id],
        )
        assert resolved == (a.id,)


# --- promotion: the exemplar is a reference, never a copy -----------------------------------------
def test_promotion_keeps_the_autosave_and_stores_the_exemplar_as_a_reference(migrated_instance):
    with _session(migrated_instance.engine) as db:
        seeded = seed_connected_store(migrated_instance.engine)
        pdp = _add_pdp(db, seeded.store_id, url="https://s.example/products/a")
        version = _publish(db, seeded.store_id, pdp.id)
        db.commit()

        setup.autosave_setup(
            db,
            store_id=seeded.store_id,
            user_id=seeded.user_id,
            rule=setup.SelectionRule("catalog"),
            exemplar_version_id=version.id,
        )
        db.commit()
        named = setup.promote_to_named(
            db, store_id=seeded.store_id, user_id=seeded.user_id, label="Winter refresh"
        )
        db.commit()

        assert named.status == "named"
        assert named.exemplar_version_id == version.id
        # A reference, not a copy: nothing on the saved row carries the version's content.
        row = dict(
            db.execute(text("SELECT * FROM saved_bulk_action WHERE id = :i"), {"i": str(named.id)})
            .mappings()
            .one()
        )
        assert "evidence" not in repr(row), "the version's payload is never copied into the save"
        assert setup.get_autosave(db, store_id=seeded.store_id, user_id=seeded.user_id) is not None


def test_a_draft_exemplar_is_refused(migrated_instance):
    with _session(migrated_instance.engine) as db:
        seeded = seed_connected_store(migrated_instance.engine)
        pdp = _add_pdp(db, seeded.store_id)
        draft = PdpVersion(
            store_id=seeded.store_id,
            pdp_id=pdp.id,
            content_hash="d" * 64,
            fields={},
            kind="draft",
            provenance="pdpd_push",
        )
        db.add(draft)
        db.commit()

        with pytest.raises(setup.SavedActionError):
            setup.autosave_setup(
                db,
                store_id=seeded.store_id,
                user_id=seeded.user_id,
                rule=setup.SelectionRule("catalog"),
                exemplar_version_id=draft.id,
            )


def test_the_autosave_is_never_deletable(migrated_instance):
    with _session(migrated_instance.engine) as db:
        seeded = seed_connected_store(migrated_instance.engine)
        row = setup.autosave_setup(
            db,
            store_id=seeded.store_id,
            user_id=seeded.user_id,
            rule=setup.SelectionRule("catalog"),
        )
        db.commit()
        with pytest.raises(setup.SavedActionError):
            setup.delete_saved_action(db, store_id=seeded.store_id, action_id=row.id)


# --- re-resolution at run time --------------------------------------------------------------------
def test_the_rule_re_resolves_at_run_time_and_differs_from_the_snapshot(migrated_instance):
    """The catalog moved after the save; the run resolves the catalog, not the snapshot."""
    with _session(migrated_instance.engine) as db:
        seeded = seed_connected_store(migrated_instance.engine)
        keep = _add_pdp(db, seeded.store_id, url="https://s.example/products/keep")
        gone = _add_pdp(db, seeded.store_id, url="https://s.example/products/gone")
        db.commit()

        action = setup.autosave_setup(
            db,
            store_id=seeded.store_id,
            user_id=seeded.user_id,
            rule=setup.SelectionRule("url_pattern", "/products/"),
        )
        db.commit()
        assert action.resolved_snapshot["size"] == 2

        # The catalog moves: one page added, one removed.
        added = _add_pdp(db, seeded.store_id, url="https://s.example/products/new")
        db.delete(gone)
        db.commit()

        resolution = setup.resolve_at_run_time(db, store_id=seeded.store_id, action=action)

        assert resolution.changed is True
        assert set(resolution.pdp_ids) == {keep.id, added.id}
        assert resolution.added == (added.id,)
        assert resolution.removed == (gone.id,)
        assert resolution.snapshot_size == 2 and resolution.size == 2
        # The snapshot itself is untouched — it is a record of the save, not a work order.
        assert action.resolved_snapshot["size"] == 2

        # The counting summary the run report reads must agree exactly with the full resolution:
        # it is the same measurement, aggregated in SQL rather than materialized as ids.
        summary = setup.summarize_at_run_time(db, store_id=seeded.store_id, action=action)
        assert (summary.size, summary.snapshot_size) == (resolution.size, resolution.snapshot_size)
        assert (summary.added, summary.removed) == (len(resolution.added), len(resolution.removed))
        assert summary.changed is True


# --- the evidence gate ----------------------------------------------------------------------------
@pytest.fixture
def gated_run(migrated_instance):
    """A store with a run in ``pending_evidence`` and one published, live exemplar page."""
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    with _session(engine) as db:
        pdp = _add_pdp(db, seeded.store_id, url="https://s.example/products/a", template="pagefly")
        version = _publish(db, seeded.store_id, pdp.id, content_hash="a" * 64)
        action = setup.autosave_setup(
            db,
            store_id=seeded.store_id,
            user_id=seeded.user_id,
            rule=setup.SelectionRule("catalog"),
        )
        run = setup.create_run(db, store_id=seeded.store_id, action=action, user_id=seeded.user_id)
        db.commit()
        return {
            "engine": engine,
            "store_id": seeded.store_id,
            "user_id": seeded.user_id,
            "run_id": run.id,
            "pdp_id": pdp.id,
            "version_id": version.id,
        }


def test_a_run_starts_pending_evidence_and_cannot_fan_out(gated_run):
    with _session(gated_run["engine"]) as db:
        run = db.get(BulkRun, gated_run["run_id"])
        assert run.state == "pending_evidence"
        with pytest.raises(evidence.EvidenceGateError) as exc:
            evidence.assert_fan_out_allowed(db, run=run)
        assert "verified exemplar" in str(exc.value)
        with pytest.raises(evidence.EvidenceGateError):
            evidence.begin_fan_out(db, run=run)


def test_approving_the_exemplar_opens_the_gate(gated_run):
    with _session(gated_run["engine"]) as db:
        run = db.get(BulkRun, gated_run["run_id"])
        evidence.approve_evidence(
            db,
            run=run,
            exemplar_version_id=gated_run["version_id"],
            approved_by=gated_run["user_id"],
        )
        db.commit()

        assert run.state == "approved"
        assert run.verified_at is not None and run.approved_by == gated_run["user_id"]
        assert run.evidence_content_hash == "a" * 64
        status = evidence.assert_fan_out_allowed(db, run=run)
        assert status.complete and not status.stale

        evidence.begin_fan_out(db, run=run)
        db.commit()
        assert run.state == "running" and run.started_at is not None


def test_a_never_published_exemplar_is_refused(gated_run):
    with _session(gated_run["engine"]) as db:
        run = db.get(BulkRun, gated_run["run_id"])
        draft = PdpVersion(
            store_id=gated_run["store_id"],
            pdp_id=gated_run["pdp_id"],
            content_hash="d" * 64,
            fields={},
            kind="draft",
            provenance="pdpd_push",
        )
        db.add(draft)
        db.flush()
        with pytest.raises(evidence.EvidenceGateError) as exc:
            evidence.approve_evidence(
                db, run=run, exemplar_version_id=draft.id, approved_by=gated_run["user_id"]
            )
        assert "published version" in str(exc.value)
        assert run.state == "pending_evidence"


def test_a_superseded_exemplar_is_refused(gated_run):
    """Published once but no longer live is not evidence: verify the page **as it stands now**."""
    with _session(gated_run["engine"]) as db:
        run = db.get(BulkRun, gated_run["run_id"])
        superseded = _publish(
            db, gated_run["store_id"], gated_run["pdp_id"], content_hash="c" * 64, live=False
        )
        db.flush()
        assert superseded.kind == "published" and superseded.live_until is not None
        with pytest.raises(evidence.EvidenceGateError) as exc:
            evidence.approve_evidence(
                db, run=run, exemplar_version_id=superseded.id, approved_by=gated_run["user_id"]
            )
        assert "no longer live" in str(exc.value)
        assert run.state == "pending_evidence"
        assert run.exemplar_version_id is None and run.verified_at is None


def test_an_exemplar_from_another_store_is_refused(gated_run):
    other = seed_connected_store(gated_run["engine"], email="other@seed.example")
    with _session(gated_run["engine"]) as db:
        other_pdp = _add_pdp(db, other.store_id)
        other_version = _publish(db, other.store_id, other_pdp.id)
        db.commit()
        run = db.get(BulkRun, gated_run["run_id"])
        with pytest.raises(evidence.EvidenceGateError):
            evidence.approve_evidence(
                db,
                run=run,
                exemplar_version_id=other_version.id,
                approved_by=gated_run["user_id"],
            )


def test_the_database_refuses_a_run_leaving_pending_evidence_without_the_triple(gated_run):
    """The last line of defence: raw SQL that skips the service still cannot open the gate."""
    with _session(gated_run["engine"]) as db:
        with pytest.raises(DBAPIError) as exc:
            db.execute(
                text("UPDATE bulk_run SET state = 'running' WHERE id = :i"),
                {"i": str(gated_run["run_id"])},
            )
            db.commit()
        assert "ck_bulk_run_evidence_gate" in str(exc.value)
        db.rollback()

    with _session(gated_run["engine"]) as db:
        assert db.get(BulkRun, gated_run["run_id"]).state == "pending_evidence"


def test_the_database_refuses_a_partial_evidence_triple(gated_run):
    """Two of three is not evidence: approval without a verified-at timestamp is still refused."""
    with _session(gated_run["engine"]) as db:
        with pytest.raises(DBAPIError):
            db.execute(
                text(
                    "UPDATE bulk_run SET state = 'approved', exemplar_version_id = :v, "
                    "approved_by = :u WHERE id = :i"
                ),
                {
                    "v": str(gated_run["version_id"]),
                    "u": str(gated_run["user_id"]),
                    "i": str(gated_run["run_id"]),
                },
            )
            db.commit()
        db.rollback()


def test_evidence_that_has_since_changed_blocks_fan_out_until_re_verified(gated_run):
    """The exemplar page changed after verification — the gate closes again (spec 01 §12)."""
    with _session(gated_run["engine"]) as db:
        run = db.get(BulkRun, gated_run["run_id"])
        evidence.approve_evidence(
            db,
            run=run,
            exemplar_version_id=gated_run["version_id"],
            approved_by=gated_run["user_id"],
        )
        db.commit()

        # Someone publishes the page again: the verified version is no longer what is live.
        old = db.get(PdpVersion, gated_run["version_id"])
        old.live_until = _NOW
        db.flush()
        newer = _publish(db, gated_run["store_id"], gated_run["pdp_id"], content_hash="b" * 64)
        db.commit()

        status = evidence.evidence_status(db, run=run)
        assert status.stale is True
        assert status.live_version_id == newer.id
        with pytest.raises(evidence.EvidenceStale):
            evidence.assert_fan_out_allowed(db, run=run)
        with pytest.raises(evidence.EvidenceStale):
            evidence.begin_fan_out(db, run=run)
        assert db.get(BulkRun, run.id).state == "approved"


def test_stale_evidence_is_re_verifiable_and_the_run_then_fans_out(gated_run):
    """The other half of staleness: the refusal is satisfiable, so a stale run is not bricked."""
    with _session(gated_run["engine"]) as db:
        run = db.get(BulkRun, gated_run["run_id"])
        evidence.approve_evidence(
            db,
            run=run,
            exemplar_version_id=gated_run["version_id"],
            approved_by=gated_run["user_id"],
        )
        db.commit()

        old = db.get(PdpVersion, gated_run["version_id"])
        old.live_until = _NOW
        db.flush()
        newer = _publish(db, gated_run["store_id"], gated_run["pdp_id"], content_hash="b" * 64)
        db.commit()
        with pytest.raises(evidence.EvidenceStale):
            evidence.assert_fan_out_allowed(db, run=run)

        # Re-verify against what is live *now*. The triple is rewritten, not patched.
        evidence.approve_evidence(
            db, run=run, exemplar_version_id=newer.id, approved_by=gated_run["user_id"]
        )
        db.commit()
        assert run.exemplar_version_id == newer.id
        assert run.evidence_content_hash == "b" * 64

        status = evidence.assert_fan_out_allowed(db, run=run)
        assert status.complete and not status.stale
        assert status.live_version_id == newer.id

        evidence.begin_fan_out(db, run=run)
        db.commit()
        assert db.get(BulkRun, run.id).state == "running"


def test_re_verification_keeps_the_state_the_run_was_already_in(gated_run):
    """A stale ``running`` run resumes running when re-verified — it does not rewind to approved."""
    with _session(gated_run["engine"]) as db:
        run = db.get(BulkRun, gated_run["run_id"])
        evidence.approve_evidence(
            db,
            run=run,
            exemplar_version_id=gated_run["version_id"],
            approved_by=gated_run["user_id"],
        )
        evidence.begin_fan_out(db, run=run)
        db.commit()
        assert run.state == "running"

        old = db.get(PdpVersion, gated_run["version_id"])
        old.live_until = _NOW
        db.flush()
        newer = _publish(db, gated_run["store_id"], gated_run["pdp_id"], content_hash="b" * 64)
        db.commit()

        evidence.approve_evidence(
            db, run=run, exemplar_version_id=newer.id, approved_by=gated_run["user_id"]
        )
        db.commit()
        assert db.get(BulkRun, run.id).state == "running"


def test_re_verifying_evidence_that_is_not_stale_is_refused(gated_run):
    """Re-verification is not a back door for swapping the exemplar of a run past the gate."""
    with _session(gated_run["engine"]) as db:
        run = db.get(BulkRun, gated_run["run_id"])
        evidence.approve_evidence(
            db,
            run=run,
            exemplar_version_id=gated_run["version_id"],
            approved_by=gated_run["user_id"],
        )
        db.commit()

        other_pdp = _add_pdp(db, gated_run["store_id"], url="https://s.example/products/z")
        other_version = _publish(db, gated_run["store_id"], other_pdp.id, content_hash="9" * 64)
        db.commit()

        with pytest.raises(evidence.EvidenceGateError) as exc:
            evidence.approve_evidence(
                db, run=run, exemplar_version_id=other_version.id, approved_by=gated_run["user_id"]
            )
        assert "nothing to re-verify" in str(exc.value)
        db.rollback()
        assert db.get(BulkRun, run.id).exemplar_version_id == gated_run["version_id"]


def test_a_finished_run_neither_fans_out_nor_takes_evidence(gated_run):
    """``done``/``stopped_at_cap`` are outside :data:`FAN_OUT_STATES` — a stopped run stays so.

    This is the money-shaped half of the rule: in the fan-out unit a run stopped at the spend cap
    must not be restartable through :func:`begin_fan_out`, and re-verifying it must not restart it
    either. The remainder becomes a *new* saved bulk action, not a resumed run.
    """
    with _session(gated_run["engine"]) as db:
        run = db.get(BulkRun, gated_run["run_id"])
        evidence.approve_evidence(
            db,
            run=run,
            exemplar_version_id=gated_run["version_id"],
            approved_by=gated_run["user_id"],
        )
        db.commit()

        for finished in ("done", "stopped_at_cap"):
            assert finished not in evidence.FAN_OUT_STATES
            run.state = finished
            db.flush()

            # The evidence is complete and fresh — the *only* thing refusing is the state.
            status = evidence.evidence_status(db, run=run)
            assert status.complete and not status.stale
            with pytest.raises(evidence.EvidenceGateError) as exc:
                evidence.assert_fan_out_allowed(db, run=run)
            assert "does not fan out" in str(exc.value)
            with pytest.raises(evidence.EvidenceGateError):
                evidence.begin_fan_out(db, run=run)
            assert db.get(BulkRun, run.id).state == finished

            with pytest.raises(evidence.EvidenceGateError) as exc:
                evidence.approve_evidence(
                    db,
                    run=run,
                    exemplar_version_id=gated_run["version_id"],
                    approved_by=gated_run["user_id"],
                )
            assert "does not take evidence" in str(exc.value)
            assert db.get(BulkRun, run.id).state == finished


def test_buckets_cannot_be_re_derived_once_the_run_has_started(gated_run):
    """The plan of a run in flight is a record, not a draft — re-deriving would destroy it."""
    with _session(gated_run["engine"]) as db:
        store_id, exemplar_pdp = gated_run["store_id"], gated_run["pdp_id"]
        pages = [buckets.PageFacts(pdp_id=exemplar_pdp, vendor="Bosch", template_ref="pagefly")]
        for vendor in ("Denso", "Mahle"):
            pdp = _add_pdp(db, store_id, template="pagefly")
            pages.append(buckets.PageFacts(pdp_id=pdp.id, vendor=vendor, template_ref="pagefly"))
        db.commit()

        run = db.get(BulkRun, gated_run["run_id"])
        plan = buckets.derive_buckets(pages, exemplar_pdp_id=exemplar_pdp)
        first = buckets.persist_plan(db, bulk_run_id=run.id, plan=plan)
        original_ids = [r.id for r in first]

        evidence.approve_evidence(
            db,
            run=run,
            exemplar_version_id=gated_run["version_id"],
            approved_by=gated_run["user_id"],
        )
        # Still plannable while approved: nothing has touched a page yet.
        buckets.persist_plan(db, bulk_run_id=run.id, plan=plan)
        evidence.begin_fan_out(db, run=run)
        db.commit()
        assert run.state == "running"

        live_ids = [r.id for r in buckets.list_buckets(db, bulk_run_id=run.id)]
        with pytest.raises(buckets.BucketPlanLocked) as exc:
            buckets.persist_plan(db, bulk_run_id=run.id, plan=plan)
        assert "in flight" in str(exc.value)
        db.rollback()

        assert [r.id for r in buckets.list_buckets(db, bulk_run_id=run.id)] == live_ids
        assert len(original_ids) == len(live_ids)


# --- bucket persistence ---------------------------------------------------------------------------
def test_persisted_buckets_are_disjoint_non_empty_and_ordered(gated_run):
    engine = gated_run["engine"]
    with _session(engine) as db:
        store_id = gated_run["store_id"]
        exemplar_pdp = gated_run["pdp_id"]
        pages = [
            buckets.PageFacts(pdp_id=exemplar_pdp, vendor="Bosch", template_ref="pagefly"),
        ]
        for vendor, template in (
            ("Denso", "pagefly"),
            ("Denso", "pagefly"),
            ("Mahle", "shogun"),
        ):
            pdp = _add_pdp(db, store_id, template=template)
            pages.append(buckets.PageFacts(pdp_id=pdp.id, vendor=vendor, template_ref=template))
        db.commit()

        plan = buckets.derive_buckets(pages, exemplar_pdp_id=exemplar_pdp)
        rows = buckets.persist_plan(db, bulk_run_id=gated_run["run_id"], plan=plan)
        db.commit()

        assert [r.derivation_value for r in rows] == ["Bosch", "Denso", "Mahle"]
        assert [r.user_order for r in rows] == [0, 1, 2]
        assert all(r.size > 0 for r in rows)
        assert [r.uncertainty for r in rows] == [0.0, 0.0, 1.0]

        members = (
            db.execute(
                select(BulkBucketMember.pdp_id).where(
                    BulkBucketMember.bulk_run_id == gated_run["run_id"]
                )
            )
            .scalars()
            .all()
        )
        assert len(members) == len(set(members)) == 4


def test_a_page_cannot_be_planned_into_two_buckets(gated_run):
    """Disjointness is a constraint, not a convention."""
    with _session(gated_run["engine"]) as db:
        plan = buckets.BucketPlan(
            derivation="vendor",
            buckets=(buckets.DerivedBucket("vendor", "Bosch", (gated_run["pdp_id"],)),),
        )
        rows = buckets.persist_plan(db, bulk_run_id=gated_run["run_id"], plan=plan)
        db.commit()
        assert len(rows) == 1

        db.add(
            BulkBucketMember(
                bulk_run_id=gated_run["run_id"],
                bucket_id=rows[0].id,
                pdp_id=gated_run["pdp_id"],
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()


def test_an_empty_bucket_cannot_be_written(gated_run):
    with _session(gated_run["engine"]) as db:
        db.add(
            BulkBucket(
                bulk_run_id=gated_run["run_id"],
                derivation="vendor",
                derivation_value="Nobody",
                user_order=0,
                size=0,
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()


def test_reorder_is_a_permutation_and_nothing_else(gated_run):
    with _session(gated_run["engine"]) as db:
        store_id = gated_run["store_id"]
        pages = [buckets.PageFacts(pdp_id=gated_run["pdp_id"], vendor="Bosch")]
        for vendor in ("Denso", "Mahle"):
            pdp = _add_pdp(db, store_id)
            pages.append(buckets.PageFacts(pdp_id=pdp.id, vendor=vendor))
        db.commit()

        rows = buckets.persist_plan(
            db,
            bulk_run_id=gated_run["run_id"],
            plan=buckets.derive_buckets(pages, exemplar_pdp_id=gated_run["pdp_id"]),
        )
        db.commit()
        ids = [r.id for r in rows]

        reordered = buckets.reorder_buckets(
            db, bulk_run_id=gated_run["run_id"], ordering=[ids[2], ids[0], ids[1]]
        )
        db.commit()
        assert [r.id for r in reordered] == [ids[2], ids[0], ids[1]]
        assert [r.user_order for r in reordered] == [0, 1, 2]
        # Sizes and membership are untouched — the user orders, never defines.
        assert sorted(r.size for r in reordered) == [1, 1, 1]

        for bad in ([ids[0]], [ids[0], ids[1], ids[2], ids[0]], [ids[0], ids[1], uuid.uuid4()]):
            with pytest.raises(buckets.BucketOrderError):
                buckets.reorder_buckets(db, bulk_run_id=gated_run["run_id"], ordering=bad)
            db.rollback()


def test_collect_page_facts_reads_the_measured_index(gated_run):
    with _session(gated_run["engine"]) as db:
        store_id = gated_run["store_id"]
        extra = _add_pdp(
            db, store_id, sku="SKU-2", url="https://s.example/pages/x", template="shogun"
        )
        db.commit()

        facts = buckets.collect_page_facts(
            db, store_id=store_id, pdp_ids=[gated_run["pdp_id"], extra.id]
        )
        by_id = {f.pdp_id: f for f in facts}

        assert by_id[extra.id].template_ref == "shogun"
        assert by_id[extra.id].url == "https://s.example/pages/x"
        # No adapter supplied → no taxonomy invented.
        assert by_id[extra.id].tags == () and by_id[extra.id].vendor is None
