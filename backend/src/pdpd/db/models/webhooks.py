"""Inbound webhook receipts (spec 06 §4, spec 01 §2).

A ``webhook_receipt`` is the idempotency + replay-safety anchor for inbound platform
webhooks: a verified delivery is recorded exactly once, keyed by its platform delivery id
(``dedupe_key``). A replayed delivery (same id) finds its row already present and is a no-op —
so the identifier index is never double-refreshed and a malicious replay changes nothing. The
signature is verified *before* a row is ever written (the adapter's ``webhooks().verify``);
this table only records deliveries that already passed verification.

The durable catalog-change work a receipt triggers lives in an enqueued ``job`` row
(``enqueued_job_id``) — the receipt records *that* a change arrived and *which* refresh job
picked it up, never the work itself.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk


class WebhookReceipt(Base):
    """One verified inbound webhook delivery, recorded once per ``(store, dedupe_key)``.

    ``dedupe_key`` is the platform's delivery id where the delivery carries one (Shopify's
    ``X-Shopify-Webhook-Id``), else a content hash of the payload — either way a retransmit of
    the same delivery collides on the unique constraint and is treated as an idempotent replay.
    """

    __tablename__ = "webhook_receipt"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    platform: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    topic: Mapped[str | None] = mapped_column(sa.String(128))
    # The dedupe key — platform delivery id, or a payload hash when none is supplied.
    dedupe_key: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    # The refresh job this delivery enqueued (or coalesced into), if any.
    enqueued_job_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("job.id"))
    received_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.UniqueConstraint("store_id", "dedupe_key", name="uq_webhook_receipt_store_dedupe"),
    )
