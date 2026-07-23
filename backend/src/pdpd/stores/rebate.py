"""The monthly usage rebate — measure a closed month's spend, credit back what it earned.

Spec 01 §15 (*"monthly usage rebate paid in credits"*), issue #89. This is the **only** writer of a
``rebate`` ledger row in pdpd. The mechanism, stated once:

1. **Measure** a store's metered spend over a **closed** calendar month
   (:func:`pdpd.stores.credits.metered_spend_micros` — debits only, the true amount published).
2. **Rate** it against the Ry-editable ladder (:mod:`pdpd.billing.rebate_config`). The ladder is an
   explicit placeholder in the spec, so pdpd invents nothing: an **unconfigured** ladder earns
   ``0`` and the award reports ``not_configured`` — no number, nothing for a surface to render as a
   decided price (D-023).
3. **Credit** the rebate as a ``rebate`` row, **dated now** (the award moment, in the live month) so
   it *funds the live window's ceiling exactly as a purchased credit does* (issue #89,
   :class:`pdpd.stores.credits.CapStatus`) — while its ``reference`` names the *closed* month it was
   earned for. Idempotent: ``uq_credit_ledger_store_month_rebate`` makes a second award for the same
   store and month impossible, so a re-run credits **exactly once**.

**Why funding, not a refund of the earned month.** A usage rebate is a reward the merchant spends
going forward, not a retroactive discount on a month already billed. Dating it now lets it lift the
cap the merchant is publishing against this month; keeping ``metered_spend`` unnetted (the earned
month's *"spent"* is unchanged) keeps the books honest about what was actually charged. The credit
never expires — it is a ledger row, and nothing on the ledger can carry an expiry.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy.orm import Session as DbSession

from pdpd.billing import rebate_config
from pdpd.billing.money import format_usd
from pdpd.db.models.money import CreditLedgerEntry
from pdpd.stores import credits as credit_service

__all__ = [
    "REBATE_REFERENCE_PREFIX",
    "AWARD_CREDITED",
    "AWARD_DUPLICATE",
    "AWARD_NO_REBATE",
    "AWARD_NOT_CONFIGURED",
    "RebateAward",
    "month_key",
    "previous_month_start",
    "award_monthly_rebate",
]

#: The ``reference`` prefix that makes a rebate row self-identifying and its month the idempotency
#: key. ``usage-rebate:2026-03`` is *the March 2026 usage rebate for this store*.
REBATE_REFERENCE_PREFIX = "usage-rebate:"

#: Award outcomes — codes, never sentences (D-023). The client turns one into merchant copy.
AWARD_CREDITED = "credited"
AWARD_DUPLICATE = "duplicate"
#: The ladder is configured, but this month's spend earned no rebate (below the first rung, or no
#: spend). A true measured zero, distinct from "no program exists".
AWARD_NO_REBATE = "no_rebate"
#: No rebate ladder is configured. There is **no rate** — the placeholder is never materialised.
AWARD_NOT_CONFIGURED = "not_configured"


@dataclass(frozen=True)
class RebateAward:
    """The result of one store-month rebate — every field measured or a code, none rendered prose.

    ``rate_bps`` and ``rebate_micros`` are ``0`` whenever ``status`` is not :data:`AWARD_CREDITED`
    /:data:`AWARD_DUPLICATE`; a client must not present a rate for a ``not_configured`` award,
    because there is none.
    """

    status: str
    store_id: uuid.UUID
    #: The closed month the rebate is *for*, ``YYYY-MM``.
    month: str
    measured_spend_micros: int
    rate_bps: int
    rebate_micros: int
    entry_id: uuid.UUID | None = None

    def payload(self) -> dict:
        """The wire shape: codes and measured numbers only."""
        body = {
            "status": self.status,
            "store_id": str(self.store_id),
            "month": self.month,
            "measured_spend_micros": self.measured_spend_micros,
            "measured_spend_display": format_usd(self.measured_spend_micros),
            "rebate_micros": self.rebate_micros,
            "rebate_display": format_usd(self.rebate_micros),
        }
        # The rate is a decided number only where one applied; on an unconfigured program there is
        # no rate to state, so the key is absent rather than zero-as-a-price.
        if self.status in (AWARD_CREDITED, AWARD_DUPLICATE, AWARD_NO_REBATE):
            body["rate_bps"] = self.rate_bps
        return body


def month_key(month_start: dt.datetime) -> str:
    """``YYYY-MM`` for a month's first instant."""
    return month_start.strftime("%Y-%m")


def previous_month_start(now: dt.datetime) -> dt.datetime:
    """The first instant of the calendar month **before** the one containing ``now`` (UTC).

    The month a rebate job run at any point in the live month is settling: the one that just closed.
    """
    this_month_start, _ = credit_service.month_window(now)
    return credit_service.month_window(this_month_start - dt.timedelta(seconds=1))[0]


def _existing_award(
    db: DbSession, *, store_id: uuid.UUID, reference: str
) -> CreditLedgerEntry | None:
    return db.scalar(
        sa.select(CreditLedgerEntry).where(
            CreditLedgerEntry.store_id == store_id,
            CreditLedgerEntry.kind == "rebate",
            CreditLedgerEntry.bulk_run_id.is_(None),
            CreditLedgerEntry.reference == reference,
        )
    )


def award_monthly_rebate(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    ladders: rebate_config.BillingLadders,
    month_start: dt.datetime,
    now: dt.datetime | None = None,
) -> RebateAward:
    """Award (or preview the refusal of) the usage rebate a store earned in the month at
    ``month_start``. **Flushed, not committed** — the caller owns the transaction.

    ``month_start`` must be the first instant of a **closed** month; ``now`` is the award moment,
    the live month, which is the window the credit funds — defaulting to the database's ``now()``.
    ``reference`` carries ``month_start``'s month, so the idempotency is per earned month regardless
    of when the job runs.
    """
    start, end = credit_service.month_window(month_start)
    spend = credit_service.metered_spend_micros(db, store_id=store_id, since=start, until=end)
    month = month_key(start)
    reference = f"{REBATE_REFERENCE_PREFIX}{month}"

    if not ladders.rebate_configured:
        # No ladder means no rate exists to apply — pdpd states none.
        return RebateAward(
            status=AWARD_NOT_CONFIGURED,
            store_id=store_id,
            month=month,
            measured_spend_micros=spend,
            rate_bps=0,
            rebate_micros=0,
        )

    rate = rebate_config.rebate_rate_bps(ladders, spend_micros=spend)
    amount = rebate_config.rebate_micros(ladders, spend_micros=spend)
    existing = _existing_award(db, store_id=store_id, reference=reference)
    if existing is not None:
        # Already paid for this month — the balance is what it was (the reason a re-run is safe).
        return RebateAward(
            status=AWARD_DUPLICATE,
            store_id=store_id,
            month=month,
            measured_spend_micros=spend,
            rate_bps=rate,
            rebate_micros=int(existing.entry_micros),
            entry_id=existing.id,
        )
    if amount <= 0:
        # A measured zero: the ladder is configured, this month simply earned nothing.
        return RebateAward(
            status=AWARD_NO_REBATE,
            store_id=store_id,
            month=month,
            measured_spend_micros=spend,
            rate_bps=rate,
            rebate_micros=0,
        )

    entry = credit_service.record_rebate_credit(
        db,
        store_id=store_id,
        credit_micros=amount,
        reference=reference,
        memo=(
            f"usage rebate for {month} — {format_usd(amount)} on {format_usd(spend)} of metered "
            f"spend. Credits never expire."
        ),
        created_at=now,
    )
    return RebateAward(
        status=AWARD_CREDITED,
        store_id=store_id,
        month=month,
        measured_spend_micros=spend,
        rate_bps=rate,
        rebate_micros=amount,
        entry_id=entry.id,
    )
