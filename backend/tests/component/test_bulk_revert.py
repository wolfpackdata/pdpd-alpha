"""Component: reverting a whole bulk run as one resumable queue job (spec 01 §11/§13; #56).

``bulk_run_id`` is a first-class column so a run is one revertable unit (ADR 0002). These tests
drive that end to end over a real cluster: a multi-page run reverted in full, the run **killed
mid-way** and resumed without double-pushing any page, and a page the judge blocks bucketed and
reported while the rest of the run proceeds.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

import pytest
from seed import seed_connected_store
from sqlalchemy import select

from pdpd.adapters.normalized import MappedFieldWrite, PdpField
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.identity import StoreConnection
from pdpd.db.models.jobs import Job
from pdpd.db.models.usage import UsageEvent
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.stores import revert as rev
from pdpd.workers import bulk_revert as bulk
from pdpd.workers.runtime import Worker

pytestmark = pytest.mark.component

#: Three products from the mock fixture store, all on the default (non-builder) template.
_GIDS = ("gid://shopify/Product/1001", "gid://shopify/Product/1002", "gid://shopify/Product/1003")


@dataclass(frozen=True)
class RunFixture:
    store_id: uuid.UUID
    user_id: uuid.UUID
    bulk_run_id: uuid.UUID
    #: platform_product_id → (pdp_id, pre-run description, post-run description)
    pages: dict[str, tuple[uuid.UUID, str, str]]


def _seed_bulk_run(engine, adapter: MockShopifyAdapter, *, mangle=None) -> RunFixture:
    """Seed a completed 3-page bulk run: a pre-run version, then a run version, per page.

    ``mangle(gid, post)`` may rewrite one page's post-run body — used to make a single page's
    revert hit the judge, so the partial-failure behaviour can be asserted.
    """
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)
    bulk_run_id = uuid.uuid4()
    opened = dt.datetime.now(dt.UTC) - dt.timedelta(days=2)
    ran_at = dt.datetime.now(dt.UTC) - dt.timedelta(days=1)
    pages: dict[str, tuple[uuid.UUID, str, str]] = {}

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
        for gid in _GIDS:
            product = adapter.read_product(gid)
            pre = f"<p>The original copy for {product.identifiers.title}.</p>"
            post = pre + "<p>" + ("A long bulk-run expansion. " * 15) + "</p>"
            if mangle is not None:
                post = mangle(gid, post)

            pdp = Pdp(
                store_id=seeded.store_id,
                platform_product_id=gid,
                url=product.identifiers.url,
                title=product.identifiers.title,
            )
            db.add(pdp)
            db.flush()

            db.add(
                PdpVersion(
                    store_id=seeded.store_id,
                    pdp_id=pdp.id,
                    content_hash=content_hash({"description": pre}),
                    fields={"description": pre},
                    kind="baseline",
                    provenance="pdpd_push",
                    live_from=opened,
                    live_until=ran_at,  # closed by the run's version, at the same instant
                )
            )
            db.add(
                PdpVersion(
                    store_id=seeded.store_id,
                    pdp_id=pdp.id,
                    content_hash=content_hash({"description": post}),
                    fields={"description": post},
                    kind="published",
                    provenance="pdpd_push",
                    bulk_run_id=bulk_run_id,
                    live_from=ran_at,
                    created_by=seeded.user_id,
                )
            )
            pages[gid] = (pdp.id, pre, post)
            # The live storefront reflects what the run published.
            adapter.write_fields(
                gid,
                (
                    MappedFieldWrite(
                        field=PdpField.DESCRIPTION,
                        platform_address="descriptionHtml",
                        value=post,
                    ),
                ),
            )
        db.commit()

    return RunFixture(
        store_id=seeded.store_id,
        user_id=seeded.user_id,
        bulk_run_id=bulk_run_id,
        pages=pages,
    )


def _worker(migrated_instance, adapter) -> Worker:
    return Worker(
        migrated_instance.engine,
        seams=migrated_instance.seams,
        adapter_factory=lambda platform, budget: adapter,
    )


def _enqueue(engine, fx: RunFixture) -> uuid.UUID:
    with build_sessionmaker(engine)() as db:
        job = bulk.enqueue_bulk_revert(
            db, store_id=fx.store_id, bulk_run_id=fx.bulk_run_id, user_id=fx.user_id
        )
        db.commit()
        return job.id


def _job(engine, job_id: uuid.UUID) -> Job:
    with build_sessionmaker(engine)() as db:
        job = db.get(Job, job_id)
        db.expunge(job)
        return job


def _versions(engine, pdp_id: uuid.UUID) -> list[PdpVersion]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(PdpVersion)
                .where(PdpVersion.pdp_id == pdp_id)
                .order_by(PdpVersion.live_from.asc(), PdpVersion.created_at.asc())
            )
        )


# --- the whole run reverts ---------------------------------------------------------------------
def test_a_bulk_run_reverts_in_full_and_reports_per_page(migrated_instance):
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_bulk_run(engine, adapter)
    job_id = _enqueue(engine, fx)

    assert _worker(migrated_instance, adapter).run_once() is True

    job = _job(engine, job_id)
    assert job.state == "succeeded", job.progress
    assert job.progress["pages"] == 3
    assert job.progress["reverted"] == 3
    assert job.progress["failed"] == 0
    # Reported per page, not merely counted.
    assert len(job.progress["items"]) == 3

    for gid, (pdp_id, pre, _post) in fx.pages.items():
        assert adapter.read_product(gid).description_html == pre, f"{gid} did not revert"
        rows = _versions(engine, pdp_id)
        appended = rows[-1]
        assert appended.provenance == "revert_of"
        assert len(rows) == 3, "a bulk revert appended more than one version to a page"

    # The revert is grouped as a run of its own — one id shared by all three appended versions,
    # and *not* the id of the run it undid. Folding it into the original run would make that run's
    # grouping return its own reversal, and re-planning a revert of it would target the reverts.
    appended_run_ids = {
        _versions(engine, pdp_id)[-1].bulk_run_id for pdp_id, _, _ in fx.pages.values()
    }
    assert len(appended_run_ids) == 1, "the revert's pages were not grouped as one run"
    revert_run_id = appended_run_ids.pop()
    assert revert_run_id is not None
    assert revert_run_id != fx.bulk_run_id

    # …so the original run still groups exactly the three versions it appended.
    with build_sessionmaker(engine)() as db:
        original = db.scalars(
            select(PdpVersion).where(PdpVersion.bulk_run_id == fx.bulk_run_id)
        ).all()
        assert len(original) == 3
        assert all(v.provenance == "pdpd_push" for v in original)


def test_a_bulk_run_revert_records_no_credit_events(migrated_instance):
    """Three pages reverted, nothing billed (FR-5)."""
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_bulk_run(engine, adapter)
    _enqueue(engine, fx)
    _worker(migrated_instance, adapter).run_once()

    with build_sessionmaker(engine)() as db:
        meters = db.scalars(
            select(UsageEvent).where(
                UsageEvent.store_id == fx.store_id, UsageEvent.kind == "publish"
            )
        ).all()
        assert meters == []


# --- resumable, per-item idempotent -------------------------------------------------------------
def test_a_killed_bulk_revert_resumes_without_double_pushing(migrated_instance):
    """The resumability property, driven by actually killing the run mid-way.

    The adapter raises on the *second* page's write, which the handler buckets as that page's
    failure; the run is then re-driven from the same job. Page one must not be pushed a second
    time (its ledger entry is settled **and** its live content already matches), and the run must
    finish the pages it had not reached.
    """
    engine = migrated_instance.engine

    class _KillOnceAdapter(MockShopifyAdapter):
        """Fails one write, then behaves normally — a worker that died mid-run, reproducibly.

        Disarmed while the fixture writes the run's own output to the mock storefront; armed
        only for the revert pass.
        """

        armed = False

        def write_fields(self, product_id, writes):  # type: ignore[override]
            if type(self).armed and product_id == _GIDS[1]:
                type(self).armed = False
                from pdpd.adapters.errors import AdapterError

                raise AdapterError("connection reset mid-run")
            return super().write_fields(product_id, writes)

    adapter = _KillOnceAdapter()
    fx = _seed_bulk_run(engine, adapter)
    _KillOnceAdapter.armed = True
    job_id = _enqueue(engine, fx)

    # First pass: one page fails, the others proceed (partial-failure-safe).
    assert _worker(migrated_instance, adapter).run_once() is True
    first = _job(engine, job_id)
    assert first.state == "succeeded", "one page's failure must not fail the whole job"
    assert first.progress["failed"] == 1, first.progress
    assert first.progress["reverted"] == 2

    versions_after_first = {
        gid: len(_versions(engine, pdp_id)) for gid, (pdp_id, _, _) in fx.pages.items()
    }

    # Re-drive the same job — the resume.
    with build_sessionmaker(engine)() as db:
        job = db.get(Job, job_id)
        job.state = "pending"
        db.commit()
    assert _worker(migrated_instance, adapter).run_once() is True

    second = _job(engine, job_id)
    assert second.state == "succeeded", second.progress
    assert second.progress["failed"] == 0, "the resumed run did not finish the failed page"
    assert second.progress["reverted"] + second.progress["already_reverted"] == 3

    for gid, (pdp_id, pre, _post) in fx.pages.items():
        assert adapter.read_product(gid).description_html == pre
        rows = _versions(engine, pdp_id)
        if gid == _GIDS[1]:
            # The page that failed got its one revert on the resume.
            assert len(rows) == versions_after_first[gid] + 1
        else:
            # The pages that had already reverted were not pushed again.
            assert len(rows) == versions_after_first[gid], f"{gid} was double-pushed on resume"
        assert len([v for v in rows if v.provenance == "revert_of"]) == 1


def test_re_running_a_finished_bulk_revert_pushes_nothing(migrated_instance):
    """End-to-end idempotency: the whole run replayed is a no-op, page by page."""
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_bulk_run(engine, adapter)
    job_id = _enqueue(engine, fx)
    _worker(migrated_instance, adapter).run_once()
    counts = {gid: len(_versions(engine, pdp_id)) for gid, (pdp_id, _, _) in fx.pages.items()}

    # Wipe the ledger as well as re-running: the content check alone must hold the line.
    with build_sessionmaker(engine)() as db:
        job = db.get(Job, job_id)
        job.state = "pending"
        job.progress = {}
        db.commit()
    _worker(migrated_instance, adapter).run_once()

    job = _job(engine, job_id)
    assert job.progress["already_reverted"] == 3
    assert job.progress["reverted"] == 0
    for gid, (pdp_id, _, _) in fx.pages.items():
        assert len(_versions(engine, pdp_id)) == counts[gid], f"{gid} was double-pushed"


def test_enqueueing_twice_coalesces_onto_the_in_flight_job(migrated_instance):
    """Two revert jobs over the same pages would race on the same live storefront."""
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_bulk_run(engine, adapter)
    first = _enqueue(engine, fx)
    second = _enqueue(engine, fx)
    assert first == second


# --- partial failure buckets and reports ---------------------------------------------------------
def test_a_judge_blocked_page_buckets_while_the_rest_of_the_run_proceeds(migrated_instance):
    """Spec 01 §11: revertable pages proceed; failures bucket and report.

    One page's live body gains a load-bearing mount hook the stored version predates, so reverting
    *that* page loses it and the deterministic veto blocks it. The other two must still revert, and
    the job must finish rather than abandoning them.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    blocked_gid = _GIDS[2]

    def mangle(gid, post):
        if gid != blocked_gid:
            return post
        return post + '<div data-widget="reviews" data-shop="acme">Customer reviews.</div>'

    fx = _seed_bulk_run(engine, adapter, mangle=mangle)
    job_id = _enqueue(engine, fx)
    assert _worker(migrated_instance, adapter).run_once() is True

    job = _job(engine, job_id)
    assert job.state == "succeeded", "a blocked page must not fail the whole job"
    assert job.progress["reverted"] == 2
    assert job.progress["failed"] == 1

    blocked_pdp_id = fx.pages[blocked_gid][0]
    record = job.progress["items"][str(blocked_pdp_id)]
    assert record["status"] == "judge_blocked", record
    assert record["settled"] is False
    assert record["version_id"] is None

    # The blocked page is untouched — hook intact, no version appended.
    assert "data-widget" in (adapter.read_product(blocked_gid).description_html or "")
    assert len(_versions(engine, blocked_pdp_id)) == 2
    # …and the others did revert.
    for gid in _GIDS[:2]:
        pdp_id, pre, _ = fx.pages[gid]
        assert adapter.read_product(gid).description_html == pre
        assert len(_versions(engine, pdp_id)) == 3


def test_a_page_whose_run_version_was_its_first_is_reported_not_guessed_at(migrated_instance):
    """No predecessor means nothing to restore — reported as unrevertable, never invented."""
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_bulk_run(engine, adapter)

    # A fourth page the run touched whose *only* version is the run's own — a page pdpd first
    # published during the run. (A baseline cannot be deleted to simulate this: the append-only
    # trigger refuses, which is the invariant working.)
    orphan_gid = "gid://shopify/Product/1004"
    orphan_body = "<p>Copy pdpd wrote for this page during the run.</p>"
    with build_sessionmaker(engine)() as db:
        product = adapter.read_product(orphan_gid)
        pdp = Pdp(
            store_id=fx.store_id,
            platform_product_id=orphan_gid,
            url=product.identifiers.url,
            title=product.identifiers.title,
        )
        db.add(pdp)
        db.flush()
        orphan_pdp_id = pdp.id
        db.add(
            PdpVersion(
                store_id=fx.store_id,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": orphan_body}),
                fields={"description": orphan_body},
                kind="published",
                provenance="pdpd_push",
                bulk_run_id=fx.bulk_run_id,
                live_from=dt.datetime.now(dt.UTC) - dt.timedelta(days=1),
                created_by=fx.user_id,
            )
        )
        db.commit()

    job_id = _enqueue(engine, fx)
    _worker(migrated_instance, adapter).run_once()

    job = _job(engine, job_id)
    record = job.progress["items"][str(orphan_pdp_id)]
    assert record["status"] == bulk.NO_TARGET
    assert record["settled"] is False
    assert record["target_version_id"] is None, "a target must never be guessed at"
    # The three real pages still reverted — one unrevertable page does not stop the run.
    assert job.progress["reverted"] == 3
    assert job.progress["failed"] == 1
    # And nothing was written to the orphan page.
    assert len(_versions(engine, orphan_pdp_id)) == 1


# --- planning ------------------------------------------------------------------------------------
def test_the_revert_plan_is_stable_across_re_derivations(migrated_instance):
    """A resume re-derives the plan, so its order must not drift or a page could be skipped."""
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_bulk_run(engine, adapter)

    with build_sessionmaker(engine)() as db:
        first = rev.bulk_run_revert_plan(db, store_id=fx.store_id, bulk_run_id=fx.bulk_run_id)
        second = rev.bulk_run_revert_plan(db, store_id=fx.store_id, bulk_run_id=fx.bulk_run_id)
    assert [i.pdp_id for i in first] == [i.pdp_id for i in second]
    assert len(first) == 3
    assert all(i.revertable for i in first)
