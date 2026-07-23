"""The credit ledger and the spend caps — reads, and the two writes (spec 03 §5, spec 01 §15).

Everything money knows about a store is derived here from ``credit_ledger`` rows. There is no
balance column and no spend counter anywhere in pdpd: a stored total is a second source of truth,
and the merchant is always the one who finds the two disagreeing.

* :func:`balance_micros` — the sum of the ledger. That is the definition, not an implementation.
* :func:`metered_spend_micros` — what the caps are measured against: metered spend in a window,
  over ``_SPEND_KINDS``. Today that is ``meter_debit`` alone, so the figure is the true amount the
  merchant published — never netted against a payment or a reward, because *"spent this month"* is
  what pdpd charged, not a figure with credits subtracted out. (An ``adjustment`` is absent for the
  same reason — it moves the balance, not the brake.) The confidence sample needs nothing here
  either: a sampled page never has a debit in the first place (spec 01 §12.7,
  :mod:`pdpd.stores.bulk_sample`).
* :func:`funded_credit_micros` — credit that **funds a window's ceiling**, raising it by what
  arrived in the window (see :class:`CapStatus`): a pre-buy (:func:`purchased_credit_micros`) and
  a monthly usage rebate (:func:`rebate_credit_micros`). Issue #89 rules the rebate *"funds the
  ceiling exactly as a purchased credit does"*, which is why it is funding here and not a netting
  of spend: both are money the merchant may spend against their cap in the window it lands, both are
  gone from the ceiling the next window (so tomorrow the brake is back at the merchant's own number
  — D-022), and both are balance forever (credits never expire). This is the enforcement half of the
  pre-buy door: without it, credit at a predicted breach would change no decision pdpd makes.
* :func:`record_rebate_credit` — the rebate writer (:mod:`pdpd.stores.rebate`), flushed not
  committed like the debit and the purchase, so the award and its ledger row commit together.
* :func:`record_meter_debit` — the meter's only write. Flushed, never committed: the caller owns
  the transaction, because the whole point (ADR 0002 / spec 03 §5) is that the debit and the
  version commit together.
* :func:`spend_cap_for` / :func:`set_spend_caps` / :func:`remove_spend_caps` — the brake. The row
  is created from the store's tier defaults on first read, so a cap is never missing; removal is
  the explicit recorded flag and never a null or a zero.

**Windows.** "Today" and "this month" are UTC calendar windows, and that is a stated choice rather
than an oversight: the ledger's ``created_at`` is UTC, the caps are a safety brake rather than a
billing period, and a per-store timezone that nothing else in the schema carries would be a
number pdpd made up. When store-local billing periods land, they land here and nowhere else.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy.orm import Session as DbSession

from pdpd.billing import pricing
from pdpd.db.models.identity import Store
from pdpd.db.models.money import CreditLedgerEntry, SpendCap
from pdpd.entitlements import authority, catalog

__all__ = [
    "CapStatus",
    "StoreSpend",
    "store_tier",
    "balance_micros",
    "metered_spend_micros",
    "purchased_credit_micros",
    "rebate_credit_micros",
    "funded_credit_micros",
    "record_meter_debit",
    "record_purchase_credit",
    "record_rebate_credit",
    "spend_cap_for",
    "set_spend_caps",
    "remove_spend_caps",
    "store_spend",
    "day_window",
    "month_window",
]

#: The ledger kinds that constitute *metered spend* — what the merchant is shown as spent, and the
#: left-hand side of every cap comparison. Only ``meter_debit``: "spent this month" is the true
#: amount pdpd published and charged for, never netted against funding. A ``purchase`` and a
#: ``rebate`` are **funding**, not spend (:data:`_FUNDING_KINDS`), so they raise the ceiling rather
#: than lower the tally — that is how issue #89 has a rebate *"fund the ceiling exactly as a
#: purchased credit does"*. ``adjustment`` and ``allotment`` are absent: they move the balance, not
#: the brake.
_SPEND_KINDS = ("meter_debit",)

#: The ledger kinds that *fund* a window's ceiling: a completed credit pre-buy
#: (:mod:`pdpd.stores.credit_purchase`) and a monthly usage rebate (:mod:`pdpd.stores.rebate`).
#: Both are counted **per window** so the funding they add to the ceiling is gone the next window —
#: the per-window brake of D-022 / ADR 0010, which holds identically for a rebate and a purchase.
_FUNDING_KINDS = ("purchase", "rebate")

#: The single funding kind read by :func:`purchased_credit_micros` — pre-buys alone, kept distinct
#: from the rebate so a surface can still say how much of the funding was *bought*.
_PURCHASE_KIND = "purchase"
_REBATE_KIND = "rebate"


def day_window(now: dt.datetime | None = None) -> tuple[dt.datetime, dt.datetime]:
    """The UTC calendar day containing ``now`` — ``[start, end)``."""
    at = now or dt.datetime.now(dt.UTC)
    start = at.astimezone(dt.UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + dt.timedelta(days=1)


def month_window(now: dt.datetime | None = None) -> tuple[dt.datetime, dt.datetime]:
    """The UTC calendar month containing ``now`` — ``[start, end)``."""
    at = (now or dt.datetime.now(dt.UTC)).astimezone(dt.UTC)
    start = at.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start + dt.timedelta(days=32)).replace(day=1)
    return start, end


def store_tier(db: DbSession, *, store_id: uuid.UUID) -> str:
    """The store's **effective** tier — the same one every gate reads.

    Money does not get its own answer to *what tier is this store on*. This delegates to
    :func:`pdpd.entitlements.authority.resolve_tier`, so a trial that has run out is priced and
    capped as ``free`` rather than as tier 3, exactly as it is refused as ``free`` at the gates.
    A raw ``store.tier`` read here would be a second source of truth that lags the first by
    however long the merchant's expired trial row sits unswept — and there is no sweep.

    A store pdpd cannot find resolves to :data:`~pdpd.entitlements.catalog.FREE`, which
    :mod:`pdpd.billing.pricing` charges at the **dearest** rate — the direction that cannot
    under-forecast a merchant.
    """
    store = db.get(Store, store_id)
    if store is None:
        return catalog.FREE
    return authority.resolve_tier(store)


def balance_micros(db: DbSession, *, store_id: uuid.UUID) -> int:
    """The store's credit balance: **the sum of its ledger**. Negative is a debt, not an error."""
    total = db.scalar(
        sa.select(sa.func.coalesce(sa.func.sum(CreditLedgerEntry.entry_micros), 0)).where(
            CreditLedgerEntry.store_id == store_id
        )
    )
    return int(total or 0)


def metered_spend_micros(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    since: dt.datetime,
    until: dt.datetime | None = None,
) -> int:
    """Metered spend in ``[since, until)``, as a **positive** number of micro-USD.

    Debits are the only rows in ``_SPEND_KINDS`` and they are negative, so the sum is negated to a
    positive spend. Funding (a purchase or a rebate) is deliberately *not* subtracted here — it
    raises the ceiling in :func:`funded_credit_micros`, so "spent this month" stays the true amount
    published and can never read negative because a credit outweighed the month's charges. The
    confidence sample does not appear either: a sampled page has no debit, because the decision not
    to bill it is taken before the row would have been written (:mod:`pdpd.stores.bulk_sample`).
    """
    stmt = sa.select(sa.func.coalesce(sa.func.sum(CreditLedgerEntry.entry_micros), 0)).where(
        CreditLedgerEntry.store_id == store_id,
        CreditLedgerEntry.kind.in_(_SPEND_KINDS),
        CreditLedgerEntry.created_at >= since,
    )
    if until is not None:
        stmt = stmt.where(CreditLedgerEntry.created_at < until)
    return -int(db.scalar(stmt) or 0)


def _funding_sum(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    kinds: tuple[str, ...],
    since: dt.datetime,
    until: dt.datetime | None,
) -> int:
    """Sum the positive funding rows of ``kinds`` in ``[since, until)`` — the shared window read.

    **The window predicate is the brake.** It is what keeps funding from being a permanent,
    unbounded raise of every future cap: credit that arrives today funds today's daily ceiling and
    this month's monthly ceiling and nothing later, so tomorrow the daily headroom is ``cap −
    spent`` again (ADR 0010). One reader for both funding kinds so a purchase and a rebate obey the
    identical window rule rather than two hand-kept copies of it.
    """
    stmt = sa.select(sa.func.coalesce(sa.func.sum(CreditLedgerEntry.entry_micros), 0)).where(
        CreditLedgerEntry.store_id == store_id,
        CreditLedgerEntry.kind.in_(kinds),
        CreditLedgerEntry.created_at >= since,
    )
    if until is not None:
        stmt = stmt.where(CreditLedgerEntry.created_at < until)
    return int(db.scalar(stmt) or 0)


def purchased_credit_micros(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    since: dt.datetime,
    until: dt.datetime | None = None,
) -> int:
    """Credit **purchased** (pre-buys alone) in ``[since, until)``, positive micro-USD.

    The bought half of the funding, kept separate from the rebate so a surface can still state how
    much of a window's ceiling lift the merchant *paid* for versus *earned back*. Pinned window-wise
    by ``test_pre_bought_credit_funds_only_the_window_it_was_bought_in``.
    """
    return _funding_sum(db, store_id=store_id, kinds=(_PURCHASE_KIND,), since=since, until=until)


def rebate_credit_micros(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    since: dt.datetime,
    until: dt.datetime | None = None,
) -> int:
    """Monthly usage **rebate** credited in ``[since, until)``, positive micro-USD.

    The earned half of the funding (:mod:`pdpd.stores.rebate`). It funds the window it lands in
    exactly as a purchase does — issue #89 — and is gone from the ceiling the next window, while
    remaining balance forever.
    """
    return _funding_sum(db, store_id=store_id, kinds=(_REBATE_KIND,), since=since, until=until)


def funded_credit_micros(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    since: dt.datetime,
    until: dt.datetime | None = None,
) -> int:
    """All credit that **funds the ceiling** in ``[since, until)`` — purchases *and* rebates.

    The number :class:`CapStatus` raises the window ceiling by. Folding the two funding kinds here
    is what makes a rebate and a purchase indistinguishable in spend behaviour (issue #89): the
    ledger never crosses ``cap + funded`` per window, whichever kind supplied the funding.
    """
    return _funding_sum(db, store_id=store_id, kinds=_FUNDING_KINDS, since=since, until=until)


def record_meter_debit(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    version_id: uuid.UUID,
    bulk_run_id: uuid.UUID | None,
    tier: str | None,
    pdp_id: uuid.UUID | None = None,
) -> CreditLedgerEntry:
    """Debit one successfully published PDP. **Flushed, not committed** — deliberately.

    The caller is :func:`pdpd.stores.publish._commit_publish`, inside the transaction that appends
    the version. That is the invariant of ADR 0002 and spec 03 §5 stated as code: there is no
    moment at which a version exists un-debited or a debit exists without its version, so a worker
    killed anywhere leaves the two in agreement.

    The amount is :func:`pdpd.billing.pricing.charge_micros` for **one** page — the same function
    the pre-run forecast calls for ``n``. ``unit_price_micros`` is stored on the row so the charge
    can be re-derived years later without consulting a price table that has since changed.
    """
    unit = pricing.charge_micros(tier, 1)
    entry = CreditLedgerEntry(
        store_id=store_id,
        entry_micros=-unit,
        kind="meter_debit",
        unit_price_micros=unit,
        quantity=1,
        bulk_run_id=bulk_run_id,
        version_id=version_id,
        memo="one PDP successfully published",
        attributes={"pdp_id": str(pdp_id) if pdp_id else None, "tier": tier},
    )
    db.add(entry)
    db.flush()
    return entry


def record_purchase_credit(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    credit_micros: int,
    reference: str,
    memo: str,
) -> CreditLedgerEntry:
    """Append a completed pre-buy's credit. Flushed, not committed (the webhook owns the txn)."""
    entry = CreditLedgerEntry(
        store_id=store_id,
        entry_micros=credit_micros,
        kind="purchase",
        quantity=None,
        reference=reference,
        memo=memo,
    )
    db.add(entry)
    db.flush()
    return entry


def record_rebate_credit(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    credit_micros: int,
    reference: str,
    memo: str,
    created_at: dt.datetime | None = None,
) -> CreditLedgerEntry:
    """Append a monthly usage rebate's credit. Flushed, not committed (the awarder owns the txn).

    ``reference`` carries the month the rebate is *for* (:mod:`pdpd.stores.rebate`), and the partial
    unique index ``uq_credit_ledger_store_month_rebate`` makes it the idempotency anchor: a second
    award for the same store and month fails at the database, so a re-run of the job — or two
    workers racing the same month close — credits exactly once. Positive, so the ``kind='rebate'``
    row funds the ceiling (:data:`_FUNDING_KINDS`) and adds to balance; it never expires because
    nothing on the ledger can.

    ``created_at`` is the **award moment** (the live month), which is the window the rebate funds —
    deliberately *not* the closed month it rewards (that is ``reference``). It defaults to the
    database's ``now()``; the awarder passes it explicitly so the funding window is the one the
    credit actually lands in rather than whenever the row happened to be written.
    """
    entry = CreditLedgerEntry(
        store_id=store_id,
        entry_micros=credit_micros,
        kind="rebate",
        quantity=None,
        reference=reference,
        memo=memo,
    )
    if created_at is not None:
        entry.created_at = created_at
    db.add(entry)
    db.flush()
    return entry


def spend_cap_for(db: DbSession, *, store_id: uuid.UUID) -> SpendCap:
    """The store's caps, created from its tier defaults on first read.

    Spec 03 §5: caps are *"never null"*. The way to make that true of a store that has never
    opened the settings page is to have no state in which the row is absent — so the first read
    creates it. Flushed, not committed: the caller's transaction owns it.
    """
    cap = db.scalar(sa.select(SpendCap).where(SpendCap.store_id == store_id))
    if cap is not None:
        return cap
    tier_pricing = pricing.pricing_for(store_tier(db, store_id=store_id))
    cap = SpendCap(
        store_id=store_id,
        daily_micros=tier_pricing.default_daily_cap_micros,
        monthly_micros=tier_pricing.default_monthly_cap_micros,
    )
    db.add(cap)
    db.flush()
    return cap


class CapError(ValueError):
    """A cap change that would leave the store without a brake."""


def set_spend_caps(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    daily_micros: int | None = None,
    monthly_micros: int | None = None,
    user_id: uuid.UUID | None = None,
) -> SpendCap:
    """Adjust the caps. Zero and negative are refused here as well as by the CHECK.

    Refused in the service too, because a merchant who types ``0`` deserves the sentence rather
    than an integrity error: a zero cap is not "stop everything", it is a cap that cannot be
    represented, and *"never zero, never unset"* is the ruling (planning 05 §6).
    """
    cap = spend_cap_for(db, store_id=store_id)
    daily = cap.daily_micros if daily_micros is None else daily_micros
    monthly = cap.monthly_micros if monthly_micros is None else monthly_micros
    if daily <= 0 or monthly <= 0:
        raise CapError(
            "a spend cap is never zero and never unset — set a positive daily and monthly cap, "
            "or remove the caps deliberately"
        )
    if monthly < daily:
        raise CapError(
            f"the monthly cap ({monthly}) cannot be below the daily cap ({daily}) — "
            "a daily cap you could never reach is not a brake"
        )
    cap.daily_micros = daily
    cap.monthly_micros = monthly
    cap.updated_by = user_id
    cap.updated_at = dt.datetime.now(dt.UTC)
    # Re-setting caps is how a store gets its brake back.
    cap.caps_removed = False
    cap.removed_at = None
    cap.removed_by = None
    db.flush()
    return cap


def remove_spend_caps(db: DbSession, *, store_id: uuid.UUID, user_id: uuid.UUID) -> SpendCap:
    """The deliberate act of spec 03 §5: caps off, recorded with who and when."""
    cap = spend_cap_for(db, store_id=store_id)
    cap.caps_removed = True
    cap.removed_by = user_id
    cap.removed_at = dt.datetime.now(dt.UTC)
    db.flush()
    return cap


@dataclass(frozen=True)
class CapStatus:
    """One cap, what has been spent against it, what funds it, and what is left.

    **The cap brakes spend the merchant has not already funded.** ``funded_micros`` is credit that
    arrived inside this window — a pre-buy they paid for or a usage rebate they earned, counted
    identically (issue #89) — and it raises the window's ceiling by exactly that amount:

        headroom = max(0, cap + funded − spent)

    That equation is what makes the pre-buy door of spec 01 §12.4 true rather than decorative. The
    door tells a merchant facing a predicted breach that buying the shortfall lets the run finish
    now; the shortfall it quotes is ``forecast − headroom``, so buying that much credit raises this
    same headroom by that same amount and the breach is gone. Without this term the two quantities
    would never meet: a purchase would move the balance, which nothing in the publish path reads,
    and the run would halt at the same page it would have halted at unpaid.

    Two consequences, both deliberate and both stated rather than hidden:

    * ``spent_micros`` is untouched by funding — "spent today" stays the amount actually published,
      because a merchant reading their usage wants what pdpd charged them, not a net-of-payment
      figure.
    * Funding is counted in the **window it was bought in**. Credit bought today lifts today's
      daily ceiling and this month's monthly ceiling; tomorrow the daily brake is back at the
      merchant's own number, and the unspent credit is still theirs (it is balance, and every
      later debit draws it down — credits never expire). The brake is a per-window brake by
      construction, and a merchant who buys credit is lifting it for the run in front of them,
      which is the only thing the door claims.
    """

    window: str  # "daily" | "monthly"
    cap_micros: int
    spent_micros: int
    #: Credit that funds this window's ceiling — pre-buys and usage rebates alike
    #: (:func:`funded_credit_micros`). Both a purchase and a rebate raise the ceiling identically
    #: (issue #89), and both are counted only in the window they arrived in.
    funded_micros: int = 0

    @property
    def ceiling_micros(self) -> int:
        """The cap the merchant set, plus what they have pre-bought inside this window."""
        return self.cap_micros + self.funded_micros

    @property
    def headroom_micros(self) -> int:
        """What is left before the ceiling. Never negative — the **ceiling** is never exceeded by
        design (the merchant's own ``cap_micros`` is, by exactly the credit they pre-bought in this
        window).
        """
        return max(0, self.ceiling_micros - self.spent_micros)


@dataclass(frozen=True)
class StoreSpend:
    """A store's money position right now — every field a counted or summed row.

    ``caps_removed`` is carried rather than folded away, so a surface that shows "no cap" shows it
    because the merchant removed it, not because a number was missing.
    """

    store_id: uuid.UUID
    tier: str | None
    unit_price_micros: int
    balance_micros: int
    caps_removed: bool
    daily: CapStatus
    monthly: CapStatus

    @property
    def headroom_micros(self) -> int | None:
        """The binding headroom — the tighter of the two caps. ``None`` when caps are removed."""
        if self.caps_removed:
            return None
        return min(self.daily.headroom_micros, self.monthly.headroom_micros)

    def pages_affordable(self) -> int | None:
        """Whole pages the headroom pays for; ``None`` when caps are removed (no limit to state)."""
        headroom = self.headroom_micros
        if headroom is None:
            return None
        return pricing.pages_affordable(self.tier, headroom)


def store_spend(
    db: DbSession, *, store_id: uuid.UUID, now: dt.datetime | None = None
) -> StoreSpend:
    """Measure the store's money position: caps, spend in both windows, balance, unit price."""
    at = now or dt.datetime.now(dt.UTC)
    cap = spend_cap_for(db, store_id=store_id)
    tier = store_tier(db, store_id=store_id)
    day_start, day_end = day_window(at)
    month_start, month_end = month_window(at)
    return StoreSpend(
        store_id=store_id,
        tier=tier,
        unit_price_micros=pricing.unit_price_micros(tier),
        balance_micros=balance_micros(db, store_id=store_id),
        caps_removed=cap.caps_removed,
        daily=CapStatus(
            window="daily",
            cap_micros=cap.daily_micros,
            spent_micros=metered_spend_micros(
                db, store_id=store_id, since=day_start, until=day_end
            ),
            funded_micros=funded_credit_micros(
                db, store_id=store_id, since=day_start, until=day_end
            ),
        ),
        monthly=CapStatus(
            window="monthly",
            cap_micros=cap.monthly_micros,
            spent_micros=metered_spend_micros(
                db, store_id=store_id, since=month_start, until=month_end
            ),
            funded_micros=funded_credit_micros(
                db, store_id=store_id, since=month_start, until=month_end
            ),
        ),
    )
