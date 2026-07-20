"""Receiving an inbound platform webhook: verify → dedupe → enqueue (spec 06 §4).

Three properties the spec requires of every inbound webhook, in order:

1. **Signature-verified.** The delivery's HMAC is checked at the adapter seam
   (``webhooks().verify``) *before* anything is written. A bad signature is refused
   (:class:`~pdpd.adapters.errors.WebhookVerificationError`) and leaves no trace.
2. **Idempotent + replay-safe.** A verified delivery is recorded once, keyed by its platform
   delivery id (``dedupe_key``); a replay of the same delivery finds its ``webhook_receipt`` and
   is a no-op — no second refresh job, no index churn. The ``uq_webhook_receipt_store_dedupe``
   constraint is the backstop against a concurrent double-delivery.
3. **Wired to the mock.** Until go-live the mock adapter *is* the platform (standing ruling), so
   verification runs against the mock's shared secret; the flow is identical for a real adapter.

The change itself is applied by an enqueued **refresh** ingest job, coalesced onto any in-flight
ingest for the store — so a burst of webhooks collapses to one re-page, not one job each.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.errors import WebhookVerificationError
from pdpd.adapters.interface import PlatformAdapter
from pdpd.adapters.normalized import WebhookEvent
from pdpd.db.models.identity import Store
from pdpd.db.models.jobs import Job
from pdpd.db.models.webhooks import WebhookReceipt
from pdpd.workers import queue


@dataclass(frozen=True)
class WebhookResult:
    """The outcome of receiving a delivery.

    ``status`` is ``"accepted"`` (verified, first time, refresh enqueued) or ``"duplicate"`` (a
    replay of an already-recorded delivery — a no-op). ``event`` is present only on acceptance.
    """

    status: str
    receipt: WebhookReceipt
    job: Job | None
    event: WebhookEvent | None


def _dedupe_key(delivery_id: str | None, payload: bytes) -> str:
    """The delivery's dedupe key: the platform delivery id, else a payload content hash."""
    if delivery_id:
        return delivery_id
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def receive_webhook(
    db: DbSession,
    *,
    store: Store,
    adapter: PlatformAdapter,
    payload: bytes,
    signature: str,
    delivery_id: str | None = None,
) -> WebhookResult:
    """Verify, dedupe, and enqueue a refresh for one inbound catalog-change delivery.

    Raises :class:`WebhookVerificationError` on a bad signature (the caller returns 401). Does
    not commit — the caller (the request) owns the transaction.
    """
    channel = adapter.webhooks()
    if not channel.verify(payload, signature):
        raise WebhookVerificationError("webhook signature verification failed")

    key = _dedupe_key(delivery_id, payload)
    existing = db.scalar(
        select(WebhookReceipt).where(
            WebhookReceipt.store_id == store.id, WebhookReceipt.dedupe_key == key
        )
    )
    if existing is not None:
        # Replay: the delivery is already recorded — do nothing further (replay-safe).
        job = db.get(Job, existing.enqueued_job_id) if existing.enqueued_job_id else None
        return WebhookResult(status="duplicate", receipt=existing, job=job, event=None)

    event = channel.handle(payload, signature)  # normalized topic + product id
    job = queue.ensure_ingest_job(
        db,
        store_id=store.id,
        mode="refresh",
        payload={"trigger": "webhook", "topic": event.topic.value},
    )
    receipt = WebhookReceipt(
        store_id=store.id,
        platform=store.platform,
        topic=event.topic.value,
        dedupe_key=key,
        enqueued_job_id=job.id,
    )
    db.add(receipt)
    db.flush()
    return WebhookResult(status="accepted", receipt=receipt, job=job, event=event)


__all__ = ["WebhookResult", "receive_webhook"]
