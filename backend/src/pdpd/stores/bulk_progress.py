"""Watching a staged rollout, and the two things a human does to one: continue, or stop.

Spec 01 §12.6 and §12.9. The run stops between buckets *by design* — that pause is where the user
takes their look at catalog scale — so this module is the surface of that pause:

* :func:`run_progress` — the report: per-bucket published / skipped / failed **counted from
  ``bulk_page_outcome``**, plus the judge-tier split behind the D2 economic claim, plus the route
  to the review bucket. Every number here is a count of rows; nothing is estimated, and a rate over
  zero judged pages is absent rather than 100%.
* :func:`continue_run` — resume: back through the fan-out chokepoint
  (:func:`pdpd.stores.bulk_evidence.begin_fan_out`, so the evidence/scope/plan gates are re-checked
  on the way in, exactly as at Start) and a job enqueued for the next bucket.
* :func:`stop_run` — the user is done: the run becomes ``done`` and keeps everything it has. Its
  plan, its bucket order and every per-page outcome stay exactly where they are; the buckets it
  never reached stay ``pending`` and their pages have no outcome row, which is a truthful record
  of a run that stopped rather than a run that skipped. **Continue and stop are state transitions,
  never data loss** — a stopped run's remaining pages are still, page for page, in the plan a
  human approved.

Neither transition can fabricate work: continue only enqueues (the worker decides what is next
from the ledger), and stop only closes the run.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.bulk import (
    DONE,
    PAUSED_BETWEEN_BUCKETS,
    RUNNING,
    BulkBucket,
    BulkPageOutcome,
    BulkRun,
)
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.jobs import Job
from pdpd.stores import bulk_pipeline as pipeline
from pdpd.stores.bulk_evidence import begin_fan_out
from pdpd.workers.bulk_publish import enqueue_bulk_publish

__all__ = [
    "RunProgress",
    "RunControlError",
    "ReviewPage",
    "REVIEW_OUTCOMES",
    "CONTINUABLE_STATES",
    "STOPPABLE_STATES",
    "run_progress",
    "review_bucket",
    "start_fan_out",
    "continue_run",
    "stop_run",
]

#: The review bucket, by outcome: the pages pdpd **deliberately did not publish to** and wants a
#: human on. ``error`` is not here — a page pdpd tried and could not finish is a failure the report
#: counts, not a judgement waiting for the merchant, and folding the two would tell them a
#: platform timeout is something they have to decide about.
REVIEW_OUTCOMES = (pipeline.FLAGGED_SKIPPED, pipeline.CSS_MISMATCH, pipeline.JUDGE_FAILED)

#: A run may be continued from the between-buckets pause, and (idempotently) while already running
#: — a second click on *continue* must not be an error, it must be a no-op with a job.
CONTINUABLE_STATES = (PAUSED_BETWEEN_BUCKETS, RUNNING)

#: A run may be stopped while it is in flight. A finished run has nothing to stop — and that now
#: includes ``stopped_at_cap`` (issue #77): a cap-halted run has already ended, its remainder is
#: already a saved bulk action, and letting Stop rewrite it to ``done`` would erase the record of
#: *why* it ended and of what pdpd handed back. The way to carry on past a cap is to raise the cap
#: (or pre-buy credit) and start the remainder action — a new approval, which is the point.
STOPPABLE_STATES = (RUNNING, PAUSED_BETWEEN_BUCKETS)


class RunControlError(RuntimeError):
    """A continue/stop asked of a run in a state where it does not mean anything.

    :attr:`code` is the renderable name of this refusal; the message is pdpd's own words and is for
    a log (see :data:`pdpd.stores.bulk_setup.SELECTION_UNRESOLVABLE`).
    """

    code = "run_control_not_applicable"


@dataclass(frozen=True)
class RunProgress:
    """A run's measured progress: per bucket, in total, and by judge tier."""

    run_id: uuid.UUID
    state: str
    buckets: tuple[pipeline.BucketReport, ...]
    totals: dict
    escalation: pipeline.EscalationAccounting

    @property
    def planned_pages(self) -> int:
        """Pages in the plan — the denominator, read off the persisted buckets."""
        return sum(b.size for b in self.buckets)

    @property
    def review_bucket_pages(self) -> int:
        """Pages waiting for a human: flagged, CSS-mismatched, or judge-blocked.

        The number the report routes the user to (spec 01 §12.9) — and the one that "may surface
        issues they didn't know existed", which is why it is counted rather than sampled.
        """
        return sum(b.skipped for b in self.buckets)


def run_progress(db: DbSession, *, run: BulkRun) -> RunProgress:
    """The run report — counted from the per-page ledger, never from a running tally."""
    reports = pipeline.bucket_reports(db, bulk_run_id=run.id)
    return RunProgress(
        run_id=run.id,
        state=run.state,
        buckets=tuple(reports),
        totals=pipeline.run_totals(reports),
        escalation=pipeline.escalation_accounting(db, bulk_run_id=run.id),
    )


@dataclass(frozen=True)
class ReviewPage:
    """One page in the review bucket — with the reason pdpd left it alone, never a bare id."""

    pdp_id: uuid.UUID
    bucket_id: uuid.UUID | None
    bucket_value: str | None
    title: str | None
    url: str | None
    outcome: str
    #: What the pipeline actually recorded, in its own words. ``None`` when it recorded nothing —
    #: which is stated as an absence rather than filled with a guess at why.
    detail: str | None


def review_bucket(db: DbSession, *, run: BulkRun) -> tuple[ReviewPage, ...]:
    """The pages this run routed to the review bucket, in the user's own bucket order.

    Read from ``bulk_page_outcome`` — the same rows the counts come from — so the list and the
    number on the report cannot disagree. Every page carries the reason it is here: the review
    bucket "may surface issues they didn't know existed" (spec 01 §12.9), and a list of ids with
    no reasons surfaces nothing.
    """
    rows = db.execute(
        sa.select(BulkPageOutcome, Pdp, BulkBucket)
        .join(Pdp, Pdp.id == BulkPageOutcome.pdp_id)
        .outerjoin(BulkBucket, BulkBucket.id == BulkPageOutcome.bucket_id)
        .where(
            BulkPageOutcome.bulk_run_id == run.id,
            BulkPageOutcome.outcome.in_(REVIEW_OUTCOMES),
        )
        .order_by(BulkBucket.user_order, Pdp.title, Pdp.id)
    ).all()
    return tuple(
        ReviewPage(
            pdp_id=outcome.pdp_id,
            bucket_id=outcome.bucket_id,
            bucket_value=bucket.derivation_value if bucket is not None else None,
            title=pdp.title,
            url=pdp.url,
            outcome=outcome.outcome,
            detail=outcome.detail,
        )
        for outcome, pdp, bucket in rows
    )


def start_fan_out(db: DbSession, *, run: BulkRun, user_id: uuid.UUID) -> Job:
    """Take a run through the gates into ``running`` and queue its first bucket.

    The gates are :func:`pdpd.stores.bulk_evidence.begin_fan_out`'s — evidence, exemplar-in-scope,
    scope, **a plan exists** (issue #81), and the plan is inside the approval. Only after all of
    them does a job exist, so a run that cannot publish never gets one.
    """
    begin_fan_out(db, run=run)
    return enqueue_bulk_publish(db, store_id=run.store_id, bulk_run_id=run.id, user_id=user_id)


def continue_run(db: DbSession, *, run: BulkRun, user_id: uuid.UUID) -> Job:
    """Resume a run paused between buckets — the *"I looked, carry on"* transition.

    Re-enters through the same chokepoint as Start rather than flipping the state directly: the
    evidence can have gone stale, and the plan can have been found out of scope, while the user was
    looking at the last bucket. A pause is not a permission that keeps.
    """
    if run.state not in CONTINUABLE_STATES:
        raise RunControlError(
            f"this run is {run.state!r}; there is nothing to continue "
            f"(continuable states: {', '.join(CONTINUABLE_STATES)})"
        )
    return start_fan_out(db, run=run, user_id=user_id)


def stop_run(db: DbSession, *, run: BulkRun) -> BulkRun:
    """End a run in flight. It keeps its plan, its order and every outcome it recorded.

    The buckets it never reached keep their pages and stay ``pending``: the record says "these were
    planned and not done", which is what happened. Nothing is deleted, and nothing is marked as an
    outcome that never occurred — a page pdpd did not touch has no ``bulk_page_outcome`` row, and
    that absence is the honest statement.

    Stopping a ``running`` run reaches into the bucket being published, not only the pause after
    it: :func:`pdpd.workers.bulk_publish.run_bulk_publish` re-reads this state before each page and
    puts the claim down, and its terminal writes are guarded so they cannot overwrite the state
    written here. The page already in flight when this commits finishes — that is the bound, and it
    is one page.

    Which is why the counts written here are a **first** count, not the last word: they are read at
    this instant, before that in-flight page's outcome row and meter event commit, so they are
    short by that page. The worker's stopped exit re-reads them from ``bulk_page_outcome``
    (:func:`pdpd.workers.bulk_publish._reconcile_stopped_totals`) and rewrites the counted columns
    only; ``state``, ``planned`` and ``stopped_by_user`` — the facts this transition is the sole
    source of — are never rewritten.
    """
    if run.state not in STOPPABLE_STATES:
        raise RunControlError(
            f"this run is {run.state!r}; there is nothing to stop "
            f"(stoppable states: {', '.join(STOPPABLE_STATES)})"
        )
    reports = pipeline.bucket_reports(db, bulk_run_id=run.id)
    totals = pipeline.run_totals(reports)
    # The counts as of this instant; the worker's stopped exit adds the page it was told to finish.
    # ``planned`` beside them is what makes "stopped early" readable rather than implied, and it is
    # written here alone — the reconcile carries it across untouched.
    totals["planned"] = sum(r.size for r in reports)
    totals["stopped_by_user"] = True
    run.totals = totals
    run.state = DONE
    db.flush()
    return run
