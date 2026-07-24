"""The worker runtime: claim a job, dispatch by kind, drive it to completion (spec 02 §1-2).

This is the "same codebase in worker mode" of the architecture diagram. A :class:`Worker`
holds a session factory over one instance's engine and, on each tick, claims one job
(``FOR UPDATE SKIP LOCKED``), builds the per-store adapter with a per-store rate budget, and
hands the job to its kind's handler. The handler owns its own per-page transactions (see
:mod:`pdpd.workers.ingest`); the worker owns claim durability and crash accounting.

Worker mode **attaches** to an already-running instance's cluster (loopback TCP) — it does not
take the instance lock or start a cluster, so a worker process runs alongside the API process
against the same Postgres (:func:`attach`, :func:`run_worker`).
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from sqlalchemy import Engine
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.orm import sessionmaker

from pdpd.adapters.budgets import fan_out_budget
from pdpd.adapters.interface import PlatformAdapter
from pdpd.adapters.rate_budget import RateBudget
from pdpd.adapters.registry import build_adapter
from pdpd.config import InstanceConfig
from pdpd.db.models.identity import Store
from pdpd.db.models.jobs import Job
from pdpd.db.session import build_sessionmaker
from pdpd.seams import Seams
from pdpd.workers import queue
from pdpd.workers.bulk_revert import run_bulk_job
from pdpd.workers.ingest import run_ingest
from pdpd.workers.lifetime import run_lifetime_sweep
from pdpd.workers.metrics import run_metrics_ingest
from pdpd.workers.watch import run_watch_job

#: Ingest modes after which the style + dimensions phase re-learns the store map. A webhook
#: ``refresh`` (one product) does not re-scan the whole catalog; the connect-time ``full`` and
#: the daily ``reconcile`` do.
_DIMENSIONS_LEARN_MODES: frozenset[str] = frozenset({"full", "reconcile"})

#: The job kinds this build's worker handles. ``lifetime`` is the draft/WIP lifetime sweep (spec 01
#: §4.3/§13) — a maintenance job that needs no adapter. ``bulk`` is the generic bulk-action kind;
#: its payload's ``action`` selects the handler, and bulk-run revert (issue #56) is the first.
#: ``metrics`` is platform-report ingestion (issue #63) — reads the platform's reports into the
#: append-only observation mirror; pdpd is never the system of record for metrics. ``watch`` is the
#: external-source watch tick (issue #98) — it detects, drafts and digests, and never publishes.
#: The ``digest`` kind on the enum is still unused: a watch run raises its own digest inline, so
#: nothing yet needs a separate notification job.
DEFAULT_KINDS: tuple[str, ...] = ("ingest", "lifetime", "bulk", "metrics", "watch")

#: Kind → handler. A handler is ``(db, job, adapter) -> object``; it owns its own commits.
JobHandler = Callable[[DbSession, Job, PlatformAdapter], object]
DEFAULT_HANDLERS: dict[str, JobHandler] = {
    "ingest": run_ingest,
    "lifetime": run_lifetime_sweep,
    "metrics": run_metrics_ingest,
}

#: Kind → handler for jobs that also need the instance's seams (blobs + model gateway). Kept a
#: separate map rather than widening :data:`JobHandler`: the ingest and lifetime handlers have no
#: business reaching a blob store or a model, and the signature is what says so. A seam handler
#: is skipped when the worker was built without seams.
SeamJobHandler = Callable[[DbSession, Job, PlatformAdapter, "Seams"], object]
DEFAULT_SEAM_HANDLERS: dict[str, SeamJobHandler] = {
    "bulk": run_bulk_job,
    # The watch tick needs the model gateway (the flesh-out turn), the blob store (draft bodies)
    # and the source-fetch seam (the one re-read) — all three ride on ``Seams``.
    "watch": run_watch_job,
}

#: How an adapter is built for a job's store — ``(platform, budget) -> adapter``.
AdapterFactory = Callable[[str, RateBudget], PlatformAdapter]
#: How a per-store rate budget is minted for a job run.
BudgetFactory = Callable[[], RateBudget]


def _default_adapter_factory(platform: str, budget: RateBudget) -> PlatformAdapter:
    return build_adapter(platform, budget=budget)


class Worker:
    """Consumes the job queue for one instance's engine.

    ``adapter_factory`` / ``budget_factory`` are injectable so tests can drive a known adapter and
    a known rate budget; production uses the registry and :func:`pdpd.adapters.budgets.
    fan_out_budget` — a real, depleting per-claim budget, because the bulk fan-out is precisely the
    caller spec 04 §1 puts behind one. Every handler already treats exhaustion as *slow down*
    (park with the cursor, resume after the cooldown), so a budget that can actually run out is a
    working throttle rather than a decoration. The real per-platform token bucket drops in behind
    the same seam.
    """

    def __init__(
        self,
        engine: Engine,
        *,
        seams: Seams | None = None,
        kinds: Sequence[str] = DEFAULT_KINDS,
        handlers: dict[str, JobHandler] | None = None,
        seam_handlers: dict[str, SeamJobHandler] | None = None,
        adapter_factory: AdapterFactory = _default_adapter_factory,
        budget_factory: BudgetFactory = fan_out_budget,
        lease_seconds: int = queue.DEFAULT_LEASE_SECONDS,
        cooldown_seconds: int = queue.DEFAULT_COOLDOWN_SECONDS,
        max_attempts: int = queue.DEFAULT_MAX_ATTEMPTS,
    ) -> None:
        self._maker: sessionmaker[DbSession] = build_sessionmaker(engine)
        self._seams = seams  # blobs + model for the style/dimensions phase; None → phase off
        self._kinds = tuple(kinds)
        self._handlers = handlers if handlers is not None else dict(DEFAULT_HANDLERS)
        self._seam_handlers = (
            seam_handlers if seam_handlers is not None else dict(DEFAULT_SEAM_HANDLERS)
        )
        self._adapter_factory = adapter_factory
        self._budget_factory = budget_factory
        self._lease = lease_seconds
        self._cooldown = cooldown_seconds
        self._max_attempts = max_attempts
        self._stop = threading.Event()

    @property
    def kinds(self) -> tuple[str, ...]:
        """The job kinds this worker claims."""
        return self._kinds

    # --- one tick --------------------------------------------------------------------------
    def run_once(self) -> bool:
        """Claim and process at most one job. Returns ``True`` iff a job was claimed.

        When nothing is claimable, any paused jobs past their cooldown are reactivated so a
        rate-budget backoff eventually resumes.
        """
        with self._maker() as db:
            job = queue.claim_job(db, kinds=self._kinds, lease_seconds=self._lease)
            if job is None:
                queue.reactivate_paused_jobs(db, kinds=self._kinds, cooldown_seconds=self._cooldown)
                db.commit()
                return False
            db.commit()  # make the claim durable and release the FOR UPDATE row lock
            job_id = job.id

        outcome: object = None
        kind: str | None = None
        with self._maker() as db:
            job = db.get(Job, job_id)
            if job is None:  # pragma: no cover - a claimed job cannot vanish
                return True
            kind = job.kind
            try:
                adapter = self._adapter_for(db, job)
                outcome = self._dispatch(db, job, adapter)
            except Exception as exc:  # noqa: BLE001 — a handler crash must not kill the worker
                db.rollback()
                self._account_failure(job_id, exc)
        self._maybe_learn_dimensions(job_id, kind, outcome)
        return True

    def _dispatch(self, db: DbSession, job: Job, adapter: PlatformAdapter) -> object:
        """Route a claimed job to its handler — seam-taking handlers get the instance's seams."""
        seam_handler = self._seam_handlers.get(job.kind)
        if seam_handler is not None:
            if self._seams is None:
                raise LookupError(
                    f"job kind {job.kind!r} needs the instance seams; this worker has none"
                )
            return seam_handler(db, job, adapter, self._seams)
        return self._handlers[job.kind](db, job, adapter)

    def _maybe_learn_dimensions(self, job_id: uuid.UUID, kind: str | None, outcome: object) -> None:
        """After a completed catalog ingest, learn the store's CSS + template + dimensions map.

        Runs only when the worker was given seams (blobs + model) and only for a ``succeeded``
        ingest of a full/reconcile mode. Fully isolated from the ingest job's own accounting: it
        runs in its own session and a failure here is logged, never charged back to the (already
        committed, succeeded) ingest job.
        """
        if self._seams is None or kind != "ingest":
            return
        if getattr(outcome, "state", None) != "succeeded":
            return
        with self._maker() as db:
            job = db.get(Job, job_id)
            if job is None:  # pragma: no cover
                return
            mode = str((job.payload or {}).get("mode", "full"))
            if mode not in _DIMENSIONS_LEARN_MODES:
                return
            try:
                from pdpd.catalog.style_dimensions import run_style_and_dimensions

                adapter = self._adapter_for(db, job)
                run_style_and_dimensions(
                    db, job.store_id, adapter, self._seams.blobs, self._seams.model
                )
                db.commit()
            except Exception as exc:  # noqa: BLE001 — never corrupt a succeeded ingest
                db.rollback()
                print(
                    f"pdpd worker: style/dimensions learn failed for job {job_id}: "
                    f"{type(exc).__name__}: {exc}",
                    flush=True,
                )

    def _adapter_for(self, db: DbSession, job: Job) -> PlatformAdapter:
        store = db.get(Store, job.store_id)
        if store is None:  # pragma: no cover - a job's store FK guarantees this
            raise LookupError(f"job {job.id} references a missing store {job.store_id}")
        return self._adapter_factory(store.platform, self._budget_factory())

    def _account_failure(self, job_id: uuid.UUID, exc: Exception) -> None:
        """A handler crashed: park the job as ``failed`` once attempts are exhausted, else leave
        it ``running`` for the lease to reclaim (its last committed page is intact)."""
        with self._maker() as db:
            job = db.get(Job, job_id)
            if job is None:  # pragma: no cover
                return
            if (job.attempts or 0) >= self._max_attempts:
                queue.fail_job(db, job, error=f"{type(exc).__name__}: {exc}")
            db.commit()

    # --- loop ------------------------------------------------------------------------------
    def run_forever(self, *, poll_interval: float = 1.0) -> None:  # pragma: no cover - loop
        """Process jobs until :meth:`stop` is called, sleeping ``poll_interval`` when idle."""
        while not self._stop.is_set():
            did_work = self.run_once()
            if not did_work:
                self._stop.wait(poll_interval)

    def stop(self) -> None:  # pragma: no cover - loop control
        self._stop.set()


# --- worker-mode entry (attach to a running instance) --------------------------------------
@dataclass
class WorkerAttachment:
    """A worker's handle on a running instance: its engine + seams (loopback TCP to the cluster)."""

    config: InstanceConfig
    engine: Engine
    seams: Seams


def attach(config: InstanceConfig) -> WorkerAttachment:
    """Attach to an already-running instance's cluster — no lock, no cluster start.

    Worker mode does not own the instance (the API process does); it only needs a connection to
    the same Postgres. It connects as the same least-privilege runtime role the API serves under
    (:data:`pdpd.db.roles.APP_ROLE`, D-008) — the role and its keyring password are provisioned by
    the owning API process's :func:`pdpd.runtime.bring_up`, so the worker only reads them.
    """
    from pdpd.runtime import make_engine
    from pdpd.seams import build_seams

    seams = build_seams(config)
    engine = make_engine(config, seams)
    return WorkerAttachment(config=config, engine=engine, seams=seams)


def run_worker(config: InstanceConfig, *, poll_interval: float = 1.0) -> int:  # pragma: no cover
    """Attach to the instance and run the worker loop until interrupted (the ``--worker`` mode)."""
    attachment = attach(config)
    worker = Worker(attachment.engine, seams=attachment.seams)
    print(
        f"pdpd worker attached: {config.data_dir}\n"
        f"  db   {config.host}:{config.db_port}\n"
        f"  handling: {', '.join(worker.kinds)}",
        flush=True,
    )
    try:
        worker.run_forever(poll_interval=poll_interval)
    except KeyboardInterrupt:
        worker.stop()
    finally:
        attachment.engine.dispose()
    return 0


__all__ = [
    "DEFAULT_KINDS",
    "DEFAULT_HANDLERS",
    "DEFAULT_SEAM_HANDLERS",
    "Worker",
    "WorkerAttachment",
    "attach",
    "run_worker",
]
