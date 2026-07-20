"""The worker runtime — the same codebase in worker mode (spec 02 §1-2).

Workers pull long-running work from the Postgres ``job`` queue with
``SELECT … FOR UPDATE SKIP LOCKED`` (:mod:`pdpd.workers.queue`), dispatch by ``job.kind`` to a
handler, and drive it to completion — idempotent per item, resumable via the per-item cursor,
and throttled by the per-store rate budget at the adapter seam. M1 unit 3 ships the ingest
handler (:mod:`pdpd.workers.ingest`); bulk / watch / metrics / digest handlers land in later
milestones behind the same dispatch.
"""

from __future__ import annotations
