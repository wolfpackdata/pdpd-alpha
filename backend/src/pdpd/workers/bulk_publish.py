"""The staged-rollout worker — a bulk run published **one bucket at a time** (spec 01 §12.6).

The riskiest thing in the milestone lives here: a run that fans out over a live storefront must be
resumable and must never double-publish or double-bill. Four properties, each mechanical rather
than careful:

* **One claim publishes one bucket, then stops.** The stop between buckets is a product promise
  (spec 01 §12.6: *"stop between buckets for the user's look at catalog scale"*), so it is the
  worker's shape, not a flag: when a bucket finishes and another remains, the run goes
  ``paused_between_buckets`` and the job **succeeds**. Continuing is a human act
  (:func:`pdpd.stores.bulk_progress.continue_run`) that enqueues the next claim. Stop and continue
  are state transitions over a plan and a ledger that never move — nothing is lost either way. A
  stop pressed **while a bucket is running** is honoured too: the run's state is re-read from the
  database before every page, and once a human has ended the run the claim publishes nothing more
  and does not write the run's state — theirs is what the record keeps. The one thing it does write
  back is the run's **counts**, from ``bulk_page_outcome``, so the row cannot end up stating fewer
  published pages than the meter billed for the page the stop let finish.

* **The fan-out walks the persisted plan, never a fresh resolution.** Buckets in ``user_order``,
  pages from ``bulk_bucket_member``. The selection rule is not re-run here: unit 1 established that
  a started run's plan is the subset of the approved snapshot the human signed off on, and
  re-resolving mid-run would silently move the target set out from under that sign-off.

* **One page, one transaction, one outcome row.** Each page's ``bulk_page_outcome`` row commits
  with the version, the judge report and the publish meter event that page produced (they are one
  ``publish_pdp`` call), plus the job's resume cursor. So a worker killed anywhere leaves a page
  either wholly done or wholly not started — and a resumed run reads
  :func:`pdpd.stores.bulk_pipeline.settled_pages` before touching anything. The unique
  ``(bulk_run_id, pdp_id)`` is the backstop: a second outcome for a page cannot be written even if
  that read were wrong.

* **Rate-limit pressure slows the run; it never becomes a retry storm.** A
  :class:`~pdpd.adapters.errors.RateBudgetExceeded` from any adapter call parks the job in
  ``paused`` with its cursor at the page it could not do (:func:`pdpd.workers.queue.pause_job`);
  the queue's cooldown returns it to ``pending`` later. No page is retried in a tight loop, no
  outcome is recorded for the page that did not happen, and the budget is not spent proving it is
  exhausted.

* **The spend cap stops the run before a page, never during one.** Between pages the worker asks
  the ledger whether the *next* page's charge fits inside the store's remaining headroom
  (:func:`pdpd.stores.credits.store_spend`). If it does not, the run goes ``stopped_at_cap`` and
  the pages it never reached come back as a **named saved bulk action** — the remainder of spec 01
  §12.4. Asking about the next charge rather than about the total is what makes *"a cap breach is
  predicted, never hit"* a property of the code: **the ledger never crosses the window's ceiling —
  ``cap + funded``** (:class:`pdpd.stores.credits.CapStatus`). The merchant's own cap number *is*
  crossed when they have pre-bought credit inside the window, and only by that much: a cap brakes
  unfunded spend, so spend they have already paid for is not spend the brake is protecting them
  from (ADR 0010). There is no moment at which a merchant is billed past what they set **and**
  bought.

* **The confidence sample is chosen page by page, before each page is billed.** The sampler
  (:mod:`pdpd.stores.bulk_sample`) is rebuilt at the start of every claim from the sample rows the
  run already has, and it is consulted **inside** each page's publish transaction. A page it takes
  has its debit simply not written — so the sample costs **zero** credit events rather than a
  debit and a refund (spec 01 §12.7/§12.8), and a resumed run continues one sample rather than
  starting a second.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.errors import RateBudgetExceeded
from pdpd.adapters.interface import PlatformAdapter
from pdpd.billing import pricing
from pdpd.billing.money import format_usd
from pdpd.catalog.css import store_has_preview_css
from pdpd.db.models.bulk import (
    DONE,
    PAUSED_BETWEEN_BUCKETS,
    RUNNING,
    STOPPED_AT_CAP,
    BulkBucket,
    BulkBucketMember,
    BulkRun,
)
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.jobs import Job
from pdpd.seams import Seams
from pdpd.stores import bulk_pipeline as pipeline
from pdpd.stores import bulk_sample as sample_service
from pdpd.stores import bulk_setup as setup_service
from pdpd.stores import credits as credit_service
from pdpd.workers import queue

__all__ = [
    "BULK_PUBLISH_ACTION",
    "BulkPublishOutcome",
    "enqueue_bulk_publish",
    "run_bulk_publish",
]

#: The ``job.payload["action"]`` discriminator for a staged rollout. ``job.kind`` stays the generic
#: ``bulk``, alongside the run revert of issue #56.
BULK_PUBLISH_ACTION = "publish_run"

#: Platform calls the fan-out **reserves** before starting a page: the pre-flight read, the publish
#: pipeline's own pre-read and public-page read, the baseline/metrics reads it takes on a page's
#: first edit, the field write, and the read-back. A page is not started unless this much budget is
#: left, so an exhausted budget stops the run *between* pages rather than in the middle of one —
#: which is the difference between "the run slowed down" and "a page failed for a reason that was
#: really a throttle". ``tests/component/test_bulk_rollout.py`` measures the true per-page cost
#: against this number, so it cannot drift silently.
PAGE_CALL_RESERVE = 16


@dataclass(frozen=True)
class BulkPublishOutcome:
    """What one claim of a run job did: the bucket it worked and where the run now stands."""

    state: str  # "succeeded" | "paused"
    run_state: str
    bucket_id: uuid.UUID | None
    published: int
    skipped: int
    failed: int
    #: True when the claim finished a bucket and the run is waiting for the user's look.
    stopped_between_buckets: bool = False
    #: True when the store's spend cap stopped the run — the remainder is a saved bulk action.
    stopped_at_cap: bool = False
    #: The saved bulk action holding the pages the cap halt did not reach.
    remainder_action_id: uuid.UUID | None = None


def enqueue_bulk_publish(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    bulk_run_id: uuid.UUID,
    user_id: uuid.UUID,
) -> Job:
    """Queue the next stretch of a run, **coalescing** onto one already pending or running.

    Two jobs for the same run would walk the same bucket against the same storefront; the ledger
    would stop them double-publishing, but they would still both read and both contend. One job
    per run at a time is the simpler truth, and it makes "continue" idempotent — a double click
    gets the job that already exists.
    """
    existing = db.scalars(
        select(Job)
        .where(
            Job.store_id == store_id,
            Job.kind == "bulk",
            Job.state.in_(("pending", "running", "paused")),
            Job.payload["action"].astext == BULK_PUBLISH_ACTION,
            Job.payload["bulk_run_id"].astext == str(bulk_run_id),
        )
        .order_by(Job.created_at)
        .limit(1)
    ).first()
    if existing is not None:
        return existing
    return queue.enqueue(
        db,
        store_id=store_id,
        kind="bulk",
        payload={
            "action": BULK_PUBLISH_ACTION,
            "bulk_run_id": str(bulk_run_id),
            # Whose approval this run publishes under — the versions and meter rows are attributed
            # to them, so a resumed claim must carry it rather than re-derive it.
            "user_id": str(user_id),
        },
    )


def _next_bucket(
    db: DbSession, *, run: BulkRun, settled: dict[uuid.UUID, str]
) -> tuple[BulkBucket | None, list[uuid.UUID]]:
    """The first bucket in the user's order with pages left to do, and those pages.

    Buckets whose every page already has an outcome are marked ``done`` on the way past — that is
    how a resumed run re-establishes bucket state without re-deriving anything.
    """
    buckets = (
        db.execute(
            select(BulkBucket)
            .where(BulkBucket.bulk_run_id == run.id)
            .order_by(BulkBucket.user_order)
        )
        .scalars()
        .all()
    )
    for bucket in buckets:
        members = list(
            db.execute(
                select(BulkBucketMember.pdp_id)
                .where(BulkBucketMember.bucket_id == bucket.id)
                .order_by(BulkBucketMember.pdp_id)
            )
            .scalars()
            .all()
        )
        remaining = [pdp_id for pdp_id in members if pdp_id not in settled]
        if remaining:
            return bucket, remaining
        if bucket.state != "done":
            bucket.state = "done"
            db.flush()
    return None, []


def _park_bucket(db: DbSession, *, bucket: BulkBucket) -> None:
    """Put a partly-published bucket down: ``running`` → ``paused``, nothing else touched.

    ``running`` is a claim about *now* — a worker is on this bucket. When a run ends underneath a
    worker (a human's Stop, or the spend cap) the worker returns and no one is on the bucket, so
    the row has to stop saying otherwise; a progress surface reading it later would report work in
    flight that ended hours ago. Only the ``running`` → ``paused`` transition is made: a bucket that
    already reached ``done`` finished, and a ``pending`` bucket was never started, and neither
    becomes truer for a stop.
    """
    if bucket.state == "running":
        bucket.state = "paused"
        db.flush()


def _progress(db: DbSession, *, run: BulkRun, bucket_id: uuid.UUID | None) -> dict:
    """The job's progress payload — counted from the outcome rows, never from a running tally."""
    reports = pipeline.bucket_reports(db, bulk_run_id=run.id)
    totals = pipeline.run_totals(reports)
    escalation = pipeline.escalation_accounting(db, bulk_run_id=run.id)
    return {
        "action": BULK_PUBLISH_ACTION,
        "bulk_run_id": str(run.id),
        "bucket_id": str(bucket_id) if bucket_id else None,
        "totals": totals,
        "buckets": [
            {
                "bucket_id": str(r.bucket_id),
                "value": r.value,
                "user_order": r.user_order,
                "state": r.state,
                "size": r.size,
                "published": r.published,
                "skipped": r.skipped,
                "failed": r.failed,
                "remaining": r.remaining,
            }
            for r in reports
        ],
        "judge": {
            "judged": escalation.judged,
            "tier1": escalation.tier1,
            "tier2": escalation.tier2,
            "unjudged": escalation.unjudged,
            "tier1_only_rate": escalation.tier1_only_rate,
        },
    }


def _persisted_state(db: DbSession, run: BulkRun) -> str:
    """The run's state **as the database has it now**, not as this session last read it.

    The worker's session is long-lived and ``expire_on_commit`` is off, so ``run.state`` in memory
    is whatever it was when the claim started. The user's Stop
    (:func:`pdpd.stores.bulk_progress.stop_run`) commits from another session, and a stop that the
    worker cannot see is a stop that does not stop anything.
    """
    state = db.scalar(select(BulkRun.state).where(BulkRun.id == run.id))
    return str(state) if state is not None else str(run.state)


def _claim_terminal_state(
    db: DbSession,
    *,
    run: BulkRun,
    state: str,
    totals: dict,
    started_at: dt.datetime | None = None,
) -> bool:
    """Settle the run **only while it is still ``running``** — one guarded, atomic UPDATE.

    Either the row is still ``running`` and the worker settles it, or a human ended the run first
    and the worker writes nothing: their state stands, and so do the ``stopped_by_user`` /
    ``planned`` totals that are the only durable record that a person stopped this run. Guarding in
    the ``WHERE`` rather than on a prior read is what makes it a race the worker cannot lose the
    wrong way — the row is locked for the compare-and-set.
    """
    values: dict = {"state": state, "totals": totals}
    if started_at is not None:
        values["started_at"] = started_at
    result = db.execute(
        update(BulkRun).where(BulkRun.id == run.id, BulkRun.state == RUNNING).values(**values)
    )
    db.refresh(run)
    return bool(result.rowcount)


def _reconcile_stopped_totals(db: DbSession, *, run: BulkRun) -> bool:
    """Bring a user-stopped run's stored ``totals`` back onto its own ledger — **totals only**.

    :func:`pdpd.stores.bulk_progress.stop_run` counts the run at the instant the stop commits, and
    that instant is *inside* the page still in flight: that page's ``bulk_page_outcome`` row, its
    version and its meter event commit afterwards, because abandoning a page mid-write is the one
    thing the worker must not do. So the snapshot is short by exactly the page the stop told the
    worker to finish, and :func:`_claim_terminal_state` — rightly — will not let the worker's own
    terminal write replace it. This closes that gap from the other side: the counted columns are
    re-read from ``bulk_page_outcome``, the same rows the run report and the meter are read from,
    so the run's permanent record states the number pdpd measured rather than the number it had
    one page earlier.

    The stop's own facts are the human's and are carried across untouched — ``state``,
    ``stopped_by_user`` and ``planned`` are never recomputed from anything the worker decided — and
    the write is guarded on the row no longer being ``running``, so it cannot touch a run a human
    has not ended. Returns whether a row was rewritten.
    """
    stored = dict(run.totals or {})
    if not stored.get("stopped_by_user"):
        return False
    reports = pipeline.bucket_reports(db, bulk_run_id=run.id)
    totals = pipeline.run_totals(reports)
    totals["planned"] = stored.get("planned", sum(r.size for r in reports))
    totals["stopped_by_user"] = True
    if totals == stored:
        return False
    result = db.execute(
        update(BulkRun).where(BulkRun.id == run.id, BulkRun.state != RUNNING).values(totals=totals)
    )
    db.refresh(run)
    return bool(result.rowcount)


def _halt_at_cap(
    db: DbSession,
    *,
    job: Job,
    run: BulkRun,
    bucket: BulkBucket,
    stopped_before: uuid.UUID,
    published: int,
    skipped: int,
    failed: int,
) -> BulkPublishOutcome:
    """The spend cap stopped the run — **before** the page, never during it (spec 01 §12.7).

    This is what makes *"a cap breach is predicted, never hit"* literally true: the check that
    lands here runs between pages and asks whether the *next* page's charge fits inside the
    remaining headroom. It does not ask whether the ceiling has been exceeded, because by the time
    that question has a yes the merchant has already been billed past it. So a run stops one page
    early, and the **ceiling** — ``cap + funded``, per window — is the number the ledger never
    crosses. The cap alone is not that number: credit pre-bought inside the window lifts the
    ceiling above it by exactly what was bought (ADR 0010).

    Everything the halt leaves behind is a measured record:

    * the pages the run did not reach become a **named saved bulk action** — the *"remainder
      returned as a saved bulk action"* of §12.4 — carrying the run's own approved selection rule
      and exemplar, with the remainder's own forecast as its cost estimate;
    * the run goes ``stopped_at_cap`` through the same guarded compare-and-set every other
      terminal write uses, so a human's Stop still wins the race;
    * no page is half-published: the page this halt stopped before was never started;
    * the bucket this halt landed in stops claiming a worker is on it
      (:func:`_park_bucket`) — the run has ended, so ``running`` would be a stale fact on every
      later read of the progress surface.
    """
    db.refresh(run)
    _park_bucket(db, bucket=bucket)
    settled = pipeline.settled_pages(db, bulk_run_id=run.id)
    remainder = [
        pdp_id
        for pdp_id in db.scalars(
            select(BulkBucketMember.pdp_id)
            .join(BulkBucket, BulkBucket.id == BulkBucketMember.bucket_id)
            .where(BulkBucketMember.bulk_run_id == run.id)
            .order_by(BulkBucket.user_order, BulkBucketMember.pdp_id)
        ).all()
        if pdp_id not in settled
    ]
    tier = credit_service.store_tier(db, store_id=run.store_id)
    remainder_cost = pricing.charge_micros(tier, len(remainder))
    action = setup_service.save_remainder_action(
        db,
        run=run,
        pdp_ids=remainder,
        label=(
            f"Remainder of the run stopped at your spend cap — {len(remainder)} page(s), "
            f"at most {format_usd(remainder_cost)}"
        ),
        cost_estimate={
            "pages": len(remainder),
            "unit_price_micros": pricing.unit_price_micros(tier),
            "forecast_micros": remainder_cost,
            "tier": tier,
        },
    )
    totals = pipeline.run_totals(pipeline.bucket_reports(db, bulk_run_id=run.id))
    totals["stopped_at_cap"] = True
    totals["remaining_at_cap"] = len(remainder)
    claimed = _claim_terminal_state(db, run=run, state=STOPPED_AT_CAP, totals=totals)
    if claimed:
        # The link from the run to the work it handed back. Written only when this worker's
        # terminal write won — a run a human ended keeps their record, remainder and all.
        db.execute(
            update(BulkRun)
            .where(BulkRun.id == run.id, BulkRun.state == STOPPED_AT_CAP)
            .values(remainder_saved_action_id=action.id)
        )
        db.refresh(run)
    else:
        _reconcile_stopped_totals(db, run=run)
    queue.finish_job(
        db,
        job,
        progress={
            **_progress(db, run=run, bucket_id=bucket.id),
            "stopped_at_cap": claimed,
            "stopped_before_pdp_id": str(stopped_before),
            "remainder_saved_action_id": str(action.id),
            "remainder_pages": len(remainder),
        },
    )
    db.commit()
    return BulkPublishOutcome(
        state="succeeded",
        run_state=run.state,
        bucket_id=bucket.id,
        published=published,
        skipped=skipped,
        failed=failed,
        stopped_at_cap=claimed,
        remainder_action_id=action.id,
    )


def _stopped_mid_bucket(
    db: DbSession,
    *,
    job: Job,
    run: BulkRun,
    bucket: BulkBucket,
    published: int,
    skipped: int,
    failed: int,
) -> BulkPublishOutcome:
    """The user stopped the run while this bucket was being published: put the claim down.

    The user's ``state`` is not written, and neither are the facts only their stop knows
    (``stopped_by_user``, ``planned``). The one thing written back is the run's **counts**, from
    the ledger, so the row does not permanently claim fewer published pages than the meter billed
    (:func:`_reconcile_stopped_totals`). The bucket keeps the pages it did (their outcome rows) and
    the pages it never reached keep having no outcome row, which is the same honest record a stop
    between buckets leaves.

    **And the bucket stops saying it is running.** ``running`` on a bucket means *a worker holds
    this bucket right now*; this function is that worker putting it down on a run that has ended,
    so leaving the row at ``running`` would make every later read — the progress surface most of
    all — state a fact that stopped being true at this line. It becomes ``paused``: started, not
    finished, nobody on it. Not ``done`` (the pages it never reached have no outcome and a merchant
    reading "done" would take the bucket for completed) and not ``pending`` (that would erase the
    pages it did publish). ``pending``/``running``/``done`` are the states of a live run; ``paused``
    is the one that describes a bucket a human ended midway.
    """
    db.refresh(run)
    _park_bucket(db, bucket=bucket)
    _reconcile_stopped_totals(db, run=run)
    # Nothing about the sample is settled here, and no money is written here. Sample membership
    # was decided page by page, inside each page's own publish transaction
    # (:mod:`pdpd.stores.bulk_sample`), so a stopped run's sample is simply the sampled rows the
    # pages it reached already left behind — there is nothing to draw, and nothing to give back.
    queue.finish_job(db, job, progress=_progress(db, run=run, bucket_id=bucket.id))
    db.commit()
    return BulkPublishOutcome(
        state="succeeded",
        run_state=run.state,
        bucket_id=bucket.id,
        published=published,
        skipped=skipped,
        failed=failed,
    )


def run_bulk_publish(
    db: DbSession, job: Job, adapter: PlatformAdapter, seams: Seams
) -> BulkPublishOutcome:
    """Publish the run's next unfinished bucket, page by page, then stop.

    Returns when the bucket is finished (``succeeded`` — the run is either
    ``paused_between_buckets`` or ``done``) or when the store's platform budget is exhausted
    (``paused``, cursor preserved).

    **Stop is honoured inside the bucket, not only between buckets.** ``POST …/stop`` is reachable
    on a ``running`` run, so the run's state is re-read from the database before each page and the
    claim returns without publishing, billing or writing the run once a human has ended it. The
    page already in flight when the stop commits finishes — abandoning it mid-page would leave a
    field written to the storefront with no version and no meter event behind it — so the bound is
    one page, not a bucket.
    """
    payload = job.payload or {}
    run_id = uuid.UUID(str(payload["bulk_run_id"]))
    user_id = uuid.UUID(str(payload["user_id"]))

    run = db.get(BulkRun, run_id)
    if run is None or run.store_id != job.store_id:
        queue.fail_job(db, job, error=f"bulk run {run_id} is not in this store")
        db.commit()
        return BulkPublishOutcome(
            state="failed", run_state="unknown", bucket_id=None, published=0, skipped=0, failed=0
        )

    if run.state != RUNNING:
        # The user stopped the run, or it finished, between the enqueue and this claim. Not an
        # error and not something to force: the job simply has nothing to do — beyond bringing a
        # stopped run's counts onto its ledger, which is also how a worker killed between the
        # in-flight page's commit and its stopped exit gets that page counted.
        _reconcile_stopped_totals(db, run=run)
        queue.finish_job(db, job, progress=_progress(db, run=run, bucket_id=None))
        db.commit()
        return BulkPublishOutcome(
            state="succeeded",
            run_state=run.state,
            bucket_id=None,
            published=0,
            skipped=0,
            failed=0,
        )

    try:
        evidence = pipeline.load_evidence(db, run=run, blobs=seams.blobs)
    except pipeline.EvidenceUnavailable as exc:
        queue.fail_job(db, job, error=f"{type(exc).__name__}: {exc}")
        db.commit()
        return BulkPublishOutcome(
            state="failed", run_state=run.state, bucket_id=None, published=0, skipped=0, failed=0
        )

    has_stylesheet = store_has_preview_css(db, run.store_id)
    settled = pipeline.settled_pages(db, bulk_run_id=run.id)
    bucket, remaining = _next_bucket(db, run=run, settled=settled)
    if bucket is None:
        return _finish_run(db, job=job, run=run)

    if bucket.state != "running":
        bucket.state = "running"
    db.flush()
    db.commit()

    # The confidence sampler, rebuilt from the sample rows this run already has — so a resumed
    # claim continues one sample instead of starting a second (spec 01 §12.8). Its decision is
    # taken inside each page's own transaction, which is what makes a sampled page cost nothing
    # rather than cost something and be refunded.
    sampler = sample_service.build_sampler(db, run=run)
    revenue = sample_service.plan_revenue(db, run=run)

    published = skipped = failed = 0
    for pdp_id in remaining:
        if _persisted_state(db, run) != RUNNING:
            # The user pressed Stop while this bucket was running. Their transition is committed
            # and it wins: no further page is published or billed, and the run's own row is left
            # exactly as they left it.
            return _stopped_mid_bucket(
                db,
                job=job,
                run=run,
                bucket=bucket,
                published=published,
                skipped=skipped,
                failed=failed,
            )
        pdp = db.get(Pdp, pdp_id)
        if pdp is None:  # pragma: no cover - a member row's FK guarantees the page exists
            continue

        # THE CAP, CHECKED BEFORE THE PAGE. Read from the ledger every page rather than from a
        # tally carried through the claim: another bulk run or another worker can have spent
        # against the same store's cap since the last page, and a credit pre-buy can have raised
        # the ceiling since the last page (:class:`pdpd.stores.credits.CapStatus`) — a brake that
        # is only right when nothing else is happening is not a brake. A hand publish is *not* in
        # that list: it writes no ledger row at all (it is paid for by the subscription), so it
        # moves neither side of this comparison. The question is always "does the *next* charge
        # fit", never "have we gone over" — which is the difference between a cap predicted and a
        # cap hit (spec 01 §12.4/§12.7).
        spend = credit_service.store_spend(db, store_id=run.store_id)
        headroom = spend.headroom_micros
        if headroom is not None and headroom < spend.unit_price_micros:
            return _halt_at_cap(
                db,
                job=job,
                run=run,
                bucket=bucket,
                stopped_before=pdp_id,
                published=published,
                skipped=skipped,
                failed=failed,
            )

        left = adapter.budget.remaining
        if left is not None and left < PAGE_CALL_RESERVE:
            # Not enough platform allowance left to carry a page all the way through. Stop here,
            # before the page is touched: a run throttled mid-page would record an outcome for
            # work the throttle caused, and that page would never be retried.
            queue.pause_job(
                db,
                job,
                progress=_progress(db, run=run, bucket_id=bucket.id),
                item_cursor=str(pdp_id),
            )
            db.commit()
            return BulkPublishOutcome(
                state="paused",
                run_state=run.state,
                bucket_id=bucket.id,
                published=published,
                skipped=skipped,
                failed=failed,
            )
        try:
            result = pipeline.publish_page(
                db,
                run=run,
                pdp=pdp,
                evidence=evidence,
                adapter=adapter,
                blobs=seams.blobs,
                gateway=seams.model,
                user_id=user_id,
                has_stylesheet=has_stylesheet,
                bucket_id=bucket.id,
                sampler=sampler,
                revenue=revenue,
            )
        except RateBudgetExceeded:
            # Slow down, do not spin: nothing is recorded for a page that did not happen, and the
            # cursor is the page the run will pick up from.
            db.rollback()
            queue.pause_job(
                db,
                job,
                progress=_progress(db, run=run, bucket_id=bucket.id),
                item_cursor=str(pdp_id),
            )
            db.commit()
            return BulkPublishOutcome(
                state="paused",
                run_state=run.state,
                bucket_id=bucket.id,
                published=published,
                skipped=skipped,
                failed=failed,
            )

        pipeline.record_outcome(db, run=run, bucket=bucket, result=result)
        # THE durable per-page boundary: the version, its judge report, its meter event, the
        # outcome row that anchors them, and the job's cursor — one commit.
        queue.heartbeat(
            db,
            job,
            progress=_progress(db, run=run, bucket_id=bucket.id),
            item_cursor=str(pdp_id),
        )
        db.commit()

        if result.outcome == pipeline.PUBLISHED:
            published += 1
        elif result.outcome == pipeline.ERROR:
            failed += 1
        else:
            skipped += 1

    bucket.state = "done"
    db.flush()

    # Is there another bucket? If so this is the stop the user is owed.
    next_bucket, _next_pages = _next_bucket(
        db, run=run, settled=pipeline.settled_pages(db, bulk_run_id=run.id)
    )
    if next_bucket is None:
        outcome = _finish_run(db, job=job, run=run)
        return BulkPublishOutcome(
            state=outcome.state,
            run_state=outcome.run_state,
            bucket_id=bucket.id,
            published=published,
            skipped=skipped,
            failed=failed,
        )

    settled = _claim_terminal_state(
        db,
        run=run,
        state=PAUSED_BETWEEN_BUCKETS,
        totals=pipeline.run_totals(pipeline.bucket_reports(db, bulk_run_id=run.id)),
    )
    if not settled:
        # A stop committed while the bucket's last page was publishing. Pausing the run now would
        # put an ended run back into ``CONTINUABLE_STATES`` and overwrite the record of the stop.
        return _stopped_mid_bucket(
            db,
            job=job,
            run=run,
            bucket=bucket,
            published=published,
            skipped=skipped,
            failed=failed,
        )
    queue.finish_job(db, job, progress=_progress(db, run=run, bucket_id=bucket.id))
    db.commit()
    return BulkPublishOutcome(
        state="succeeded",
        run_state=run.state,
        bucket_id=bucket.id,
        published=published,
        skipped=skipped,
        failed=failed,
        stopped_between_buckets=True,
    )


def _finish_run(db: DbSession, *, job: Job, run: BulkRun) -> BulkPublishOutcome:
    """Every bucket settled: the run is ``done`` and carries its measured totals.

    Unless a human stopped it first — then the write is refused by
    :func:`_claim_terminal_state` and their run row, ``stopped_by_user`` and all, stands. Both
    outcomes are ``done``; the difference is whose account of the run survives. The stopped run
    still has its **counts** brought onto the ledger (:func:`_reconcile_stopped_totals`), because
    the page that finished after their stop is a page the meter billed.
    """
    db.refresh(run)
    reports = pipeline.bucket_reports(db, bulk_run_id=run.id)
    totals = pipeline.run_totals(reports)
    claimed = _claim_terminal_state(
        db,
        run=run,
        state=DONE,
        totals=totals,
        started_at=run.started_at or dt.datetime.now(dt.UTC),
    )
    if not claimed:
        _reconcile_stopped_totals(db, run=run)
    queue.finish_job(db, job, progress=_progress(db, run=run, bucket_id=None))
    db.commit()
    return BulkPublishOutcome(
        state="succeeded",
        run_state=run.state,
        bucket_id=None,
        published=totals["published"],
        skipped=totals["flagged_skipped"] + totals["css_mismatch"] + totals["judge_failed"],
        failed=totals["error"],
    )
