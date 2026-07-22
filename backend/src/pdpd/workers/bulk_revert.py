"""The bulk-run revert job — a whole bulk run undone as one resumable unit (spec 01 §11/§13).

``bulk_run_id`` is a first-class column on ``pdp_version`` (ADR 0002) for exactly this: a run is
one revertable thing. This handler turns that grouping into a queue job with the three properties
spec 01 §13 requires of every long-running job, and that spec 01 §11 requires specifically of a
bulk revert ("revertable pages proceed; failures bucket and report"):

* **Resumable.** Each page's revert commits **together with** the job's cursor and its entry in
  the per-page ledger, so a worker killed mid-run resumes at the next page — never from the top.
* **Per-item idempotent.** Before touching a page the handler consults the ledger, and the revert
  service independently re-checks the page's live content hash. A page that was already reverted
  is a no-op that reports :data:`~pdpd.stores.revert.ALREADY_REVERTED`, so a resume cannot
  double-push. The two checks are deliberately redundant: the ledger is fast, the content check
  is *true* even if the ledger were lost.
* **Partial-failure-safe, and reported per page.** A page the judge blocks, or whose live page
  changed underneath us, does not stop the run and does not fail the job: it is recorded in the
  ledger as an unsettled page with its reason, the remaining pages proceed, and the job finishes
  ``succeeded`` with a report that buckets settled from failed. A revert that cannot prove
  preservation is the user's call to make (spec 01 §11), not a reason to abandon the other pages.

A revert costs no credits, so unlike a bulk *publish* there is no spend forecast in front of this
and no cap to breach.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.errors import AdapterError, RateBudgetExceeded
from pdpd.adapters.interface import PlatformAdapter
from pdpd.db.models.jobs import Job
from pdpd.seams import Seams
from pdpd.stores import revert as revert_service
from pdpd.workers import queue

__all__ = [
    "BULK_REVERT_ACTION",
    "BulkRevertOutcome",
    "UnknownBulkActionError",
    "enqueue_bulk_revert",
    "run_bulk_revert",
    "run_bulk_job",
]

#: The ``job.payload["action"]`` discriminator for a bulk-run revert. ``job.kind`` is the generic
#: ``bulk``; later bulk actions (the fan-out itself) register alongside this one.
BULK_REVERT_ACTION = "revert_run"

#: Reported for a page whose run version had no predecessor — the run *created* this page's first
#: version, so there is nothing behind it to restore.
NO_TARGET = "no_target_version"


class UnknownBulkActionError(Exception):
    """A ``bulk`` job whose payload names an action this build has no handler for."""


@dataclass(frozen=True)
class BulkRevertOutcome:
    """The run's terminal shape: how many pages settled, how many need the user's call."""

    state: str  # "succeeded" | "paused"
    reverted: int
    already: int
    failed: int
    records: tuple[dict, ...]

    @property
    def pages(self) -> int:
        return len(self.records)


def enqueue_bulk_revert(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    bulk_run_id: uuid.UUID,
    user_id: uuid.UUID,
) -> Job:
    """Queue a revert of an entire bulk run, **coalescing** onto one already in flight.

    Re-asking for a revert of the same run while one is pending or running returns that job
    rather than queueing a second: two concurrent revert jobs over the same pages would race on
    the same live storefront. The confirmation is the caller's precondition (the route checks it
    before enqueueing, and the per-page service checks it again as it pushes).
    """
    from sqlalchemy import select

    existing = db.scalars(
        select(Job)
        .where(
            Job.store_id == store_id,
            Job.kind == "bulk",
            Job.state.in_(("pending", "running")),
            Job.payload["action"].astext == BULK_REVERT_ACTION,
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
            "action": BULK_REVERT_ACTION,
            # The run being undone.
            "bulk_run_id": str(bulk_run_id),
            # The revert's **own** run id, minted once at enqueue so a resume reuses it. The
            # versions a revert appends must not join the run they are undoing: that would make
            # the original run's grouping return its own reversal, and re-planning a revert of
            # that run would then pick the revert versions as the thing to undo. A revert is its
            # own run — which also makes it revertable in full, like any other.
            "revert_run_id": str(uuid.uuid4()),
            "user_id": str(user_id),
            # Reverting is only reachable through a confirmed request; recorded so the payload
            # is self-describing and a resumed job carries its own consent.
            "confirmed": True,
        },
    )


def _summarize(records: dict[str, dict]) -> dict:
    """Fold the per-page ledger into the counts the status surface reports."""
    values = list(records.values())
    reverted = sum(1 for r in values if r.get("status") == "published")
    already = sum(1 for r in values if r.get("status") == revert_service.ALREADY_REVERTED)
    return {
        "action": BULK_REVERT_ACTION,
        "pages": len(values),
        "reverted": reverted,
        "already_reverted": already,
        "failed": sum(1 for r in values if not r.get("settled")),
        "items": records,
    }


def run_bulk_revert(
    db: DbSession, job: Job, adapter: PlatformAdapter, seams: Seams
) -> BulkRevertOutcome:
    """Revert every page of the run named in ``job.payload``, resuming from the ledger.

    Commits once per page — the appended version, the cursor advance, and the ledger entry in one
    transaction — which is what makes a kill mid-run resume cleanly. Returns when the plan is
    exhausted (``succeeded``) or the platform rate budget is (``paused``, cursor preserved).
    """
    payload = job.payload or {}
    bulk_run_id = uuid.UUID(str(payload["bulk_run_id"]))
    # A job enqueued before this field existed still reverts; it simply groups under the run it
    # undoes rather than its own. Minted here (not defaulted to ``bulk_run_id``) so the two can
    # never collide.
    revert_run_id = uuid.UUID(str(payload.get("revert_run_id") or uuid.uuid4()))
    user_id = uuid.UUID(str(payload["user_id"]))
    confirmed = bool(payload.get("confirmed", False))

    prior = job.progress or {}
    # The per-page ledger survives a resume: it is the "consult per-page outcomes before touching
    # a page" that makes the run per-item idempotent.
    records: dict[str, dict] = dict(prior.get("items") or {})

    plan = revert_service.bulk_run_revert_plan(db, store_id=job.store_id, bulk_run_id=bulk_run_id)

    for item in plan:
        key = str(item.pdp_id)
        prior_record = records.get(key)
        # Already settled on an earlier attempt — never push it again.
        if prior_record is not None and prior_record.get("settled"):
            continue

        if not item.revertable:
            records[key] = {
                "pdp_id": key,
                "target_version_id": None,
                "status": NO_TARGET,
                "message": (
                    "This page had no earlier version — the bulk run created its first one, so "
                    "there is nothing to restore."
                ),
                "settled": False,
                "version_id": None,
            }
        else:
            try:
                outcome = revert_service.revert_pdp_to_version(
                    db,
                    store_id=job.store_id,
                    version_id=item.target_version_id,
                    user_id=user_id,
                    adapter=adapter,
                    blobs=seams.blobs,
                    gateway=seams.model,
                    confirmed=confirmed,
                    bulk_run_id=revert_run_id,
                    pdp_id=item.pdp_id,
                )
            except RateBudgetExceeded:
                # Slow, don't spin: park with the cursor at the page we could not do.
                db.rollback()
                summary = _summarize(records)
                queue.pause_job(db, job, progress=summary, item_cursor=key)
                db.commit()
                return BulkRevertOutcome(
                    state="paused",
                    reverted=summary["reverted"],
                    already=summary["already_reverted"],
                    failed=summary["failed"],
                    records=tuple(records.values()),
                )
            except (AdapterError, revert_service.RevertError) as exc:
                # One page's failure buckets and reports; the run proceeds (spec 01 §11).
                db.rollback()
                records[key] = {
                    "pdp_id": key,
                    "target_version_id": str(item.target_version_id),
                    "status": "error",
                    "message": f"{type(exc).__name__}: {exc}",
                    "settled": False,
                    "version_id": None,
                }
            else:
                records[key] = outcome.as_record()

        # Durable per-page boundary: the appended version (if any), the ledger, and the cursor
        # commit together. A crash after this point resumes at the *next* page.
        queue.heartbeat(db, job, progress=_summarize(records), item_cursor=key)
        db.commit()

    summary = _summarize(records)
    queue.finish_job(db, job, progress=summary)
    db.commit()
    return BulkRevertOutcome(
        state="succeeded",
        reverted=summary["reverted"],
        already=summary["already_reverted"],
        failed=summary["failed"],
        records=tuple(records.values()),
    )


def run_bulk_job(db: DbSession, job: Job, adapter: PlatformAdapter, seams: Seams) -> object:
    """Dispatch a ``bulk`` job on its payload ``action``.

    ``bulk`` is a single job *kind* covering every bulk action; the payload says which — the run
    revert here and the staged rollout of :mod:`pdpd.workers.bulk_publish`. An unrecognized action
    raises rather than being treated as either, because guessing at what a bulk job meant to do to
    a live storefront is the one thing this dispatcher must never do.
    """
    from pdpd.workers.bulk_publish import BULK_PUBLISH_ACTION, run_bulk_publish

    action = str((job.payload or {}).get("action", ""))
    if action == BULK_REVERT_ACTION:
        return run_bulk_revert(db, job, adapter, seams)
    if action == BULK_PUBLISH_ACTION:
        return run_bulk_publish(db, job, adapter, seams)
    raise UnknownBulkActionError(f"no handler for bulk action {action!r}")
