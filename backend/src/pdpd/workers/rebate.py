"""The monthly usage-rebate batch — award every store the credit its closed month earned.

Issue #89, spec 01 §15. A thin driver over :func:`pdpd.stores.rebate.award_monthly_rebate`: it
resolves *which* month just closed and walks the stores, so the one-store mechanism (measure, rate,
credit, once) is the tested unit and this only chooses the month and the population.

**Idempotent by construction.** Each award is guarded by ``uq_credit_ledger_store_month_rebate``, so
re-running the batch for a month already paid credits nothing — the driver needs no cursor of its
own. That is deliberate: a scheduler that fires twice, or a re-run after a partial failure, must
never double-pay, and the guarantee lives in the database rather than in this loop remembering where
it stopped.

There is no live scheduler in this milestone; the batch is the entrypoint a cron (or an operator)
calls at month close, and the component tests drive it directly. Each store commits on its own so a
single store's failure never rolls back another's rebate.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy.orm import sessionmaker

from pdpd.billing import rebate_config
from pdpd.db.models.identity import Store
from pdpd.stores import rebate as rebate_service

__all__ = ["MonthlyRebateRun", "run_monthly_rebate_batch"]


@dataclass(frozen=True)
class MonthlyRebateRun:
    """What one batch did, counted — one tally per award outcome, plus the total credited."""

    month: str
    stores_seen: int
    credited: int
    duplicate: int
    no_rebate: int
    not_configured: int
    total_credited_micros: int


def run_monthly_rebate_batch(
    session_factory: sessionmaker,
    *,
    ladders: rebate_config.BillingLadders,
    now: dt.datetime | None = None,
) -> MonthlyRebateRun:
    """Award the just-closed month's usage rebate to every store. Commits per store.

    ``now`` (default: the current UTC instant) only selects the month — the batch always settles the
    month **before** the one containing ``now``, so it is safe to run any time after a month closes.
    """
    at = now or dt.datetime.now(dt.UTC)
    month_start = rebate_service.previous_month_start(at)
    month = rebate_service.month_key(month_start)

    tallies = {
        rebate_service.AWARD_CREDITED: 0,
        rebate_service.AWARD_DUPLICATE: 0,
        rebate_service.AWARD_NO_REBATE: 0,
        rebate_service.AWARD_NOT_CONFIGURED: 0,
    }
    total = 0
    seen = 0
    with session_factory() as db:
        store_ids = list(db.scalars(sa.select(Store.id)))

    for store_id in store_ids:
        seen += 1
        with session_factory() as db:
            award = rebate_service.award_monthly_rebate(
                db, store_id=store_id, ladders=ladders, month_start=month_start, now=at
            )
            tallies[award.status] = tallies.get(award.status, 0) + 1
            if award.status == rebate_service.AWARD_CREDITED:
                total += award.rebate_micros
            db.commit()

    return MonthlyRebateRun(
        month=month,
        stores_seen=seen,
        credited=tallies[rebate_service.AWARD_CREDITED],
        duplicate=tallies[rebate_service.AWARD_DUPLICATE],
        no_rebate=tallies[rebate_service.AWARD_NO_REBATE],
        not_configured=tallies[rebate_service.AWARD_NOT_CONFIGURED],
        total_credited_micros=total,
    )
