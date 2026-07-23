"""The pre-run cost forecast, its three doors, and the forecast-vs-actual reconciliation.

Spec 01 §12.4 and §15. Two requirements shape every line here:

* **"The bulk pre-flight estimate and the cap forecast are the same numbers."** They are the same
  number because they are the same call: :func:`pdpd.billing.pricing.charge_micros`, which the
  meter also calls once per page. This module never multiplies a price by a count itself.
* **"A cap breach is predicted, never hit."** The prediction is :func:`forecast_run`; the
  enforcement that makes it true is in :mod:`pdpd.workers.bulk_publish`, which stops the run one
  page *before* the cap. Both read the same headroom from the same ledger, so the forecast the
  user decided against is the forecast the run obeys.

**What is billable.** The meter's unit is one PDP successfully published in a bulk run, so the
forecast's page count is the plan's pages minus two measured exclusions: pages this run has
already settled (a resumed run must not re-forecast work it has done) and the **evidence page**,
which the run publishes nothing to — it already carries the copy a human published and verified by
hand, so there is no publish here to bill for. (That hand publish wrote no ledger row of its own
either: hand publishing is paid for by the subscription, and only a bulk run's pages are metered —
asserted in ``test_m4_versions.py``. The meter's unit is *one PDP published in a bulk run*, not one
PDP published.) Both exclusions are counted from rows, never assumed.

The forecast is deliberately an **upper bound on the plan, not a prediction of outcomes**: pdpd
does not know which pages will be skipped, flagged or judged-blocked until it reads them, and a
forecast that guessed a skip rate would be stating a number it did not measure. So the user is
shown "at most this much", and the reconciliation afterwards shows what it actually was and names
the difference.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy.orm import Session as DbSession

from pdpd.billing import pricing
from pdpd.billing.money import format_usd
from pdpd.db.models.bulk import BulkBucketMember, BulkPageOutcome, BulkRun
from pdpd.db.models.money import CreditLedgerEntry
from pdpd.stores import bulk_sample as sample_service
from pdpd.stores import credits as credit_service

__all__ = [
    "PRE_BUY",
    "RUN_TO_CAP",
    "SAVE_FOR_APPROVAL",
    "Door",
    "RunForecast",
    "RunReconciliation",
    "billable_plan_pages",
    "forecast_run",
    "reconcile_run",
]

#: The three doors of spec 01 §12.4, named once so the API, the UI and the tests agree.
PRE_BUY = "pre_buy"
RUN_TO_CAP = "run_to_cap"
SAVE_FOR_APPROVAL = "save_for_approval"


@dataclass(frozen=True)
class Door:
    """One of the three ways out of a predicted breach (spec 01 §12.4).

    Every field is a measured number or a sentence built from measured numbers. ``available`` is
    the honesty flag: *"run to the cap"* is not offered when the cap has no room for even one
    page, because a door that leads nowhere is not a choice.
    """

    kind: str
    available: bool
    headline: str
    #: Pages this door lets the run publish now (``None`` where the door is not about pages).
    pages_now: int | None = None
    #: Pages that would be handed back as a saved bulk action (``None`` likewise).
    pages_remaining: int | None = None
    #: For :data:`PRE_BUY`: the credit needed and what it costs at the 25%-off pre-buy price.
    #: ``credit_needed_micros`` is ``forecast − headroom``, and that is the same quantity as the
    #: credit to buy rather than a coincidence: credit bought inside a cap window raises that
    #: window's ceiling by what was bought (:class:`pdpd.stores.credits.CapStatus`), so buying
    #: this number is exactly what closes this shortfall.
    credit_needed_micros: int | None = None
    price_micros: int | None = None


@dataclass(frozen=True)
class RunForecast:
    """What this run will cost at most, measured against the store's caps and balance."""

    run_id: uuid.UUID
    store_id: uuid.UUID
    tier: str | None
    #: Pages the meter can bill for — the plan, minus settled pages, minus the evidence page.
    billable_pages: int
    #: Plan size and the two exclusions, carried so the page count is auditable, not asserted.
    plan_pages: int
    already_settled_pages: int
    evidence_page_excluded: bool
    unit_price_micros: int
    forecast_micros: int
    #: Pages the confidence sample will hand over free (:func:`bulk_sample.sample_target`) and
    #: what the run costs if it hands over that many. The pair is stated rather than folded
    #: together: ``forecast_micros`` is the **ceiling** — the number the cap is enforced against,
    #: because a forecast that assumed a discount could under-predict a breach — and
    #: ``forecast_after_sample_micros`` is the floor the merchant will not be billed below.
    sample_budget_pages: int
    forecast_after_sample_micros: int
    spend: credit_service.StoreSpend
    breach_predicted: bool
    #: Which cap is predicted to break first — ``"daily"``, ``"monthly"``, or ``None``.
    binding_cap: str | None
    pages_before_cap: int | None
    doors: tuple[Door, ...]

    @property
    def forecast_display(self) -> str:
        return format_usd(self.forecast_micros)


def billable_plan_pages(db: DbSession, *, run: BulkRun) -> tuple[int, int, int, bool]:
    """``(billable, plan_pages, already_settled, evidence_excluded)`` — all four counted.

    Walks the **persisted plan** (``bulk_bucket_member``), never a fresh re-resolution of the
    selection rule: unit 1 established that a started run's plan is the subset of the approved
    snapshot the human signed off on, and a forecast taken against a re-resolution would be a
    forecast for a different run than the one that will publish.
    """
    plan_ids = set(
        db.scalars(
            sa.select(BulkBucketMember.pdp_id).where(BulkBucketMember.bulk_run_id == run.id)
        ).all()
    )
    plan_pages = len(plan_ids)
    settled = set(
        db.scalars(
            sa.select(BulkPageOutcome.pdp_id).where(BulkPageOutcome.bulk_run_id == run.id)
        ).all()
    )
    remaining = plan_ids - settled
    evidence_excluded = run.exemplar_pdp_id is not None and run.exemplar_pdp_id in remaining
    billable = len(remaining) - (1 if evidence_excluded else 0)
    return billable, plan_pages, len(plan_ids & settled), evidence_excluded


def _doors(
    *,
    tier: str | None,
    billable_pages: int,
    forecast_micros: int,
    spend: credit_service.StoreSpend,
    pages_before_cap: int,
) -> tuple[Door, ...]:
    """Build the three doors from measured numbers — in the order §12.4 states them.

    **The headlines are the merchant's words, and are rendered verbatim** on the forecast screen
    (``ForecastDoors.tsx``), exactly as ``BucketPlan.announcement`` is on the ordering screen. So
    the same rule holds here as there: no word from pdpd's own machinery, and one register across
    the whole screen — *"your spending limit"*, not "your cap"; *"a saved setup"*, not "a saved
    bulk action" (issue #86). It is guarded on both sides — a rendered-DOM sweep in the SPA and
    ``test_the_forecast_door_headlines_are_written_in_merchant_words`` over these strings — because
    a passthrough is only safe while nothing rewrites the string underneath it (that is #78's B-1).

    The pre-buy door's headline states an **outcome**, so the outcome has to be one pdpd produces:
    the shortfall it quotes is measured against the same headroom the worker checks before every
    page, and credit bought inside the window raises that headroom by what was bought
    (:class:`pdpd.stores.credits.CapStatus`). Buy the quoted credit, re-forecast, and the breach is
    gone — which is asserted end to end, purchase and run included, by
    ``test_the_pre_buy_door_delivers_the_run_it_promises``.
    """
    headroom = spend.headroom_micros or 0
    shortfall = max(0, forecast_micros - headroom)
    price = pricing.pre_buy_price_micros(shortfall)
    remaining = max(0, billable_pages - pages_before_cap)
    return (
        Door(
            kind=PRE_BUY,
            available=shortfall > 0,
            headline=(
                f"Pre-buy {format_usd(shortfall)} of credit for {format_usd(price)} "
                f"(25% off) — it covers this run against your spending limit, so all "
                f"{billable_pages} pages run now."
            ),
            credit_needed_micros=shortfall,
            price_micros=price,
            pages_now=billable_pages,
            pages_remaining=0,
        ),
        Door(
            kind=RUN_TO_CAP,
            available=pages_before_cap > 0,
            headline=(
                f"Run {pages_before_cap} of {billable_pages} pages now, up to your spending "
                f"limit — the remaining {remaining} come back as a saved setup."
            ),
            pages_now=pages_before_cap,
            pages_remaining=remaining,
        ),
        Door(
            kind=SAVE_FOR_APPROVAL,
            available=True,
            headline=(
                f"Save this run as it stands and come back — {billable_pages} pages, "
                f"at most {format_usd(forecast_micros)}, nothing published and nothing billed."
            ),
            pages_now=0,
            pages_remaining=billable_pages,
        ),
    )


def forecast_run(db: DbSession, *, run: BulkRun, now: dt.datetime | None = None) -> RunForecast:
    """Forecast this run against the store's caps — the pre-run screen of spec 01 §12.4.

    The number is ``charge_micros(tier, billable_pages)``: the same function, with the same tier,
    that the meter will call once per page. A breach is predicted when the forecast exceeds the
    tighter of the two caps' remaining headroom; ``pages_before_cap`` is how many whole pages that
    headroom pays for, and it is the number the run will actually stop at.
    """
    billable, plan_pages, settled, evidence_excluded = billable_plan_pages(db, run=run)
    spend = credit_service.store_spend(db, store_id=run.store_id, now=now)
    forecast_micros = pricing.charge_micros(spend.tier, billable)
    sample_budget = min(sample_service.sample_target(plan_pages), billable)
    after_sample = pricing.charge_micros(spend.tier, billable - sample_budget)

    if spend.caps_removed:
        # The merchant took their own brake off (a deliberate, recorded act). pdpd predicts no
        # breach because there is no cap to breach — it does not invent one.
        return RunForecast(
            run_id=run.id,
            store_id=run.store_id,
            tier=spend.tier,
            billable_pages=billable,
            plan_pages=plan_pages,
            already_settled_pages=settled,
            evidence_page_excluded=evidence_excluded,
            unit_price_micros=spend.unit_price_micros,
            forecast_micros=forecast_micros,
            sample_budget_pages=sample_budget,
            forecast_after_sample_micros=after_sample,
            spend=spend,
            breach_predicted=False,
            binding_cap=None,
            pages_before_cap=None,
            doors=(),
        )

    daily_left = spend.daily.headroom_micros
    monthly_left = spend.monthly.headroom_micros
    binding = "daily" if daily_left <= monthly_left else "monthly"
    pages_before_cap = pricing.pages_affordable(spend.tier, min(daily_left, monthly_left))
    breach = forecast_micros > min(daily_left, monthly_left)
    return RunForecast(
        run_id=run.id,
        store_id=run.store_id,
        tier=spend.tier,
        billable_pages=billable,
        plan_pages=plan_pages,
        already_settled_pages=settled,
        evidence_page_excluded=evidence_excluded,
        unit_price_micros=spend.unit_price_micros,
        forecast_micros=forecast_micros,
        sample_budget_pages=sample_budget,
        forecast_after_sample_micros=after_sample,
        spend=spend,
        breach_predicted=breach,
        binding_cap=binding if breach else None,
        pages_before_cap=min(pages_before_cap, billable),
        doors=(
            _doors(
                tier=spend.tier,
                billable_pages=billable,
                forecast_micros=forecast_micros,
                spend=spend,
                pages_before_cap=min(pages_before_cap, billable),
            )
            if breach
            else ()
        ),
    )


@dataclass(frozen=True)
class RunReconciliation:
    """Forecast against actual, **both read from rows** (spec 01 §12.4, §12.9).

    The actual side is the **credit ledger**, not the run's stored totals: the ledger is where the
    money is, and a reconciliation that read a counter would be checking pdpd's bookkeeping
    against itself. ``published_pages`` comes from ``bulk_page_outcome`` — the run's own per-page
    record — so two independent sources are compared rather than one being derived from the
    other. ``agrees`` is that comparison, and it is an exact identity:

        published pages = billed pages + sampled pages + (1 if the evidence page was carried)

    Every published page is either billed once, or in the confidence sample (which bills nothing —
    spec 01 §12.7), or the evidence page the human published by hand before the run began. There
    is no fourth case, which is why an inequality here is a defect rather than a rounding note.

    It holds for a **stopped** run too, and that is the interesting case: a user stop lets the
    page already in flight finish, so the run's stored counts are reconciled from
    ``bulk_page_outcome`` afterwards (:func:`pdpd.workers.bulk_publish._reconcile_stopped_totals`).
    Both sides of this comparison are therefore counted after that page landed, and a stopped run
    that billed for a page its totals had not yet counted shows up here as a disagreement.
    """

    run_id: uuid.UUID
    run_state: str
    #: The ceiling the user was shown before the run: every page of the approved plan, billed.
    forecast_micros: int
    #: The same forecast less the confidence sample the run was budgeted to give away.
    forecast_after_sample_micros: int
    #: Pages the ledger holds a ``meter_debit`` for — what was actually billed.
    billed_pages: int
    billed_micros: int
    #: Pages published into the confidence sample. They carry **no ledger row at all**; this is
    #: what they *would* have cost, stated so the free look is visible rather than invisible.
    sampled_pages: int
    sampled_value_micros: int
    #: ``published`` rows on the run's own per-page ledger.
    published_pages: int
    #: Published pages the run did not bill for — the sample plus the evidence page.
    unbilled_published_pages: int
    evidence_page_carried: bool
    #: Whether the identity above holds.
    agrees: bool
    #: The run's stored totals, for the surfaces that show them beside this.
    stored_published: int | None

    @property
    def forecast_display(self) -> str:
        return format_usd(self.forecast_micros)

    @property
    def billed_display(self) -> str:
        return format_usd(self.billed_micros)


def reconcile_run(db: DbSession, *, run: BulkRun) -> RunReconciliation:
    """Compare what was forecast for this run's plan against what its ledger actually holds.

    The forecast side is recomputed over the run's **whole approved plan** (before any page was
    settled), so it is the number the user was shown at §12.4 rather than a shrinking estimate.
    The actual side is summed from ``credit_ledger``.
    """
    plan_pages = int(
        db.scalar(
            sa.select(sa.func.count())
            .select_from(BulkBucketMember)
            .where(BulkBucketMember.bulk_run_id == run.id)
        )
        or 0
    )
    evidence_in_plan = bool(
        run.exemplar_pdp_id is not None
        and db.scalar(
            sa.select(sa.func.count())
            .select_from(BulkBucketMember)
            .where(
                BulkBucketMember.bulk_run_id == run.id,
                BulkBucketMember.pdp_id == run.exemplar_pdp_id,
            )
        )
    )
    tier = credit_service.store_tier(db, store_id=run.store_id)
    forecastable = plan_pages - (1 if evidence_in_plan else 0)
    forecast_micros = pricing.charge_micros(tier, forecastable)
    sample_budget = min(sample_service.sample_target(plan_pages), forecastable)
    after_sample = pricing.charge_micros(tier, forecastable - sample_budget)

    debits = db.execute(
        sa.select(
            sa.func.count(),
            sa.func.coalesce(sa.func.sum(CreditLedgerEntry.entry_micros), 0),
        ).where(
            CreditLedgerEntry.bulk_run_id == run.id,
            CreditLedgerEntry.kind == "meter_debit",
        )
    ).one()
    billed_pages, billed_sum = int(debits[0]), int(debits[1])

    published_pages = int(
        db.scalar(
            sa.select(sa.func.count())
            .select_from(BulkPageOutcome)
            .where(BulkPageOutcome.bulk_run_id == run.id, BulkPageOutcome.outcome == "published")
        )
        or 0
    )
    sampled_pages = int(
        db.scalar(
            sa.select(sa.func.count())
            .select_from(BulkPageOutcome)
            .where(
                BulkPageOutcome.bulk_run_id == run.id,
                BulkPageOutcome.sampled.is_(True),
            )
        )
        or 0
    )
    # The evidence page is the one published row a run never bills for: the run wrote nothing to
    # it. The hand publish that put the approved copy there wrote no ledger row either — hand
    # publishing is covered by the subscription — so this page carries no credit event at all, and
    # that is why the identity below counts it separately rather than expecting a debit for it.
    evidence_carried = bool(
        run.exemplar_pdp_id is not None
        and db.scalar(
            sa.select(sa.func.count())
            .select_from(BulkPageOutcome)
            .where(
                BulkPageOutcome.bulk_run_id == run.id,
                BulkPageOutcome.pdp_id == run.exemplar_pdp_id,
                BulkPageOutcome.outcome == "published",
            )
        )
    )
    unbilled = published_pages - billed_pages
    stored = (run.totals or {}).get("published")
    agrees = unbilled == sampled_pages + (1 if evidence_carried else 0) and (
        stored is None or int(stored) == published_pages
    )
    return RunReconciliation(
        run_id=run.id,
        run_state=run.state,
        forecast_micros=forecast_micros,
        forecast_after_sample_micros=after_sample,
        billed_pages=billed_pages,
        billed_micros=-billed_sum,
        sampled_pages=sampled_pages,
        sampled_value_micros=pricing.charge_micros(tier, sampled_pages),
        published_pages=published_pages,
        unbilled_published_pages=unbilled,
        evidence_page_carried=evidence_carried,
        agrees=agrees,
        stored_published=None if stored is None else int(stored),
    )
