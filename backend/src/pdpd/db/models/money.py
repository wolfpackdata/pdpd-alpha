"""Money & usage models (spec 03 §5, migration ``0018``) — the ledger, the caps, the purchase.

``usage_event`` (the metering *stream*) already lives in :mod:`pdpd.db.models.usage`. This module
lands the three tables money itself needs, and each carries one property the database enforces so
the application cannot be the only thing standing between a merchant and a wrong bill:

* **``credit_ledger`` is append-only, and credits never expire.** Append-only is a trigger
  (``credit_ledger_is_append_only``), not a convention: ``UPDATE`` and ``DELETE`` raise at the
  database, so a balance can only ever be re-derived by adding rows. There is **no expiry column
  and no expiry trigger** — deliberately (spec 03 §5, planning 05 §4: *"credits never expire"* is
  a ruled promise, and the way to keep a promise like that is to have nowhere to write the date).

* **A published version is debited exactly once.** ``uq_credit_ledger_meter_version`` is a partial
  unique index on ``(store_id, version_id) WHERE kind = 'meter_debit'``. A resumed run, a retried
  job, or two workers racing cannot produce a second debit for a version: the second INSERT fails.
  Together with ``bulk_page_outcome``'s ``(bulk_run_id, pdp_id)`` anchor and the fact that the
  debit commits **in the same transaction as the version**
  (:func:`pdpd.stores.publish.publish_pdp`), that is the *never zero, never two* invariant
  expressed three times over — in the outcome row, in the transaction boundary, and here.

* **Caps are never null and never zero.** ``spend_cap`` has CHECKs on both columns and one row per
  store. Removing a cap is ``caps_removed``, an explicit boolean act (spec 03 §5: *"removal is an
  explicit flag"*) — never a null, never a zero, and never an implicit consequence of anything.

* **A payment is applied once.** ``credit_purchase.provider_event_id`` is unique per provider, so
  a webhook replay — Stripe retries deliveries by design — credits the ledger exactly once.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk

#: The ledger entry kinds of spec 03 §5. Signed: ``purchase`` / ``allotment`` / ``rebate`` /
#: ``adjustment`` may be positive, ``meter_debit`` is always negative (a CHECK says so).
CREDIT_LEDGER_KIND = sa.Enum(
    "purchase",
    "allotment",
    "meter_debit",
    "rebate",
    "adjustment",
    name="credit_ledger_kind",
)

#: A credit purchase's lifecycle. ``pending`` is a checkout session that exists; ``completed`` is
#: one whose payment the provider confirmed and whose ledger entry therefore exists.
CREDIT_PURCHASE_STATUS = sa.Enum("pending", "completed", "cancelled", name="credit_purchase_status")

METER_DEBIT = "meter_debit"
PURCHASE = "purchase"
REBATE = "rebate"
ALLOTMENT = "allotment"
ADJUSTMENT = "adjustment"


class CreditLedgerEntry(Base):
    """One signed movement of credit (spec 03 §5). **Balance is the sum of these rows.**

    There is no balance column anywhere in pdpd on purpose: a stored balance is a second source of
    truth that can disagree with the ledger, and the disagreement is always discovered by a
    merchant. ``entry_micros`` is micro-USD (:mod:`pdpd.billing.money`) and is never zero — a
    movement of nothing is not a fact worth a row, and the CHECK keeps the ledger from
    accumulating them.

    The optional references are the audit trail the Usage dashboard and the forecast-vs-actual
    reconciliation read: ``version_id`` on a ``meter_debit`` names the exact published version the
    charge is for, and ``bulk_run_id`` groups a run's charges so a run's bill can be reconciled
    against the run's own outcome ledger.
    """

    __tablename__ = "credit_ledger"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    #: Signed micro-USD. Negative debits the store, positive credits it.
    entry_micros: Mapped[int] = mapped_column(sa.BigInteger, nullable=False)
    kind: Mapped[str] = mapped_column(CREDIT_LEDGER_KIND, nullable=False)

    #: The unit price this entry was computed at, and how many units — recorded so an invoice line
    #: can be re-derived from the row rather than from today's price table. A price change must
    #: never restate an old charge.
    unit_price_micros: Mapped[int | None] = mapped_column(sa.BigInteger)
    quantity: Mapped[int | None] = mapped_column(sa.Integer)

    bulk_run_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("bulk_run.id"), index=True)
    version_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("pdp_version.id"))
    #: The provider's reference for a purchase (the Stripe event id), or a run-scoped reason for a
    #: rebate. Free text because it is provenance, not a key.
    reference: Mapped[str | None] = mapped_column(sa.String(255))
    memo: Mapped[str | None] = mapped_column(sa.Text)
    attributes: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )

    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        # A movement of zero is not a movement.
        sa.CheckConstraint("entry_micros <> 0", name="ck_credit_ledger_nonzero"),
        # The meter only ever debits, and only ever against a version it can name. Both halves
        # matter: a positive "debit" would be a refund hiding in the meter, and a debit with no
        # version is a charge nobody can point at a published page.
        sa.CheckConstraint(
            "kind <> 'meter_debit' OR (entry_micros < 0 AND version_id IS NOT NULL)",
            name="ck_credit_ledger_meter_debit_shape",
        ),
        # ONE DEBIT PER PUBLISHED VERSION. The structural half of "never zero, never two".
        sa.Index(
            "uq_credit_ledger_meter_version",
            "store_id",
            "version_id",
            unique=True,
            postgresql_where=sa.text("kind = 'meter_debit'"),
        ),
        # At most one rebate per run. Nothing in pdpd writes a ``rebate`` row today — the
        # confidence sample is never settled, because a sampled page is never billed in the first
        # place (spec 01 §12.7, :mod:`pdpd.stores.bulk_sample`). The index is here so that if a
        # rebate against a run is ever written, it can only be written once; it is a structural
        # guard on a kind with no writer, not a description of money that moves.
        sa.Index(
            "uq_credit_ledger_run_rebate",
            "bulk_run_id",
            unique=True,
            postgresql_where=sa.text("kind = 'rebate' AND bulk_run_id IS NOT NULL"),
        ),
        # ONE MONTHLY USAGE REBATE PER STORE PER MONTH (migration 0020). The rebate writer
        # (:mod:`pdpd.stores.rebate`) is store-scoped, not run-scoped, so the run-rebate index above
        # does not see it; ``reference`` holds the awarded month (``usage-rebate:YYYY-MM``) and this
        # partial unique index makes a second award for that store and month fail at the database.
        # *Never zero, never two*, moved to the rebate.
        sa.Index(
            "uq_credit_ledger_store_month_rebate",
            "store_id",
            "reference",
            unique=True,
            postgresql_where=sa.text(
                "kind = 'rebate' AND bulk_run_id IS NULL AND reference IS NOT NULL"
            ),
        ),
        # The cap read: today's / this month's metered spend for a store, an index scan.
        sa.Index("ix_credit_ledger_store_kind_at", "store_id", "kind", "created_at"),
    )


class SpendCap(Base):
    """A store's daily + monthly brake (spec 03 §5, spec 01 §15).

    *"The user's brake, never modeled as a revenue ceiling"* — so the row exists for every store
    that spends, is seeded from the tier defaults, and is adjustable by the user. Both columns are
    NOT NULL with a ``> 0`` CHECK: there is no representable "no cap" value. Removing the caps is
    ``caps_removed``, a deliberate act that is recorded with who did it and when, because a
    merchant who turns off their own brake should be able to see that they did.
    """

    __tablename__ = "spend_cap"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, unique=True
    )
    daily_micros: Mapped[int] = mapped_column(sa.BigInteger, nullable=False)
    monthly_micros: Mapped[int] = mapped_column(sa.BigInteger, nullable=False)
    #: The explicit-flag removal of spec 03 §5. Never a null cap, never a zero cap.
    caps_removed: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.false()
    )
    removed_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"))
    removed_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"))
    updated_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.CheckConstraint("daily_micros > 0", name="ck_spend_cap_daily_positive"),
        sa.CheckConstraint("monthly_micros > 0", name="ck_spend_cap_monthly_positive"),
        sa.CheckConstraint(
            "monthly_micros >= daily_micros", name="ck_spend_cap_monthly_not_below_daily"
        ),
        sa.CheckConstraint(
            "caps_removed = false OR removed_at IS NOT NULL",
            name="ck_spend_cap_removal_is_recorded",
        ),
    )


class CreditPurchase(Base):
    """One pre-buy of credits through the payment provider (planning 05 §4, spec 03 §5).

    The row is created when the checkout session is created (``pending``) and completed by the
    provider's webhook. ``provider_event_id`` is unique per provider: **the webhook's idempotency
    anchor**. Stripe retries deliveries as a matter of policy, so "credited twice" is not an
    unlikely race — it is the provider's normal behaviour, and the unique constraint is what makes
    the second delivery a no-op instead of free money.

    ``ledger_entry_id`` is the entry the completion appended: present exactly when ``completed``,
    so the purchase and the credit can never be believed to disagree.
    """

    __tablename__ = "credit_purchase"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"))
    provider: Mapped[str] = mapped_column(sa.String(32), nullable=False)
    #: The provider's checkout-session reference. Unique per provider — one purchase per session.
    provider_session_id: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    #: The provider's *event* id that completed this purchase. Unique per provider; NULL until the
    #: webhook lands, which is what makes the uniqueness the replay guard.
    provider_event_id: Mapped[str | None] = mapped_column(sa.String(255))
    status: Mapped[str] = mapped_column(CREDIT_PURCHASE_STATUS, nullable=False)
    #: What the merchant pays, and the credit it buys at the pre-buy discount. Both recorded at
    #: session creation so the completion cannot re-price a purchase after the fact.
    amount_micros: Mapped[int] = mapped_column(sa.BigInteger, nullable=False)
    credit_micros: Mapped[int] = mapped_column(sa.BigInteger, nullable=False)
    #: Whether the provider was in test mode. Recorded per purchase: until go-live every row must
    #: read ``true``, and a row that does not is visible rather than inferred.
    live_mode: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.false())
    ledger_entry_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("credit_ledger.id"))
    checkout_url: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[dt.datetime] = created_at()
    completed_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))

    __table_args__ = (
        sa.UniqueConstraint(
            "provider", "provider_session_id", name="uq_credit_purchase_provider_session"
        ),
        sa.Index(
            "uq_credit_purchase_provider_event",
            "provider",
            "provider_event_id",
            unique=True,
            postgresql_where=sa.text("provider_event_id IS NOT NULL"),
        ),
        sa.CheckConstraint("amount_micros > 0", name="ck_credit_purchase_amount_positive"),
        sa.CheckConstraint("credit_micros > 0", name="ck_credit_purchase_credit_positive"),
        # A completed purchase has its credit in the ledger. Nothing else may claim completion.
        sa.CheckConstraint(
            "status <> 'completed' OR (ledger_entry_id IS NOT NULL AND completed_at IS NOT NULL)",
            name="ck_credit_purchase_completed_has_entry",
        ),
    )
