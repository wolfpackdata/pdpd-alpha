"""Component: the staged rollout engine (spec 01 §12.6-12.9, issue #76).

The milestone's riskiest assumption is tested here, against a real cluster and the mock platform:
a bulk run publishes **bucket by bucket**, stops between buckets for the user's look, and — killed
anywhere — resumes without publishing or billing any page twice.

Every test names its counterfactual: the change that makes it fail. The load-bearing pair are
:func:`test_a_killed_run_resumes_without_double_publishing_or_double_billing` (the exactly-once
money property) and :func:`test_a_run_publishes_one_bucket_then_stops` (the staged part of "staged
rollout" — without the stop, a run is just a fan-out).
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

import pytest
from seed import seed_connected_store
from sqlalchemy import func, select

from pdpd.adapters.errors import AdapterError
from pdpd.adapters.normalized import MappedFieldWrite, PdpField
from pdpd.adapters.rate_budget import FixedRateBudget, UnlimitedRateBudget
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.app.routers import bulk as bulk_router
from pdpd.catalog.scan import normalize_template_signal
from pdpd.db.models.bulk import BulkBucket, BulkPageOutcome, BulkRun
from pdpd.db.models.catalog import CssTemplate, FieldMapping, Pdp
from pdpd.db.models.identity import StoreConnection
from pdpd.db.models.jobs import Job
from pdpd.db.models.usage import UsageEvent
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.stores import bulk_buckets as buckets_service
from pdpd.stores import bulk_evidence as evidence_service
from pdpd.stores import bulk_pipeline as pipeline
from pdpd.stores import bulk_progress as progress_service
from pdpd.stores import bulk_setup as setup_service
from pdpd.workers import bulk_publish
from pdpd.workers import queue as queue_service
from pdpd.workers.runtime import Worker

pytestmark = pytest.mark.component

#: Fixture products on the store's **default** template — the set a run publishes to.
_DEFAULT_TEMPLATE_GIDS = (
    "gid://shopify/Product/1001",
    "gid://shopify/Product/1003",
    "gid://shopify/Product/1005",
    "gid://shopify/Product/1007",
)
#: A fixture product on the *pagefly* template — the CSS-consistency mismatch case.
_OTHER_TEMPLATE_GID = "gid://shopify/Product/1002"
#: The page the human edited, published and verified by hand: the run's evidence. It is in the
#: run's approved scope (it must be), and by default it is **not** in the plan — the run has no
#: work to do on a page that already carries the approved copy.
_EXEMPLAR_GID = "gid://shopify/Product/1009"

_CSS = ".product__description{color:#111}.pdp-note{font-size:14px}"


def _body(name: str) -> str:
    """A page body shaped like every other page's — the shape the evidence page shares."""
    return (
        f"<p>The original copy for {name}, written by the merchant.</p>"
        "<ul><li>Fits most models</li><li>Two year warranty</li></ul>"
        "<p>Ships the same working day when ordered before noon.</p>"
    )


@dataclass
class RolloutFixture:
    store_id: uuid.UUID
    user_id: uuid.UUID
    run_id: uuid.UUID
    #: gid → (pdp_id, the body live when the run starts)
    pages: dict[str, tuple[uuid.UUID, str]]
    bucket_ids: list[uuid.UUID]
    exemplar_gid: str


def _seed_rollout(
    migrated_instance,
    adapter: MockShopifyAdapter,
    *,
    buckets: tuple[tuple[str, ...], ...],
    bodies: dict[str, str] | None = None,
    exemplar_gid: str = _EXEMPLAR_GID,
    extra_gids: tuple[str, ...] = (),
) -> RolloutFixture:
    """Seed a store, its pages, a hand-verified evidence page and a persisted bucket plan.

    ``buckets`` names the gids of each bucket in the user's order. ``exemplar_gid`` is the
    **evidence page**: it carries a baseline version and a published version (the approved
    before → after) and the run is approved against it through the real evidence gate. It is a
    page of the catalog — and therefore of the run's approved scope — whether or not a bucket
    holds it.
    """
    engine = migrated_instance.engine
    blobs = migrated_instance.seams.blobs
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)
    gids = [gid for bucket in buckets for gid in bucket]
    # Seeded before the run is opened, so they are inside the scope the human approved — and
    # deliberately left out of every bucket, so they are not in the plan.
    gids.extend(gid for gid in (*extra_gids, exemplar_gid) if gid not in gids)
    bodies = dict(bodies or {})
    t0 = dt.datetime.now(dt.UTC) - dt.timedelta(days=2)
    t1 = dt.datetime.now(dt.UTC) - dt.timedelta(days=1)

    pages: dict[str, tuple[uuid.UUID, str]] = {}
    with build_sessionmaker(engine)() as db:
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
        # The store's loaded stylesheet — without one the CSS-consistency check is unmeasurable
        # and every page would (correctly) be an error rather than a publish.
        db.add(
            CssTemplate(
                store_id=seeded.store_id,
                source="api",
                content_hash=blobs.put(_CSS.encode("utf-8")),
                variant_signature="fixture-variant",
            )
        )

        exemplar_pdp_id: uuid.UUID | None = None
        exemplar_version_id: uuid.UUID | None = None
        for gid in gids:
            product = adapter.read_product(gid)
            body = bodies.get(gid, _body(product.identifiers.title))
            adapter.write_fields(
                gid,
                (
                    MappedFieldWrite(
                        field=PdpField.DESCRIPTION,
                        platform_address="descriptionHtml",
                        value=body,
                    ),
                ),
            )
            pdp = Pdp(
                store_id=seeded.store_id,
                platform_product_id=gid,
                url=product.identifiers.url,
                title=product.identifiers.title,
                sku=product.identifiers.sku,
                template_ref=normalize_template_signal(product.template_signal),
            )
            db.add(pdp)
            db.flush()

            if gid == exemplar_gid:
                # The evidence page: a "before" the merchant edited, and the published "after" a
                # human took to the live site and verified. That pair is the run's whole
                # instruction, so it is seeded as the real thing rather than faked.
                before = body
                after = body + "<p>Free returns for thirty days, no questions asked.</p>"
                db.add(
                    PdpVersion(
                        store_id=seeded.store_id,
                        pdp_id=pdp.id,
                        content_hash=content_hash({"description": before}),
                        fields={"description": before},
                        kind="baseline",
                        provenance="pdpd_push",
                        live_from=t0,
                        live_until=t1,
                    )
                )
                published = PdpVersion(
                    store_id=seeded.store_id,
                    pdp_id=pdp.id,
                    content_hash=content_hash({"description": after}),
                    fields={"description": after},
                    kind="published",
                    provenance="pdpd_push",
                    live_from=t1,
                    created_by=seeded.user_id,
                )
                db.add(published)
                db.flush()
                adapter.write_fields(
                    gid,
                    (
                        MappedFieldWrite(
                            field=PdpField.DESCRIPTION,
                            platform_address="descriptionHtml",
                            value=after,
                        ),
                    ),
                )
                body = after
                exemplar_pdp_id, exemplar_version_id = pdp.id, published.id
            else:
                db.add(
                    PdpVersion(
                        store_id=seeded.store_id,
                        pdp_id=pdp.id,
                        content_hash=content_hash({"description": body}),
                        fields={"description": body},
                        kind="baseline",
                        provenance="pdpd_push",
                        live_from=t0,
                    )
                )
            pages[gid] = (pdp.id, body)
        db.commit()

        # The run, through the real setup + evidence services.
        action = setup_service.autosave_setup(
            db,
            store_id=seeded.store_id,
            user_id=seeded.user_id,
            rule=setup_service.SelectionRule(kind=setup_service.CATALOG),
        )
        run = setup_service.create_run(
            db, store_id=seeded.store_id, action=action, user_id=seeded.user_id
        )
        evidence_service.approve_evidence(
            db,
            run=run,
            exemplar_version_id=exemplar_version_id,
            approved_by=seeded.user_id,
        )
        assert run.exemplar_pdp_id == exemplar_pdp_id

        # The bucket plan, in the user's order. Persisted through the real service, so the run
        # walks exactly the rows a derivation would have written.
        plan = buckets_service.BucketPlan(
            derivation="template",
            buckets=tuple(
                buckets_service.DerivedBucket(
                    derivation="template",
                    value=f"bucket-{index + 1}",
                    pdp_ids=tuple(pages[gid][0] for gid in bucket),
                )
                for index, bucket in enumerate(buckets)
            ),
        )
        rows = buckets_service.persist_plan(db, bulk_run_id=run.id, plan=plan)
        bucket_ids = [row.id for row in rows]
        db.commit()
        run_id = run.id

    return RolloutFixture(
        store_id=seeded.store_id,
        user_id=seeded.user_id,
        run_id=run_id,
        pages=pages,
        bucket_ids=bucket_ids,
        exemplar_gid=exemplar_gid,
    )


def _worker(migrated_instance, adapter, *, budget=None, lease_seconds=300) -> Worker:
    """A worker over this instance, driving the given mock adapter.

    With a ``budget`` the worker builds a *fresh* adapter per claim over the same transport — the
    production shape, where each claim gets its own per-store budget and the storefront state is
    the platform's, not the adapter object's.
    """
    if budget is None:
        factory = lambda platform, b: adapter  # noqa: E731 - one-line test double
    else:
        factory = lambda platform, b: type(adapter)(b, transport=adapter.transport)  # noqa: E731
    return Worker(
        migrated_instance.engine,
        seams=migrated_instance.seams,
        adapter_factory=factory,
        budget_factory=(budget or UnlimitedRateBudget),
        lease_seconds=lease_seconds,
    )


def _start(engine, fx: RolloutFixture) -> uuid.UUID:
    """Take the run through the gates and queue its first bucket — the Start click's service."""
    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, fx.run_id)
        job = progress_service.start_fan_out(db, run=run, user_id=fx.user_id)
        db.commit()
        return job.id


def _continue(engine, fx: RolloutFixture) -> uuid.UUID:
    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, fx.run_id)
        job = progress_service.continue_run(db, run=run, user_id=fx.user_id)
        db.commit()
        return job.id


def _run_state(engine, fx: RolloutFixture) -> str:
    with build_sessionmaker(engine)() as db:
        return db.get(BulkRun, fx.run_id).state


def _outcomes(engine, fx: RolloutFixture) -> dict[uuid.UUID, BulkPageOutcome]:
    with build_sessionmaker(engine)() as db:
        rows = db.scalars(
            select(BulkPageOutcome).where(BulkPageOutcome.bulk_run_id == fx.run_id)
        ).all()
        for row in rows:
            db.expunge(row)
        return {row.pdp_id: row for row in rows}


def _run_versions(engine, fx: RolloutFixture, pdp_id: uuid.UUID) -> list[PdpVersion]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(PdpVersion).where(
                    PdpVersion.pdp_id == pdp_id, PdpVersion.bulk_run_id == fx.run_id
                )
            )
        )


def _publish_meters(engine, fx: RolloutFixture) -> int:
    with build_sessionmaker(engine)() as db:
        return db.scalar(
            select(func.count())
            .select_from(UsageEvent)
            .where(UsageEvent.store_id == fx.store_id, UsageEvent.kind == "publish")
        )


def _job(engine, job_id: uuid.UUID) -> Job:
    with build_sessionmaker(engine)() as db:
        job = db.get(Job, job_id)
        db.expunge(job)
        return job


# --- the staged part of "staged rollout" ---------------------------------------------------------
def test_a_run_publishes_one_bucket_then_stops(migrated_instance):
    """One claim = one bucket, then ``paused_between_buckets`` — the user's look is structural.

    **Counterfactual:** let :func:`run_bulk_publish` loop over every bucket instead of returning
    after one, and this fails on the run state, on bucket two's state, and on bucket two's pages
    having no outcome rows — which is exactly the "fan-out with no human in it" the stop exists to
    prevent.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=(_DEFAULT_TEMPLATE_GIDS[:2], _DEFAULT_TEMPLATE_GIDS[2:4]),
    )
    job_id = _start(engine, fx)

    assert _worker(migrated_instance, adapter).run_once() is True

    assert _run_state(engine, fx) == "paused_between_buckets"
    job = _job(engine, job_id)
    assert job.state == "succeeded", job.progress
    assert job.progress["totals"]["published"] == 2

    outcomes = _outcomes(engine, fx)
    first_bucket_pages = {fx.pages[gid][0] for gid in _DEFAULT_TEMPLATE_GIDS[:2]}
    second_bucket_pages = {fx.pages[gid][0] for gid in _DEFAULT_TEMPLATE_GIDS[2:4]}
    assert set(outcomes) == first_bucket_pages
    assert all(o.outcome == "published" for o in outcomes.values())
    # The second bucket is untouched — not merely unrecorded: its live pages still read as before.
    assert not (set(outcomes) & second_bucket_pages)
    for gid in _DEFAULT_TEMPLATE_GIDS[2:4]:
        assert adapter.read_product(gid).description_html == fx.pages[gid][1]

    with build_sessionmaker(engine)() as db:
        states = {
            b.user_order: b.state
            for b in db.scalars(select(BulkBucket).where(BulkBucket.bulk_run_id == fx.run_id))
        }
    assert states == {0: "done", 1: "pending"}

    # …and continuing finishes the run.
    _continue(engine, fx)
    assert _worker(migrated_instance, adapter).run_once() is True
    assert _run_state(engine, fx) == "done"
    assert len(_outcomes(engine, fx)) == 4
    assert _publish_meters(engine, fx) == 4


def test_stop_between_buckets_keeps_the_plan_and_the_ledger(migrated_instance):
    """Stop is a transition, never data loss: the plan, the order and the outcomes all survive.

    **Counterfactual:** have :func:`stop_run` delete the unreached buckets (or their members) and
    this fails — the record would stop saying which approved pages the run never got to.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=(_DEFAULT_TEMPLATE_GIDS[:2], _DEFAULT_TEMPLATE_GIDS[2:4]),
    )
    _start(engine, fx)
    _worker(migrated_instance, adapter).run_once()

    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, fx.run_id)
        progress_service.stop_run(db, run=run)
        db.commit()

    assert _run_state(engine, fx) == "done"
    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, fx.run_id)
        assert run.totals["published"] == 2
        assert run.totals["planned"] == 4
        assert run.totals["stopped_by_user"] is True
        planned = setup_service.planned_scope(db, run=run)
        assert len(planned) == 4, "a stopped run lost part of the plan a human approved"
    # The pages it never reached have no outcome row — the honest record of "not done".
    assert len(_outcomes(engine, fx)) == 2


@pytest.mark.parametrize(
    "stop_at",
    [0, 2],
    ids=["stop-inside-the-bucket", "stop-on-the-bucket's-last-page"],
)
def test_a_stop_pressed_mid_bucket_stops_the_run_and_survives_the_worker(
    migrated_instance, stop_at
):
    """Stop while a bucket is *running*: nothing more publishes, and the stop is not overwritten.

    ``POST …/stop`` is reachable on a ``running`` run, and a bucket is not small — so a stop the
    worker only notices at the bucket boundary is an unbounded number of live-store writes and
    credit events after the merchant said stop. The Stop here commits from a second session in the
    middle of a page (after its platform write, before its version commit), exactly as a click
    during a run does — once on the bucket's **first** page, which the per-page re-read must catch,
    and once on its **last**, which only the guarded terminal write can catch.

    **Counterfactual:** drop the per-page re-read of ``run.state`` and the first case fails (the
    rest of the bucket publishes and bills after the stop); make the ``paused_between_buckets``
    write unconditional again and the second fails three ways — the run comes back
    ``paused_between_buckets``, which is continuable though a human ended it, and
    ``stopped_by_user`` / ``planned`` are erased from ``run.totals``. Drop
    ``_reconcile_stopped_totals`` and it fails a fourth way: the run's permanent record keeps the
    counts taken at the instant of the stop — which is *inside* the page still in flight, before
    its outcome row and its meter event — so the row durably states fewer published pages than
    pdpd billed for, at both stop positions.
    """
    engine = migrated_instance.engine

    class _StopMidPageAdapter(MockShopifyAdapter):
        """Presses Stop from another session while one page is in flight."""

        armed = False
        stop_url = ""

        def read_public_page(self, url):  # type: ignore[override]
            result = super().read_public_page(url)
            if type(self).armed and url == type(self).stop_url:
                type(self).armed = False
                with build_sessionmaker(engine)() as db:
                    progress_service.stop_run(db, run=db.get(BulkRun, fx.run_id))
                    db.commit()
            return result

    adapter = _StopMidPageAdapter()
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=(_DEFAULT_TEMPLATE_GIDS[:3], _DEFAULT_TEMPLATE_GIDS[3:4]),
    )
    job_id = _start(engine, fx)

    # The bucket is walked in pdp-id order, so the page to stop inside is resolved from that order
    # rather than from the gid order the fixture happens to seed in.
    with build_sessionmaker(engine)() as db:
        walk_order = list(
            db.execute(
                select(Pdp.id, Pdp.url)
                .where(Pdp.id.in_([fx.pages[gid][0] for gid in _DEFAULT_TEMPLATE_GIDS[:3]]))
                .order_by(Pdp.id)
            )
        )
    stopped_in, _stop_url = walk_order[stop_at]
    _StopMidPageAdapter.stop_url = _stop_url
    _StopMidPageAdapter.armed = True
    #: The pages the run had already started when the stop landed — that page and the ones before
    #: it. Nothing after them may exist anywhere.
    expected = {pdp_id for pdp_id, _url in walk_order[: stop_at + 1]}

    _worker(migrated_instance, adapter).run_once()

    # 1. The user's transition stands — the worker did not put an ended run back in flight.
    assert _run_state(engine, fx) == "done"
    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, fx.run_id)
        assert run.totals["stopped_by_user"] is True, "the worker erased the record of the stop"
        assert run.totals["planned"] == 4
        # …over an intact plan: stop is a transition, never data loss.
        assert len(setup_service.planned_scope(db, run=run)) == 4
        # The report is still counted from the ledger, so it says what the run really did.
        assert progress_service.run_progress(db, run=run).totals["published"] == len(expected)

    # 2. The stop stopped the publishing, inside the bucket: only the pages already in flight
    #    landed, and the bucket that was never reached was never touched.
    outcomes = _outcomes(engine, fx)
    assert set(outcomes) == expected, "pages were published after the user stopped the run"
    assert _publish_meters(engine, fx) == len(expected), (
        "pages were billed after the user stopped the run"
    )

    # 2b. The run row is the run's permanent record, and it agrees with the ledger and the meter.
    #     Nothing but this rewrites it after the stop — the guarded terminal write refuses on a
    #     stopped run — so a snapshot short by the in-flight page would be short forever.
    published_rows = sum(1 for o in outcomes.values() if o.outcome == "published")
    with build_sessionmaker(engine)() as db:
        stored = db.get(BulkRun, fx.run_id).totals
    assert stored["published"] == published_rows, (
        "the stopped run's own record under-counts the pages it published"
    )
    assert stored["published"] == _publish_meters(engine, fx), (
        "the stopped run's own record disagrees with what the meter billed"
    )
    assert stored["pages"] == len(outcomes)
    # …and reconciling the counts left the facts only the stop knows exactly as it wrote them.
    assert stored["stopped_by_user"] is True
    assert stored["planned"] == 4

    for gid in _DEFAULT_TEMPLATE_GIDS:
        pdp_id = fx.pages[gid][0]
        if pdp_id in expected:
            continue
        assert _run_versions(engine, fx, pdp_id) == []
        assert adapter.read_product(gid).description_html == fx.pages[gid][1]

    # 3. The claim itself is not an error: there was simply nothing more to do.
    assert _job(engine, job_id).state == "succeeded"


def test_a_stop_on_the_last_page_survives_the_runs_own_finish(migrated_instance):
    """The finishing write is guarded too: a run that ends ``done`` keeps *whose* done it was.

    When the stop lands on the last page of the last bucket, both the user's ``stop_run`` and the
    worker's ``_finish_run`` want to write ``done`` — but only one of them writes ``planned`` and
    ``stopped_by_user``, and that record is the only durable trace that a human ended this run.

    **Counterfactual:** assign ``run.totals`` unconditionally in ``_finish_run`` and this fails:
    the state still reads ``done``, so nothing looks wrong, while the record now says the run ran
    to its end by itself. Drop ``_reconcile_stopped_totals`` from the refused branch instead and it
    fails the other way — the stop's snapshot survives, and it counts one page fewer than the run
    published and billed.
    """
    engine = migrated_instance.engine

    class _StopOnLastPageAdapter(MockShopifyAdapter):
        armed = False
        stop_url = ""

        def read_public_page(self, url):  # type: ignore[override]
            result = super().read_public_page(url)
            if type(self).armed and url == type(self).stop_url:
                type(self).armed = False
                with build_sessionmaker(engine)() as db:
                    progress_service.stop_run(db, run=db.get(BulkRun, fx.run_id))
                    db.commit()
            return result

    adapter = _StopOnLastPageAdapter()
    fx = _seed_rollout(migrated_instance, adapter, buckets=(_DEFAULT_TEMPLATE_GIDS[:2],))
    _start(engine, fx)
    with build_sessionmaker(engine)() as db:
        urls = list(
            db.scalars(
                select(Pdp.url)
                .where(Pdp.id.in_([fx.pages[gid][0] for gid in _DEFAULT_TEMPLATE_GIDS[:2]]))
                .order_by(Pdp.id)
            )
        )
    _StopOnLastPageAdapter.stop_url = urls[-1]
    _StopOnLastPageAdapter.armed = True

    _worker(migrated_instance, adapter).run_once()

    assert _run_state(engine, fx) == "done"
    with build_sessionmaker(engine)() as db:
        totals = db.get(BulkRun, fx.run_id).totals
    assert totals["stopped_by_user"] is True, "the finishing write erased the record of the stop"
    assert totals["planned"] == 2
    outcomes = _outcomes(engine, fx)
    assert len(outcomes) == 2
    assert _publish_meters(engine, fx) == 2
    # The stop landed inside the last page, so its snapshot was taken before that page's outcome
    # row and meter event existed. The record kept is the user's — but its counts are the ledger's.
    assert totals["published"] == sum(1 for o in outcomes.values() if o.outcome == "published") == 2
    assert totals["pages"] == 2

    # AND THE RUN REPORT CARRIES IT, because the surface cannot work it out (issue #78, B-3).
    #
    # This exact run is the one that falsifies the guess a client reaches for — "finished, with
    # pages left over". The stop landed on the last page of the last bucket, so every bucket is
    # settled and `remaining` is 0 everywhere: a run the merchant stopped looks, to that inference,
    # exactly like a clean finish, and the sentence they most need ("everything published before
    # you stopped is live and charged for") never appears. So the report states the measured fact.
    #
    # **Counterfactual:** drop `stopped_by_user` from `RunOut` (or compute it from the counts) and
    # the last assertion fails, while the two above it show why no client can recover it.
    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, fx.run_id)
        report = progress_service.run_progress(db, run=run)
        out = bulk_router._run_out(db, run)
    assert out.state == "done"
    assert [b.remaining for b in report.buckets] == [0], (
        "this test no longer produces the settled-everywhere run the inference gets wrong"
    )
    assert out.stopped_by_user is True


# --- the money property --------------------------------------------------------------------------
def test_a_killed_run_resumes_without_double_publishing_or_double_billing(migrated_instance):
    """Kill the worker mid-bucket, re-drive it, and count: one version and one credit per page.

    The kill is a *crash* — an unexpected exception from the platform read-back, which is not a
    handled outcome — so the claim dies with pages committed and the job still ``running``. The
    lease is zero in this worker, so the next tick reclaims it exactly as a restarted worker would.

    **Counterfactual:** stop consulting ``bulk_page_outcome`` before touching a page (drop the
    ``settled`` filter in ``_next_bucket``) and this fails: the already-published pages are
    published a second time, and the publish-meter count goes to 6 for 4 pages. That is the double
    bill this whole unit exists to make impossible.
    """
    engine = migrated_instance.engine

    class _CrashOnceAdapter(MockShopifyAdapter):
        """Dies on one page's read-back — a worker killed mid-bucket, reproducibly."""

        armed = False
        crash_url = ""

        def read_public_page(self, url):  # type: ignore[override]
            if type(self).armed and url == type(self).crash_url:
                type(self).armed = False
                raise RuntimeError("worker killed mid-page")
            return super().read_public_page(url)

    adapter = _CrashOnceAdapter()
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=(_DEFAULT_TEMPLATE_GIDS[:3],),
    )
    _start(engine, fx)

    # Crash on the third page of the bucket (ordered by pdp id, so resolve it from the plan).
    with build_sessionmaker(engine)() as db:
        member_ids = list(
            db.scalars(
                select(Pdp.url)
                .join(BulkBucket, BulkBucket.bulk_run_id == fx.run_id)
                .where(Pdp.id.in_([fx.pages[gid][0] for gid in _DEFAULT_TEMPLATE_GIDS[:3]]))
                .order_by(Pdp.id)
            )
        )
    _CrashOnceAdapter.crash_url = member_ids[-1]
    _CrashOnceAdapter.armed = True

    # A lease cutoff just ahead of now: the claim is unambiguously expired, which is what a
    # restarted worker sees after the dead one's lease runs out.
    worker = _worker(migrated_instance, adapter, lease_seconds=-1)
    worker.run_once()  # dies part-way through the bucket
    partial = _outcomes(engine, fx)
    assert 0 < len(partial) < 3, "the kill did not land mid-bucket"

    worker.run_once()  # a restarted worker reclaims the job and finishes

    outcomes = _outcomes(engine, fx)
    assert len(outcomes) == 3
    assert all(o.outcome == "published" for o in outcomes.values())
    for gid in _DEFAULT_TEMPLATE_GIDS[:3]:
        pdp_id = fx.pages[gid][0]
        assert len(_run_versions(engine, fx, pdp_id)) == 1, f"{gid} was published twice"
    assert _publish_meters(engine, fx) == 3
    assert _run_state(engine, fx) == "done"


def test_a_page_is_metered_exactly_once_and_only_when_it_published(migrated_instance):
    """One credit event per *successfully published* page — never zero, never two.

    The run below publishes two pages and flags a third, so the meter must read 2: a flagged page
    bills nothing (spec 01 §12.7).

    **Counterfactual:** meter per *page walked* rather than per committed version (e.g. record the
    usage event in the worker loop instead of inside ``publish_pdp``'s commit) and this fails on
    the third page, which never published.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    flagged_gid = _DEFAULT_TEMPLATE_GIDS[2]
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=(_DEFAULT_TEMPLATE_GIDS[:3],),
        bodies={flagged_gid: "<p>Stub.</p>"},
    )
    _start(engine, fx)
    _worker(migrated_instance, adapter).run_once()

    outcomes = _outcomes(engine, fx)
    assert outcomes[fx.pages[flagged_gid][0]].outcome == "flagged_skipped"
    published = [p for p, o in outcomes.items() if o.outcome == "published"]
    assert len(published) == 2
    assert _publish_meters(engine, fx) == 2


# --- the per-page gates --------------------------------------------------------------------------
def test_a_wildly_different_page_is_flagged_and_left_alone(migrated_instance):
    """Flag-and-skip into the review bucket — and the live page is *untouched*, not merely noted.

    **Counterfactual:** delete the divergence check from :func:`publish_page` and this fails: the
    page is published, its live body changes, and a page nobody's evidence describes has been
    rewritten at scale.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    odd_gid = _DEFAULT_TEMPLATE_GIDS[1]
    odd_body = "<table><tr><td>SKU</td><td>X</td></tr></table>"
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=(_DEFAULT_TEMPLATE_GIDS[:2],),
        bodies={odd_gid: odd_body},
    )
    _start(engine, fx)
    _worker(migrated_instance, adapter).run_once()

    outcome = _outcomes(engine, fx)[fx.pages[odd_gid][0]]
    assert outcome.outcome == "flagged_skipped"
    assert "review bucket" in outcome.detail
    assert outcome.version_id is None
    assert outcome.judge_tier is None, "a page pdpd never judged must not claim a judge tier"
    assert adapter.read_product(odd_gid).description_html == odd_body
    assert _run_versions(engine, fx, fx.pages[odd_gid][0]) == []


def test_a_page_on_another_template_is_bucketed_as_a_css_mismatch(migrated_instance):
    """A page rendering through a template the evidence did not is bucketed, not forced.

    **Counterfactual:** drop the CSS-consistency check and this fails — pdpd publishes to a page
    whose rendering the approved preview says nothing about.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=((_DEFAULT_TEMPLATE_GIDS[0], _OTHER_TEMPLATE_GID),),
    )
    _start(engine, fx)
    _worker(migrated_instance, adapter).run_once()

    outcome = _outcomes(engine, fx)[fx.pages[_OTHER_TEMPLATE_GID][0]]
    assert outcome.outcome == "css_mismatch"
    assert "pagefly" in outcome.detail
    assert (
        adapter.read_product(_OTHER_TEMPLATE_GID).description_html
        == (fx.pages[_OTHER_TEMPLATE_GID][1])
    )


# --- pressure ------------------------------------------------------------------------------------
def test_rate_limit_pressure_slows_the_run_instead_of_retrying(migrated_instance):
    """A budget too small to carry a page parks the job *before* the page — it does not spin.

    **Counterfactual:** delete the :data:`PAGE_CALL_RESERVE` check (and let
    :class:`RateBudgetExceeded` reach the publish pipeline, which folds it into a ``push_failed``
    like any other adapter error) and this fails: the job finishes ``succeeded``, a page carries an
    ``error`` outcome caused by a throttle, and — because an outcome row is the resume anchor —
    that page is never retried.
    """
    engine = migrated_instance.engine

    class _CountingAdapter(MockShopifyAdapter):
        calls = 0

        def read_product(self, product_id):  # type: ignore[override]
            type(self).calls += 1
            return super().read_product(product_id)

    adapter = _CountingAdapter()
    fx = _seed_rollout(migrated_instance, adapter, buckets=(_DEFAULT_TEMPLATE_GIDS[:2],))
    job_id = _start(engine, fx)
    _CountingAdapter.calls = 0

    # Less than one page's reserve: the run must stop between pages rather than start one.
    starved = _worker(
        migrated_instance,
        adapter,
        budget=lambda: FixedRateBudget(bulk_publish.PAGE_CALL_RESERVE - 1),
    )
    starved.run_once()

    job = _job(engine, job_id)
    assert job.state == "paused", job.progress
    assert job.item_cursor is not None, "a paused run must know where to pick up"
    assert job.attempts == 1, "the run retried instead of slowing down"
    assert _outcomes(engine, fx) == {}, "a page that never happened was given an outcome"
    assert _CountingAdapter.calls == 0, "the run called a platform it had no allowance for"

    # The cooldown returns it to pending and the run proceeds — slower, not broken.
    with build_sessionmaker(engine)() as db:
        # A negative cooldown puts the cutoff just ahead of now, so the pause is unambiguously
        # past it on a clock whose resolution is coarser than this test's runtime.
        assert queue_service.reactivate_paused_jobs(db, kinds=("bulk",), cooldown_seconds=-1) == 1
        db.commit()
    _worker(migrated_instance, adapter).run_once()
    assert len(_outcomes(engine, fx)) == 2
    assert _run_state(engine, fx) == "done"


def test_one_page_costs_less_than_the_reserve_the_run_holds_back(migrated_instance):
    """The reserve is checked against the **measured** per-page platform cost, not a guess.

    If the pipeline grows a platform call, this fails and the constant is re-derived — rather than
    the run quietly starting pages it cannot finish.

    **Counterfactual:** set ``PAGE_CALL_RESERVE`` below the measured cost and this fails.
    """
    engine = migrated_instance.engine

    class _MeteredAdapter(MockShopifyAdapter):
        """Counts every charge the adapter's own budget seam sees."""

    adapter = _MeteredAdapter()
    fx = _seed_rollout(migrated_instance, adapter, buckets=((_DEFAULT_TEMPLATE_GIDS[0],),))
    _start(engine, fx)

    budget = FixedRateBudget(1000)
    _worker(migrated_instance, adapter, budget=lambda: budget).run_once()

    spent = 1000 - budget.remaining
    assert len(_outcomes(engine, fx)) == 1, "the page did not publish, so the cost is not a cost"
    assert 0 < spent <= bulk_publish.PAGE_CALL_RESERVE, (
        f"one page costs {spent} platform calls; the run reserves {bulk_publish.PAGE_CALL_RESERVE}"
    )


# --- the report ----------------------------------------------------------------------------------
def test_the_report_counts_come_from_the_page_ledger(migrated_instance):
    """Per-bucket published / skipped / failed, the review-bucket route, and the judge split.

    **Counterfactual:** compute the report from the ``bulk_bucket`` counter columns instead of the
    outcome rows, then have the worker forget to increment one — the report would still look right.
    Reading the ledger makes the report answerable to what actually happened to the pages.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    odd_gid = _DEFAULT_TEMPLATE_GIDS[1]
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=(_DEFAULT_TEMPLATE_GIDS[:2], (_DEFAULT_TEMPLATE_GIDS[2], _OTHER_TEMPLATE_GID)),
        bodies={odd_gid: "<table><tr><td>SKU</td><td>X</td></tr></table>"},
    )
    _start(engine, fx)
    _worker(migrated_instance, adapter).run_once()
    _continue(engine, fx)
    _worker(migrated_instance, adapter).run_once()

    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, fx.run_id)
        progress = progress_service.run_progress(db, run=run)

    assert progress.planned_pages == 4
    assert [b.user_order for b in progress.buckets] == [0, 1]
    assert progress.buckets[0].published == 1
    assert progress.buckets[0].skipped == 1  # the wildly-different page
    assert progress.buckets[1].published == 1
    assert progress.buckets[1].skipped == 1  # the other-template page
    assert progress.review_bucket_pages == 2
    assert progress.totals["published"] == 2
    assert progress.totals["flagged_skipped"] == 1
    assert progress.totals["css_mismatch"] == 1

    # The judge accounting is per page, and its denominator is pages actually judged.
    assert progress.escalation.judged == 2
    assert progress.escalation.tier1 == 2
    assert progress.escalation.unjudged == 2
    assert progress.escalation.tier1_only_rate == 1.0

    # And the denormalized bucket counters agree with the ledger they shadow.
    with build_sessionmaker(engine)() as db:
        rows = {
            b.user_order: (b.published_count, b.skipped_count, b.failed_count)
            for b in db.scalars(select(BulkBucket).where(BulkBucket.bulk_run_id == fx.run_id))
        }
    assert rows == {0: (1, 1, 0), 1: (1, 1, 0)}


def test_an_escalated_page_is_counted_as_tier_two(migrated_instance):
    """The tier-2 rate is read off per-page rows, so a tier-2 page moves it.

    Driven by writing the two per-page rows the fan-out writes — the accounting under test is the
    counting, and it must not be able to report a rate the rows do not support.

    **Counterfactual:** count escalations off ``usage_event`` (or hard-code the D2 ceiling) and
    this fails: the rate here is 0.5 because one of two judged pages reached tier 2.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_rollout(migrated_instance, adapter, buckets=(_DEFAULT_TEMPLATE_GIDS[:2],))

    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, fx.run_id)
        bucket = db.scalars(select(BulkBucket).where(BulkBucket.bulk_run_id == fx.run_id)).first()
        for gid, tier in zip(_DEFAULT_TEMPLATE_GIDS[:2], (1, 2), strict=True):
            pipeline.record_outcome(
                db,
                run=run,
                bucket=bucket,
                result=pipeline.PageResult(
                    pdp_id=fx.pages[gid][0],
                    outcome=pipeline.PUBLISHED,
                    detail="published",
                    judge_tier=tier,
                ),
            )
        db.commit()
        accounting = pipeline.escalation_accounting(db, bulk_run_id=fx.run_id)

    assert (accounting.judged, accounting.tier1, accounting.tier2) == (2, 1, 1)
    assert accounting.tier1_only_rate == 0.5


# --- the plan is the work order ------------------------------------------------------------------
def test_the_fan_out_walks_the_plan_and_publishes_nothing_outside_it(migrated_instance):
    """A page in the catalog but not in the plan is never touched — the plan is the work order.

    Unit 1 made the plan the approved record; this unit must not re-resolve around it.

    **Counterfactual:** have the worker resolve the run's selection rule instead of reading
    ``bulk_bucket_member`` and this fails — the fourth catalog page (deliberately left out of every
    bucket) gets published on an approval that covered a plan it was not in.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    unplanned_gid = _DEFAULT_TEMPLATE_GIDS[2]
    # A page of this store that no bucket holds. It is in the catalog *and* in the scope the human
    # approved, so a re-resolution finds it; the plan does not, so the run must not touch it.
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=(_DEFAULT_TEMPLATE_GIDS[:2],),
        extra_gids=(unplanned_gid,),
    )

    _start(engine, fx)
    _worker(migrated_instance, adapter).run_once()

    outcomes = _outcomes(engine, fx)
    assert len(outcomes) == 2
    with build_sessionmaker(engine)() as db:
        unplanned = db.scalar(
            select(Pdp).where(Pdp.store_id == fx.store_id, Pdp.platform_product_id == unplanned_gid)
        )
        assert unplanned.id not in outcomes
        # It keeps only the baseline it was seeded with: the run appended nothing to it…
        assert (
            db.scalar(
                select(func.count())
                .select_from(PdpVersion)
                .where(PdpVersion.pdp_id == unplanned.id, PdpVersion.bulk_run_id == fx.run_id)
            )
            == 0
        )
    # …and its live copy is exactly what it was before the run.
    assert adapter.read_product(unplanned_gid).description_html == fx.pages[unplanned_gid][1]


def test_the_evidence_page_in_the_plan_is_not_published_again(migrated_instance):
    """The page the human hand-published is recorded, not re-published — and not re-billed.

    It is in the approved scope by rule, so a plan may hold it. Running the treatment over it would
    apply the approved change a second time *and* supersede the exemplar the rest of the run is
    authorised by — which then blocks the run on a staleness the run itself caused.

    **Counterfactual:** delete the evidence-page short-circuit at the top of
    :func:`pdpd.stores.bulk_pipeline.publish_page` and this fails three ways: a second version is
    appended to the evidence page, a second credit event is recorded for it, and continuing the run
    is refused with "the evidence page has changed since it was verified".
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=((_EXEMPLAR_GID, _DEFAULT_TEMPLATE_GIDS[0]), (_DEFAULT_TEMPLATE_GIDS[1],)),
    )
    live_before = adapter.read_product(_EXEMPLAR_GID).description_html
    _start(engine, fx)
    _worker(migrated_instance, adapter).run_once()

    exemplar_pdp_id = fx.pages[_EXEMPLAR_GID][0]
    outcome = _outcomes(engine, fx)[exemplar_pdp_id]
    assert outcome.outcome == "published"
    assert "verified by hand" in outcome.detail
    assert _run_versions(engine, fx, exemplar_pdp_id) == [], "the run rewrote its own evidence"
    assert adapter.read_product(_EXEMPLAR_GID).description_html == live_before
    # One page really published in this bucket, so one credit event — the evidence page was billed
    # when the human published it, and is not billed again here.
    assert _publish_meters(engine, fx) == 1

    # …and the run can still continue, because its evidence still describes the live page.
    _continue(engine, fx)
    _worker(migrated_instance, adapter).run_once()
    assert _run_state(engine, fx) == "done"


def test_a_second_continue_does_not_queue_a_second_job(migrated_instance):
    """Two clicks on *continue* are one job — two workers on one run would race the same pages.

    **Counterfactual:** drop the coalescing read in :func:`enqueue_bulk_publish` and this fails
    with two queued jobs for one run.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=(_DEFAULT_TEMPLATE_GIDS[:2], _DEFAULT_TEMPLATE_GIDS[2:4]),
    )
    _start(engine, fx)
    _worker(migrated_instance, adapter).run_once()

    first = _continue(engine, fx)
    second = _continue(engine, fx)
    assert first == second

    with build_sessionmaker(engine)() as db:
        queued = db.scalar(
            select(func.count())
            .select_from(Job)
            .where(
                Job.store_id == fx.store_id,
                Job.kind == "bulk",
                Job.payload["action"].astext == bulk_publish.BULK_PUBLISH_ACTION,
                Job.state.in_(("pending", "running", "paused")),
            )
        )
    assert queued == 1


# --- what the progress surface reads off a run that ended underneath the worker ------------------
def test_a_bucket_a_human_stopped_inside_stops_claiming_a_worker_is_on_it(migrated_instance):
    """Carried from unit 2: a mid-bucket stop left ``bulk_bucket.state`` at ``running`` forever.

    ``running`` on a bucket is a claim about *now* — a worker holds it. The mid-bucket stop path
    returned without touching it, so the row went on saying "in flight" for a run that had been
    ``done`` since the moment the merchant clicked, and every later read of the progress surface
    repeated it. That is exactly the class of statement this project refuses: a fact pdpd is not
    measuring, rendered as if it were.

    The row is **fixed**, not merely re-labelled at the surface: it becomes ``paused`` — started,
    not finished, nobody on it. Not ``done`` (its unreached pages have no outcome, and a merchant
    reading "done" would take the bucket for complete) and not ``pending`` (that would erase the
    pages it did publish). The bucket the run never reached stays ``pending``, which is true.

    **Counterfactual:** delete the ``_park_bucket`` call from ``_stopped_mid_bucket`` and this
    fails on the first assertion — the stopped bucket comes back ``running`` on a ``done`` run.
    """
    engine = migrated_instance.engine

    class _StopMidPageAdapter(MockShopifyAdapter):
        armed = False
        stop_url = ""

        def read_public_page(self, url):  # type: ignore[override]
            result = super().read_public_page(url)
            if type(self).armed and url == type(self).stop_url:
                type(self).armed = False
                with build_sessionmaker(engine)() as db:
                    progress_service.stop_run(db, run=db.get(BulkRun, fx.run_id))
                    db.commit()
            return result

    adapter = _StopMidPageAdapter()
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=(_DEFAULT_TEMPLATE_GIDS[:3], _DEFAULT_TEMPLATE_GIDS[3:4]),
    )
    _start(engine, fx)

    with build_sessionmaker(engine)() as db:
        walk_order = list(
            db.execute(
                select(Pdp.id, Pdp.url)
                .where(Pdp.id.in_([fx.pages[gid][0] for gid in _DEFAULT_TEMPLATE_GIDS[:3]]))
                .order_by(Pdp.id)
            )
        )
    _StopMidPageAdapter.stop_url = walk_order[1][1]
    _StopMidPageAdapter.armed = True

    _worker(migrated_instance, adapter).run_once()

    assert _run_state(engine, fx) == "done"
    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, fx.run_id)
        states = {b.value: b.state for b in progress_service.run_progress(db, run=run).buckets}
    assert states["bucket-1"] == "paused", (
        "the bucket the stop landed in still claims a worker is publishing it"
    )
    assert states["bucket-2"] == "pending", "a bucket the run never reached was never started"


def test_the_review_bucket_lists_the_pages_pdpd_left_alone_and_why(migrated_instance):
    """Spec 01 §12.9's review bucket, as a list rather than a number.

    The report has always counted these pages; this is the route the merchant is sent to, and it
    carries the reason per page — "may surface issues they didn't know existed" is worth nothing if
    the surface can only say *how many*. Both review outcomes are exercised in one run: a page too
    far from the evidence to touch (``flagged_skipped``) and a page on another template
    (``css_mismatch``). The page pdpd **did** publish is deliberately absent.

    **Counterfactual:** widen ``REVIEW_OUTCOMES`` to include ``published`` and this fails on the
    membership assertion — the review bucket would be sending a merchant to look at pages pdpd
    published exactly as they approved.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    odd_gid = _DEFAULT_TEMPLATE_GIDS[1]
    odd_body = "<table><tr><td>SKU</td><td>X</td></tr></table>"
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=((_DEFAULT_TEMPLATE_GIDS[0], odd_gid, _OTHER_TEMPLATE_GID),),
        bodies={odd_gid: odd_body},
    )
    _start(engine, fx)
    _worker(migrated_instance, adapter).run_once()

    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, fx.run_id)
        pages = progress_service.review_bucket(db, run=run)
        progress = progress_service.run_progress(db, run=run)

    by_pdp = {p.pdp_id: p for p in pages}
    assert set(by_pdp) == {fx.pages[odd_gid][0], fx.pages[_OTHER_TEMPLATE_GID][0]}
    assert fx.pages[_DEFAULT_TEMPLATE_GIDS[0]][0] not in by_pdp, (
        "a page pdpd published is not review work"
    )
    # The list and the number on the report are the same rows, so they cannot disagree.
    assert len(pages) == progress.review_bucket_pages
    assert by_pdp[fx.pages[odd_gid][0]].outcome == "flagged_skipped"
    assert by_pdp[fx.pages[_OTHER_TEMPLATE_GID][0]].outcome == "css_mismatch"
    # Every page carries a reason and enough identity for a merchant to find it. The reason a
    # merchant-facing surface renders is `outcome` — a **code** from a closed set the client has a
    # sentence for. `detail` is pdpd's own words, for a log: it says "pdpd bucketed it" and
    # "element profile", so a screen that renders it writes its copy in pdpd's vocabulary.
    #
    # **Counterfactual:** let an outcome outside `REVIEW_OUTCOMES` into this list and the first
    # assertion fails — the surface would meet a code it has no wording for and fall back.
    for page in pages:
        assert page.outcome in progress_service.REVIEW_OUTCOMES
        assert page.detail, "a review page with no reason surfaces nothing"
        assert page.title and page.url


def test_a_page_pdpd_errored_on_is_a_failure_on_the_report_not_review_work(migrated_instance):
    """``error`` is counted as a failure and is **absent** from the review bucket.

    :data:`progress_service.REVIEW_OUTCOMES` states this deliberately — a page pdpd tried and could
    not finish is not a judgement waiting for the merchant — and the surface renders every listed
    page under *"pdpd decided not to write to these. Your live pages are exactly as you left them"*,
    which pdpd has **not** measured for a page it errored part-way through. Until this test the
    distinction was prose only: folding ``error`` into ``REVIEW_OUTCOMES`` left the whole suite
    green.

    **Counterfactual:** add ``pipeline.ERROR`` to :data:`progress_service.REVIEW_OUTCOMES` and this
    fails on the membership assertion — and on the count, which would then double-report the page
    as both a failure and review work.
    """
    engine = migrated_instance.engine
    broken_gid = _DEFAULT_TEMPLATE_GIDS[2]
    skipped_gid = _DEFAULT_TEMPLATE_GIDS[1]

    class _BrokenReadAdapter(MockShopifyAdapter):
        """Fails the pre-flight read of exactly one page — a platform fault, not a judgement.

        Armed only after seeding, so the fixture's own reads succeed and the fault belongs to the
        run rather than to the store's state.
        """

        armed = False

        def read_product(self, product_id):  # type: ignore[override]
            if self.armed and product_id == broken_gid:
                raise AdapterError("the platform did not answer in time")
            return super().read_product(product_id)

    adapter = _BrokenReadAdapter()
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=((_DEFAULT_TEMPLATE_GIDS[0], skipped_gid, broken_gid),),
        bodies={skipped_gid: "<table><tr><td>SKU</td><td>X</td></tr></table>"},
    )
    adapter.armed = True
    _start(engine, fx)
    _worker(migrated_instance, adapter).run_once()

    outcomes = _outcomes(engine, fx)
    assert outcomes[fx.pages[broken_gid][0]].outcome == "error", (
        "the fixture did not produce the errored page this test is about"
    )

    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, fx.run_id)
        pages = progress_service.review_bucket(db, run=run)
        progress = progress_service.run_progress(db, run=run)

    by_pdp = {p.pdp_id: p for p in pages}
    assert fx.pages[broken_gid][0] not in by_pdp, (
        "a page pdpd errored on was offered as a page pdpd decided not to write to"
    )
    assert set(by_pdp) == {fx.pages[skipped_gid][0]}
    assert progress.review_bucket_pages == 1 == len(pages)
    # The page is counted — as a failure, which is the column that carries no claim about the
    # merchant's live page being as they left it.
    assert progress.totals["error"] == 1
    assert progress.buckets[0].failed == 1
    assert progress.buckets[0].skipped == 1
