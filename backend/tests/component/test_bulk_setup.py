"""Bulk setup, the evidence gate, and bucket persistence over a real Postgres (#75).

Service-level coverage of the three rules M6 unit 1 exists to make true:

* **The setup auto-saves and there is exactly one autosave per store/user** — enforced by a partial
  unique index, so a racing second save updates the one row rather than creating a second.
* **A saved bulk action is an intention, not a work order** — the rule re-resolves at run time and
  the result differs from the save-time snapshot when the catalog moved. The exemplar is stored as
  a **reference**: the saved row holds a version id and no version content at all.
* **A run owns the scope it was approved over** — the rule and the resolved page ids are copied
  onto the run when it opens (and the autosave is frozen into its own record), so the setup
  carrying on being edited cannot move an open run's target set or fabricate a "nothing changed".
  A selection that has grown past the approval refuses fan-out until the user confirms it.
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

from pdpd.adapters.errors import AdapterError, RateBudgetExceeded
from pdpd.adapters.normalized import Capabilities, RateLimitModel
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


# --- a run owns the scope it was approved over ----------------------------------------------------
def _scoped_run(db, seeded, *, rule):
    """An open run over ``rule``, plus the autosave row it was built from."""
    action = setup.autosave_setup(db, store_id=seeded.store_id, user_id=seeded.user_id, rule=rule)
    run = setup.create_run(db, store_id=seeded.store_id, action=action, user_id=seeded.user_id)
    db.commit()
    return action, run


def test_editing_the_autosave_cannot_move_an_open_runs_approved_scope(migrated_instance):
    """The run records what was approved; the autosave is upserted on every keystroke of the setup.

    Without the run's own copy, a ``PUT /bulk/autosave`` widening the rule silently widened the
    target set of every run already open on it — past the evidence gate — *and* the run reported
    ``changed: false`` about it, because the snapshot it diffed against had been rewritten too.
    """
    with _session(migrated_instance.engine) as db:
        seeded = seed_connected_store(migrated_instance.engine)
        keep = _add_pdp(db, seeded.store_id, title="keep me", url="https://s.example/products/k")
        for index in range(3):
            _add_pdp(db, seeded.store_id, title=f"other {index}")
        db.commit()

        action, run = _scoped_run(db, seeded, rule=setup.SelectionRule("title_pattern", "keep me"))
        assert setup.approved_scope(run) == (keep.id,)

        # The setup carries on being edited — same row, a rule covering the whole catalog.
        widened = setup.autosave_setup(
            db,
            store_id=seeded.store_id,
            user_id=seeded.user_id,
            rule=setup.SelectionRule("catalog"),
        )
        db.commit()
        assert widened.id == action.id, "the autosave really was mutated in place"
        assert widened.resolved_snapshot["size"] == 4

        db.expire_all()
        run = db.get(BulkRun, run.id)
        # THE RUN'S SCOPE DID NOT MOVE.
        assert run.selection_rule_kind == "title_pattern"
        assert run.selection_rule_params == {"value": "keep me"}
        assert setup.approved_scope(run) == (keep.id,)
        assert run.saved_bulk_action_id != action.id, "a run is never opened on the mutable row"

        resolution = setup.resolve_run_scope(db, run=run)
        assert resolution.pdp_ids == (keep.id,)
        assert resolution.size == 1 and resolution.snapshot_size == 1
        assert resolution.added == () and resolution.removed == ()
        assert resolution.changed is False
        summary = setup.summarize_run_scope(db, run=run)
        assert (summary.size, summary.snapshot_size, summary.added) == (1, 1, 0)
        setup.assert_scope_confirmed(db, run=run)


def test_opening_a_run_freezes_the_autosave_into_its_own_record(migrated_instance):
    """Promotion is invisible to the user, and the frozen row is part of the record, not a save."""
    with _session(migrated_instance.engine) as db:
        seeded = seed_connected_store(migrated_instance.engine)
        _add_pdp(db, seeded.store_id, title="one")
        db.commit()

        action, run = _scoped_run(db, seeded, rule=setup.SelectionRule("title_pattern", "one"))
        frozen = db.get(SavedBulkAction, run.saved_bulk_action_id)

        assert frozen.status == setup.RUN_SNAPSHOT
        assert frozen.id != action.id
        assert frozen.selection_rule_kind == "title_pattern"
        # The setup keeps auto-saving; the frozen copy does not follow it.
        setup.autosave_setup(
            db,
            store_id=seeded.store_id,
            user_id=seeded.user_id,
            rule=setup.SelectionRule("catalog"),
        )
        db.commit()
        db.expire_all()
        assert db.get(SavedBulkAction, frozen.id).selection_rule_kind == "title_pattern"

        # It is not a saved setup: it is never listed, and it is not deletable.
        listed = setup.list_saved_actions(db, store_id=seeded.store_id)
        assert [row.status for row in listed] == [setup.AUTOSAVE]
        with pytest.raises(setup.SavedActionError) as exc:
            setup.delete_saved_action(db, store_id=seeded.store_id, action_id=frozen.id)
        assert "part of the record" in str(exc.value)


# --- the evidence gate ----------------------------------------------------------------------------
def _plan_over(db, run, pdp_ids):
    """Derive and persist a plan over ``pdp_ids`` — the step #81 makes a precondition of Start.

    A run with no ``bulk_bucket_member`` rows cannot start (``PlanMissing``), so every test that
    expects a fan-out to begin has to have planned one, exactly as a user does by clicking *derive
    buckets*. Confirming a moved scope drops the plan, so it is re-derived after that too.
    """
    plan = buckets.derive_buckets([buckets.PageFacts(pdp_id=pdp_id) for pdp_id in pdp_ids])
    return buckets.persist_plan(db, bulk_run_id=run.id, plan=plan)


@pytest.fixture
def gated_run(migrated_instance):
    """A store with a run in ``pending_evidence``, one published exemplar page, and a plan."""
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
        _plan_over(db, run, setup.approved_scope(run))
        db.commit()
        return {
            "engine": engine,
            "store_id": seeded.store_id,
            "user_id": seeded.user_id,
            "run_id": run.id,
            "pdp_id": pdp.id,
            "version_id": version.id,
        }


def test_a_selection_that_grew_past_the_approval_refuses_fan_out_until_it_is_confirmed(gated_run):
    """Approving an exemplar approves a *page*; the *set* is a second approval, and it can move."""
    with _session(gated_run["engine"]) as db:
        run = db.get(BulkRun, gated_run["run_id"])
        evidence.approve_evidence(
            db,
            run=run,
            exemplar_version_id=gated_run["version_id"],
            approved_by=gated_run["user_id"],
        )
        db.commit()
        approved_before = setup.approved_scope(run)
        assert len(approved_before) == 1

        newcomer = _add_pdp(db, gated_run["store_id"], url="https://s.example/products/new")
        db.commit()

        # The report is honest about it, and the chokepoint refuses.
        drift = setup.resolve_run_scope(db, run=run)
        assert drift.added == (newcomer.id,) and drift.removed == ()
        with pytest.raises(setup.ScopeChanged) as exc:
            setup.assert_scope_confirmed(db, run=run)
        assert "no approval for" in str(exc.value)
        with pytest.raises(setup.ScopeChanged):
            evidence.begin_fan_out(db, run=run)
        db.rollback()
        assert db.get(BulkRun, run.id).state == "approved", "the refusal did not advance the run"
        assert setup.approved_scope(db.get(BulkRun, run.id)) == approved_before

        # A confirmation the user was shown a different number for is refused too.
        run = db.get(BulkRun, run.id)
        with pytest.raises(setup.ScopeChanged) as exc:
            setup.confirm_run_scope(db, run=run, user_id=gated_run["user_id"], expected_size=99)
        assert "not the 99 you were shown" in str(exc.value)
        db.rollback()

        run = db.get(BulkRun, run.id)
        confirmed = setup.confirm_run_scope(
            db, run=run, user_id=gated_run["user_id"], expected_size=2
        )
        db.commit()
        assert confirmed.size == 2
        assert set(setup.approved_scope(run)) == {gated_run["pdp_id"], newcomer.id}
        assert run.scope_confirmed_by == gated_run["user_id"]

        # Confirming a moved scope dropped the plan derived over the old set, so the buckets are
        # re-derived before the run may start (issue #81: Start refuses a run with no plan).
        _plan_over(db, run, setup.approved_scope(run))
        evidence.begin_fan_out(db, run=run)
        db.commit()
        assert db.get(BulkRun, run.id).state == "running"


def test_pages_leaving_the_selection_are_reported_but_do_not_block(gated_run):
    """The materiality rule, stated in the negative: a *smaller* set is inside the sign-off."""
    with _session(gated_run["engine"]) as db:
        run = db.get(BulkRun, gated_run["run_id"])
        leaving = _add_pdp(db, gated_run["store_id"], url="https://s.example/products/bye")
        db.commit()
        setup.confirm_run_scope(db, run=run, user_id=gated_run["user_id"])
        evidence.approve_evidence(
            db,
            run=run,
            exemplar_version_id=gated_run["version_id"],
            approved_by=gated_run["user_id"],
        )
        db.commit()
        assert len(setup.approved_scope(run)) == 2

        db.delete(leaving)
        db.commit()

        drift = setup.resolve_run_scope(db, run=run)
        assert drift.removed == (leaving.id,) and drift.added == ()
        assert drift.changed is True, "the user is told the set shrank"
        # ...and is not blocked by it: nothing here is a page nobody approved.
        setup.assert_scope_confirmed(db, run=run)
        # The confirmation above moved the scope, which drops the plan; re-derive over what is
        # left (the departed page is gone from the selection, so it is not in the new plan).
        _plan_over(db, run, [gated_run["pdp_id"]])
        evidence.begin_fan_out(db, run=run)
        db.commit()
        assert db.get(BulkRun, run.id).state == "running"


def test_confirming_a_moved_scope_discards_the_plan_derived_over_the_old_set(gated_run):
    """A plan is a description of a page set. Confirm a different set and it stops being true."""
    with _session(gated_run["engine"]) as db:
        run = db.get(BulkRun, gated_run["run_id"])
        plan = buckets.derive_buckets(
            [buckets.PageFacts(pdp_id=gated_run["pdp_id"], vendor="Bosch")]
        )
        buckets.persist_plan(db, bulk_run_id=run.id, plan=plan)
        db.commit()
        assert buckets.list_buckets(db, bulk_run_id=run.id)

        _add_pdp(db, gated_run["store_id"], url="https://s.example/products/new")
        db.commit()
        setup.confirm_run_scope(db, run=run, user_id=gated_run["user_id"])
        db.commit()

        assert buckets.list_buckets(db, bulk_run_id=run.id) == []
        assert (
            db.execute(
                select(func.count())
                .select_from(BulkBucketMember)
                .where(BulkBucketMember.bulk_run_id == run.id)
            ).scalar_one()
            == 0
        )


def test_a_running_runs_scope_is_neither_re_confirmable_nor_demanded(gated_run):
    """A run in flight publishes the plan it locked, so a moving selection is not its problem.

    Both halves matter: re-confirming is refused (the scope is the record of work in flight), and
    pdpd must not *demand* a confirmation it would then refuse — a dead-end refusal is the defect
    the re-verification path exists to avoid on the evidence side.
    """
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

        newcomer = _add_pdp(db, gated_run["store_id"], url="https://s.example/products/late")
        db.commit()
        assert setup.resolve_run_scope(db, run=run).added == (newcomer.id,), "and it is reported"
        # ...but not as a demand: the run fans out over its locked buckets, not this resolution.
        setup.assert_scope_confirmed(db, run=run)

        with pytest.raises(setup.SavedActionError) as exc:
            setup.confirm_run_scope(db, run=run, user_id=gated_run["user_id"])
        assert "run in flight" in str(exc.value)


def test_the_database_refuses_a_run_with_no_record_of_what_was_approved(gated_run):
    """The approved scope is structural: a run without one is unrepresentable, not merely absent."""
    with _session(gated_run["engine"]) as db:
        with pytest.raises((IntegrityError, DBAPIError)):
            db.execute(
                text("UPDATE bulk_run SET approved_snapshot = '{}'::jsonb WHERE id = :id"),
                {"id": str(gated_run["run_id"])},
            )
            db.commit()
        db.rollback()
        assert setup.approved_scope(db.get(BulkRun, gated_run["run_id"]))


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


def test_re_verifying_with_a_different_page_is_refused_even_while_stale(gated_run):
    """The stale case is the one the re-verification branch actually reaches — pin page identity.

    Staleness is a real, reachable event (someone republishes the exemplar), and it is the *only*
    door into re-verification. If that door does not check the page, a user who posts the wrong
    version id swaps the run's evidence of record — the human sign-off unit 2 meters from, and the
    anchor the bucket order was derived against — onto a page nobody verified, silently.
    """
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

        # Make the evidence genuinely stale: the verified version stops being live.
        old = db.get(PdpVersion, gated_run["version_id"])
        old.live_until = _NOW
        db.flush()
        # ...and publish a completely unrelated product.
        other_pdp = _add_pdp(db, gated_run["store_id"], url="https://s.example/products/z")
        other_version = _publish(db, gated_run["store_id"], other_pdp.id, content_hash="9" * 64)
        db.commit()
        assert evidence.evidence_status(db, run=run).stale is True

        with pytest.raises(evidence.EvidenceGateError) as exc:
            evidence.approve_evidence(
                db, run=run, exemplar_version_id=other_version.id, approved_by=gated_run["user_id"]
            )
        assert "different page" in str(exc.value)
        db.rollback()

        reloaded = db.get(BulkRun, run.id)
        assert reloaded.exemplar_pdp_id == gated_run["pdp_id"], "the exemplar page never moved"
        assert reloaded.exemplar_version_id == gated_run["version_id"]
        # And the run is still blocked — the refusal did not quietly open the gate either.
        with pytest.raises(evidence.EvidenceStale):
            evidence.assert_fan_out_allowed(db, run=reloaded)

        # Re-verifying the *same* page still works: the refusal is about identity, not staleness.
        newer = _publish(db, gated_run["store_id"], gated_run["pdp_id"], content_hash="b" * 64)
        db.flush()
        evidence.approve_evidence(
            db, run=reloaded, exemplar_version_id=newer.id, approved_by=gated_run["user_id"]
        )
        db.commit()
        assert db.get(BulkRun, run.id).exemplar_version_id == newer.id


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
        # The two pages added above are outside the scope this run was opened over, so fan-out is
        # refused until they are confirmed. Confirming re-plans, so the plan is written again.
        setup.confirm_run_scope(db, run=run, user_id=gated_run["user_id"])
        buckets.persist_plan(db, bulk_run_id=run.id, plan=plan)
        first = buckets.list_buckets(db, bulk_run_id=run.id)
        original_ids = [r.id for r in first]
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


def test_buckets_cannot_be_reordered_once_the_run_has_started(gated_run):
    """``user_order`` is the fan-out work queue — a live run's queue is not reshuffleable.

    ``persist_plan`` is already locked on a run in flight; the order is the same plan through a
    different door. A bucket already ``done`` must not be able to move behind the cursor.
    """
    with _session(gated_run["engine"]) as db:
        store_id = gated_run["store_id"]
        pages = [buckets.PageFacts(pdp_id=gated_run["pdp_id"], vendor="Bosch")]
        for vendor in ("Denso", "Mahle"):
            pdp = _add_pdp(db, store_id)
            pages.append(buckets.PageFacts(pdp_id=pdp.id, vendor=vendor))
        db.commit()

        run = db.get(BulkRun, gated_run["run_id"])
        rows = buckets.persist_plan(
            db,
            bulk_run_id=run.id,
            plan=buckets.derive_buckets(pages, exemplar_pdp_id=gated_run["pdp_id"]),
        )
        ids = [r.id for r in rows]

        # Reordering is fine while the run is still plannable.
        buckets.reorder_buckets(db, bulk_run_id=run.id, ordering=[ids[1], ids[0], ids[2]])
        db.commit()
        settled = [r.id for r in buckets.list_buckets(db, bulk_run_id=run.id)]
        assert settled == [ids[1], ids[0], ids[2]]

        evidence.approve_evidence(
            db,
            run=run,
            exemplar_version_id=gated_run["version_id"],
            approved_by=gated_run["user_id"],
        )
        # The pages added above widened the selection past the approved scope; confirming drops the
        # plan derived over the old set, so it is re-derived and re-ordered before the run starts.
        setup.confirm_run_scope(db, run=run, user_id=gated_run["user_id"])
        rows = buckets.persist_plan(
            db,
            bulk_run_id=run.id,
            plan=buckets.derive_buckets(pages, exemplar_pdp_id=gated_run["pdp_id"]),
        )
        ids = [r.id for r in rows]
        buckets.reorder_buckets(db, bulk_run_id=run.id, ordering=[ids[1], ids[0], ids[2]])
        db.flush()
        settled = [r.id for r in buckets.list_buckets(db, bulk_run_id=run.id)]
        evidence.begin_fan_out(db, run=run)
        # The head of the queue has already been worked.
        first = buckets.list_buckets(db, bulk_run_id=run.id)[0]
        first.state = "done"
        first.published_count = 1
        db.commit()
        assert run.state == "running"

        with pytest.raises(buckets.BucketPlanLocked) as exc:
            buckets.reorder_buckets(db, bulk_run_id=run.id, ordering=list(reversed(settled)))
        assert "in flight" in str(exc.value)
        db.rollback()

        after = buckets.list_buckets(db, bulk_run_id=run.id)
        assert [r.id for r in after] == settled, "the work queue is unchanged"
        assert [r.user_order for r in after] == [0, 1, 2]
        assert after[0].state == "done" and after[0].published_count == 1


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


class _FakeProduct:
    def __init__(self, *, tags=(), vendor=None, product_type=None, collections=()):
        self.tags = tuple(tags)
        self.vendor = vendor
        self.product_type = product_type
        self.collections = tuple(collections)


class _FakeAdapter:
    """Reads the recorded taxonomy, or raises whatever the test told it to for a given product.

    Declares ``surfaces_collection_membership=False`` by default: the taxonomy/failure tests
    exercise the tags/vendor path and the read-failure semantics, not collection membership, so the
    double stays on the "platform does not surface collections" branch of ``collect_page_facts``
    (#80) — the honest declaration for a double that carries no membership. A test that *does*
    exercise the membership read (or the override precedence over it) constructs the double with
    ``surfaces_collections=True`` so the capability matches the taxonomy it actually carries.
    """

    def __init__(self, products, raises=None, *, surfaces_collections=False):
        self._products = products
        self._raises = raises or {}
        self._surfaces_collections = surfaces_collections
        self.calls = []

    def read_product(self, platform_product_id):
        self.calls.append(platform_product_id)
        if platform_product_id in self._raises:
            raise self._raises[platform_product_id]
        return self._products[platform_product_id]

    def capabilities(self):
        return Capabilities(
            platform="fake",
            api_version="v1",
            kpi_set=frozenset(),
            metafield_semantics="none",
            native_addresses=frozenset(),
            rate_limit_model=RateLimitModel.UNKNOWN,
            supports_proof_query=False,
            supports_theme_css_read=False,
            write_scopes=(),
            media_append_only=True,
            surfaces_collection_membership=self._surfaces_collections,
        )


def test_a_deleted_product_contributes_no_taxonomy_and_disqualifies_its_dimension(gated_run):
    """``KeyError`` — the platform no longer has the product — is absence, never an invented value.

    And absence is not free: a dimension is usable only with full coverage, so the page the
    platform would not serve takes ``vendor`` out of the running rather than quietly bucketing on
    a guess.
    """
    with _session(gated_run["engine"]) as db:
        store_id = gated_run["store_id"]
        here = _add_pdp(db, store_id, gid="gid://shopify/Product/HERE", template="pagefly")
        gone = _add_pdp(db, store_id, gid="gid://shopify/Product/GONE", template="pagefly")
        db.commit()

        adapter = _FakeAdapter(
            {"gid://shopify/Product/HERE": _FakeProduct(vendor="Bosch", tags=("brakes",))},
            raises={"gid://shopify/Product/GONE": KeyError("gid://shopify/Product/GONE")},
        )
        facts = buckets.collect_page_facts(
            db, store_id=store_id, pdp_ids=[here.id, gone.id], adapter=adapter
        )
        by_id = {f.pdp_id: f for f in facts}

        assert by_id[here.id].vendor == "Bosch" and by_id[here.id].tags == ("brakes",)
        assert by_id[gone.id].vendor is None and by_id[gone.id].tags == ()

        plan = buckets.derive_buckets(facts, exemplar_pdp_id=here.id)
        assert plan.derivation not in ("vendor", "tag"), (
            "a dimension one page could not be measured on is not usable"
        )
        assert plan.derivation == "size_fallback" and plan.announced is True
        assert sum(b.size for b in plan.buckets) == 2, "the partition still covers every page"


@pytest.mark.parametrize(
    "boom",
    [
        RateBudgetExceeded("the store's read budget for this window is spent"),
        AdapterError("the platform hung up"),
    ],
    ids=["rate-budget", "transport"],
)
def test_a_throttled_or_broken_read_propagates_rather_than_bucketing_blind(gated_run, boom):
    """A throttled read is a reason to slow down, not a reason to bucket on partial taxonomy.

    Swallowing this is the regression that matters: the derivation would silently proceed on the
    products that happened to answer, and pdpd would bucket a catalog it did not measure.
    """
    with _session(gated_run["engine"]) as db:
        store_id = gated_run["store_id"]
        first = _add_pdp(db, store_id, gid="gid://shopify/Product/AAA")
        second = _add_pdp(db, store_id, gid="gid://shopify/Product/BBB")
        db.commit()

        adapter = _FakeAdapter(
            {"gid://shopify/Product/AAA": _FakeProduct(vendor="Bosch")},
            raises={"gid://shopify/Product/BBB": boom},
        )
        with pytest.raises(type(boom)):
            buckets.collect_page_facts(
                db, store_id=store_id, pdp_ids=[first.id, second.id], adapter=adapter
            )


def test_an_explicit_membership_map_wins_over_the_adapter_read_for_the_pages_it_names(gated_run):
    """``collections_by_pdp`` overrides the adapter read *per page* — the map wins for the pages it
    names, and the adapter's per-product read still supplies membership for the pages it does not.

    This pins the override precedence advertised on ``collect_page_facts`` (#80): a caller that has
    already resolved membership can hand it in, and it takes precedence over the live read for
    exactly those pages — without suppressing the read for the rest.

    **Counterfactual:** drop the override branch (force ``product_collections``) and the overridden
    page falls back to its adapter membership, so the first assertion fails.
    """
    with _session(gated_run["engine"]) as db:
        store_id = gated_run["store_id"]
        overridden = _add_pdp(db, store_id, gid="gid://shopify/Product/OVR", template="pagefly")
        from_adapter = _add_pdp(db, store_id, gid="gid://shopify/Product/ADP", template="pagefly")
        db.commit()

        adapter = _FakeAdapter(
            {
                "gid://shopify/Product/OVR": _FakeProduct(collections=("Adapter-Only",)),
                "gid://shopify/Product/ADP": _FakeProduct(collections=("Electrical", "Sale")),
            },
            surfaces_collections=True,
        )
        facts = buckets.collect_page_facts(
            db,
            store_id=store_id,
            pdp_ids=[overridden.id, from_adapter.id],
            adapter=adapter,
            collections_by_pdp={overridden.id: ("Manual-Override",)},
        )
        by_id = {f.pdp_id: f for f in facts}

        # The map wins for the page it names — not the adapter's "Adapter-Only".
        assert by_id[overridden.id].collections == ("Manual-Override",)
        # The page the map does not name still gets its live adapter membership.
        assert by_id[from_adapter.id].collections == ("Electrical", "Sale")
