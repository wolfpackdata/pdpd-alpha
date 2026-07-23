"""Component: the meter, the caps, the forecast, and the confidence sample on a real run (#77).

The money half of the staged rollout, tested against a real Postgres and the mock storefront —
reusing ``test_bulk_rollout``'s seeding so these assertions are made about *the same* run shape
unit 2 proved resumable, not about a fixture built to be convenient.

The load-bearing tests, in order of how expensive being wrong would be:

* :func:`test_a_killed_run_bills_each_published_page_exactly_once` — never zero, never two,
  across worker death and resume.
* :func:`test_the_forecast_is_the_number_the_meter_bills` — spec 01 §15, on one run.
* :func:`test_the_run_halts_at_the_cap_with_no_partial_page_and_a_resumable_remainder` — the cap
  is predicted, not hit; and
  :func:`test_a_cap_that_is_not_a_whole_multiple_of_the_page_price_still_stops_one_page_short`,
  which is the case where *"the next charge does not fit"* and *"the headroom is gone"* are
  different pages.
* :func:`test_the_confidence_sample_bills_nothing_at_all` — zero credit events for a sampled
  page, and a reconciliation that must agree for a **stopped** run too.
* :func:`test_the_pre_buy_door_delivers_the_run_it_promises` — the door at the payment wall is
  paid, and the run it promised then happens.
"""

from __future__ import annotations

import contextlib
import uuid

import pytest
from seed import seed_connected_store  # noqa: F401 - imported for parity with the harness
from sqlalchemy import func, select
from test_bulk_rollout import (
    _DEFAULT_TEMPLATE_GIDS,
    _OTHER_TEMPLATE_GID,
    _continue,
    _outcomes,
    _run_state,
    _seed_rollout,
    _start,
    _worker,
)

from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.billing import pricing, stripe
from pdpd.db.models.bulk import BulkPageOutcome, BulkRun, SavedBulkAction
from pdpd.db.models.money import CreditLedgerEntry, CreditPurchase
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.stores import bulk_forecast as forecast_service
from pdpd.stores import bulk_progress as progress_service
from pdpd.stores import bulk_sample as sample_service
from pdpd.stores import credit_purchase as purchase_service
from pdpd.stores import credits as credit_service

pytestmark = pytest.mark.component


# --- helpers ------------------------------------------------------------------------------------
def _debits(engine, run_id: uuid.UUID) -> list[CreditLedgerEntry]:
    with build_sessionmaker(engine)() as db:
        rows = list(
            db.scalars(
                select(CreditLedgerEntry).where(
                    CreditLedgerEntry.bulk_run_id == run_id,
                    CreditLedgerEntry.kind == "meter_debit",
                )
            )
        )
        for row in rows:
            db.expunge(row)
        return rows


def _ledger(engine, store_id: uuid.UUID) -> dict[str, int]:
    with build_sessionmaker(engine)() as db:
        return {
            kind: int(total or 0)
            for kind, total in db.execute(
                select(CreditLedgerEntry.kind, func.sum(CreditLedgerEntry.entry_micros))
                .where(CreditLedgerEntry.store_id == store_id)
                .group_by(CreditLedgerEntry.kind)
            ).all()
        }


def _set_caps(engine, store_id: uuid.UUID, *, daily_micros: int, monthly_micros: int) -> None:
    with build_sessionmaker(engine)() as db:
        credit_service.set_spend_caps(
            db, store_id=store_id, daily_micros=daily_micros, monthly_micros=monthly_micros
        )
        db.commit()


def _forecast(engine, run_id: uuid.UUID):
    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, run_id)
        forecast = forecast_service.forecast_run(db, run=run)
        db.commit()
        return forecast


def _reconcile(engine, run_id: uuid.UUID):
    with build_sessionmaker(engine)() as db:
        return forecast_service.reconcile_run(db, run=db.get(BulkRun, run_id))


# --- the money invariant -------------------------------------------------------------------------
def test_a_killed_run_bills_each_published_page_exactly_once(migrated_instance):
    """One credit event per published page — across worker death and resume (spec 01 §12.7).

    The claim is killed mid-bucket by a lease that has already expired, so the job is re-claimed
    and the bucket walked again from the start. Every page it re-walks already has an outcome row
    and must produce **no second debit**.

    **Counterfactual:** move the ``record_meter_debit`` call in
    :func:`pdpd.stores.publish._commit_publish` out of the version's transaction — commit the
    version, then debit in a second transaction — and this test still passes on a clean run but
    the guarantee is gone: kill the process between the two commits and the page is published and
    unbilled forever. That one is not observable from this test, which is why
    :func:`test_the_meter_event_and_the_version_commit_are_one_transaction` holds it directly.

    What *this* test holds is the second line of defence: the ``settled_pages`` consult the
    re-claim makes before it walks, so a page that already has an outcome row is never re-walked.
    Behind that consult the unique ``(bulk_run_id, pdp_id)`` on ``bulk_page_outcome`` means a
    re-walked page's version, debit and outcome roll back together on the conflict rather than
    leaving a second debit — the map and the constraint say the same thing, which is the point.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=(_DEFAULT_TEMPLATE_GIDS[:2], _DEFAULT_TEMPLATE_GIDS[2:4]),
    )
    _start(engine, fx)
    # A lease of zero seconds: the claim is expired the instant it is taken, so the next worker
    # re-claims the same job and re-walks the bucket — the shape of a killed worker.
    assert _worker(migrated_instance, adapter, lease_seconds=0).run_once() is True
    for _ in range(6):
        if _run_state(engine, fx) in ("done", "paused_between_buckets"):
            break
        _worker(migrated_instance, adapter, lease_seconds=0).run_once()
    if _run_state(engine, fx) == "paused_between_buckets":
        _continue(engine, fx)
        for _ in range(6):
            if _run_state(engine, fx) == "done":
                break
            _worker(migrated_instance, adapter, lease_seconds=0).run_once()

    assert _run_state(engine, fx) == "done"
    outcomes = _outcomes(engine, fx)
    published = [o for o in outcomes.values() if o.outcome == "published"]
    assert len(published) == 4

    debits = _debits(engine, fx.run_id)
    assert len(debits) == len(published), "one debit per published page — never zero, never two"
    assert {d.version_id for d in debits} == {o.version_id for o in published}
    assert all(d.entry_micros < 0 and d.quantity == 1 for d in debits)


def test_the_meter_event_and_the_version_commit_are_one_transaction(migrated_instance, monkeypatch):
    """A debit that cannot be written takes the version down with it — one transaction, not two.

    This is the property that makes :func:`test_a_killed_run_bills_each_published_page_exactly_once`
    mean anything: the guarantee is not "the worker remembers to debit", it is that a published
    page and its debit either both exist or neither does. Killing a process between two commits
    is awkward to stage; failing the *second* write is not, and it observes the same seam. The
    ledger write is made to raise, one page is driven, and the assertion is that the page left
    **nothing** behind — no ``pdp_version``, no ``bulk_page_outcome``, no ledger row.

    **Counterfactual, run:** insert ``db.commit()`` immediately before the
    ``intent.charges_credits(verdict)`` block in :func:`pdpd.stores.publish._commit_publish` and
    this fails — the version survives a failed debit, i.e. a page published and billed to nobody,
    forever. Unmodified it passes on the first attempt (debit attempted once, zero versions).
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_rollout(migrated_instance, adapter, buckets=(_DEFAULT_TEMPLATE_GIDS[:2],))
    _start(engine, fx)

    attempted: list[uuid.UUID] = []

    def _ledger_is_unavailable(_db, **kw):
        attempted.append(kw["version_id"])
        raise RuntimeError("the credit ledger is unavailable")

    monkeypatch.setattr(credit_service, "record_meter_debit", _ledger_is_unavailable)
    with contextlib.suppress(Exception):
        _worker(migrated_instance, adapter).run_once()

    assert attempted, "the debit must actually have been attempted for this to prove anything"
    with build_sessionmaker(engine)() as db:
        versions = list(db.scalars(select(PdpVersion).where(PdpVersion.bulk_run_id == fx.run_id)))
    assert versions == [], "a version survived a debit that failed — the two are not one write"
    assert _outcomes(engine, fx) == {}
    assert _debits(engine, fx.run_id) == []


def test_skipped_and_flagged_pages_bill_nothing(migrated_instance):
    """A page pdpd did not publish is a page pdpd does not charge for (planning 05 §2).

    The run's plan includes a page on a different template (a ``css_mismatch``) and a page whose
    live body has nothing in common with the evidence page (``flagged_skipped``). Neither may
    produce a ledger row.

    **Counterfactual:** debit on every page the fan-out *walks* rather than on every version it
    *commits* — move the debit from ``_commit_publish`` into ``record_outcome`` — and this fails
    with 4 debits against 2 published pages. That is the "skipped-page fee" planning 05 §9
    explicitly rejects: billing the merchant for the safety feature at the moment it protected
    them.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=((*_DEFAULT_TEMPLATE_GIDS[:2], _OTHER_TEMPLATE_GID, _DEFAULT_TEMPLATE_GIDS[2]),),
        bodies={_DEFAULT_TEMPLATE_GIDS[2]: "<div><span>x</span></div>"},
    )
    _start(engine, fx)
    assert _worker(migrated_instance, adapter).run_once() is True
    assert _run_state(engine, fx) == "done"

    outcomes = _outcomes(engine, fx)
    by_outcome: dict[str, int] = {}
    for row in outcomes.values():
        by_outcome[row.outcome] = by_outcome.get(row.outcome, 0) + 1
    assert by_outcome.get("published") == 2, by_outcome
    assert by_outcome.get("css_mismatch") == 1, by_outcome
    assert by_outcome.get("flagged_skipped") == 1, by_outcome

    debits = _debits(engine, fx.run_id)
    assert len(debits) == 2
    unpublished_ids = {row.pdp_id for row in outcomes.values() if row.outcome != "published"}
    charged_pdps = {uuid.UUID(d.attributes["pdp_id"]) for d in debits}
    assert not (charged_pdps & unpublished_ids), "a page pdpd refused to touch was billed for"


def test_the_forecast_is_the_number_the_meter_bills(migrated_instance):
    """*"The pre-flight estimate and the cap forecast are the same numbers"* (spec 01 §15).

    Forecast the run before it starts, run it to the end, then sum the ledger. The two integers
    must be equal — not close, equal.

    **Counterfactual:** give the forecast its own multiplication (a float price, or a different
    tier lookup) and this fails by cents that no merchant could reconcile. It was run with the
    forecast reading tier 3's half-cent while the meter read the store's real tier: 20,000 vs
    40,000 micro-USD on a 4-page run.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_rollout(migrated_instance, adapter, buckets=(_DEFAULT_TEMPLATE_GIDS[:4],))

    before = _forecast(engine, fx.run_id)
    assert before.billable_pages == 4
    assert before.plan_pages == 4
    assert before.forecast_micros == pricing.charge_micros(before.tier, 4)
    assert before.breach_predicted is False, "the default cap comfortably covers four pages"

    _start(engine, fx)
    assert _worker(migrated_instance, adapter).run_once() is True
    assert _run_state(engine, fx) == "done"

    billed = -sum(d.entry_micros for d in _debits(engine, fx.run_id))
    assert billed == before.forecast_micros

    rec = _reconcile(engine, fx.run_id)
    assert rec.forecast_micros == before.forecast_micros
    assert rec.billed_pages == 4
    assert rec.billed_micros == billed
    assert rec.sampled_pages == 0, "a four-page run is too small for a confidence sample"
    assert rec.agrees is True


def test_the_first_bulk_run_estimates_before_any_card_and_the_estimate_is_the_meter(
    migrated_instance,
):
    """The first bulk run shows the cost estimate *before* the card, from the meter's one source.

    Spec 01 §19 / issue #89: a trial takes no card; the card appears at the first bulk run, with the
    cost estimated first. Here a store's first run has **no credit purchase on file** (the card has
    not been taken), yet the estimate is produced — and it equals ``charge_micros(tier, pages)``,
    the same function the meter calls once per page (§15, one arithmetic source, not forked). The
    run then bills exactly that estimate.

    **Counterfactual:** require a card before an estimate can be produced (compute the forecast from
    a purchase) and the "no ``CreditPurchase`` yet" assertions fail — the estimate could not be
    shown first, no-card. And a forked forecast multiplication fails ``billed == estimate`` below
    (as ``test_the_forecast_is_the_number_the_meter_bills`` also holds).
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_rollout(migrated_instance, adapter, buckets=(_DEFAULT_TEMPLATE_GIDS[:4],))

    def _card_count() -> int:
        with build_sessionmaker(engine)() as db:
            return int(
                db.scalar(
                    select(func.count())
                    .select_from(CreditPurchase)
                    .where(CreditPurchase.store_id == fx.store_id)
                )
                or 0
            )

    # No card has been taken — and the estimate is produced all the same.
    assert _card_count() == 0
    estimate = _forecast(engine, fx.run_id)
    assert estimate.billable_pages == 4
    # The estimate IS the meter's arithmetic — one source, the same call the meter makes per page.
    assert estimate.forecast_micros == pricing.charge_micros(estimate.tier, estimate.billable_pages)
    # Producing the estimate took no card: still zero purchases after the forecast.
    assert _card_count() == 0

    # Run it: the meter bills exactly the number the estimate showed first.
    _start(engine, fx)
    assert _worker(migrated_instance, adapter).run_once() is True
    assert _run_state(engine, fx) == "done"
    billed = -sum(d.entry_micros for d in _debits(engine, fx.run_id))
    assert billed == estimate.forecast_micros


def test_a_predicted_breach_offers_exactly_the_three_doors(migrated_instance):
    """Breach predicted → pre-buy · run-to-cap · save-for-approval, with measured numbers (§12.4).

    **Counterfactual:** offer the doors unconditionally and this fails on the no-breach run above
    (``doors == ()``); offer them without measuring ``pages_before_cap`` and the "run to the cap"
    door would state a page count pdpd never computed — a number in the UI that nothing produced.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_rollout(migrated_instance, adapter, buckets=(_DEFAULT_TEMPLATE_GIDS[:4],))
    unit = pricing.unit_price_micros(None)
    # Room for two of the four pages.
    _set_caps(engine, fx.store_id, daily_micros=2 * unit, monthly_micros=100 * unit)

    forecast = _forecast(engine, fx.run_id)
    assert forecast.breach_predicted is True
    assert forecast.binding_cap == "daily"
    assert forecast.pages_before_cap == 2
    assert forecast.forecast_micros == 4 * unit

    doors = {d.kind: d for d in forecast.doors}
    assert set(doors) == {
        forecast_service.PRE_BUY,
        forecast_service.RUN_TO_CAP,
        forecast_service.SAVE_FOR_APPROVAL,
    }
    # Pre-buy: the shortfall is measured, and the price is 25% off it.
    assert doors[forecast_service.PRE_BUY].credit_needed_micros == 2 * unit
    assert doors[forecast_service.PRE_BUY].price_micros == pricing.pre_buy_price_micros(2 * unit)
    # Run to the cap: two now, two back as a saved action.
    assert doors[forecast_service.RUN_TO_CAP].pages_now == 2
    assert doors[forecast_service.RUN_TO_CAP].pages_remaining == 2
    # Save and go get approval: nothing published, nothing billed.
    assert doors[forecast_service.SAVE_FOR_APPROVAL].pages_now == 0
    assert doors[forecast_service.SAVE_FOR_APPROVAL].available is True


def test_the_pre_buy_door_delivers_the_run_it_promises(migrated_instance):
    """Take door 1 and the run it promised actually happens (spec 01 §12.4, planning 05 §6).

    The pre-buy door is the CTA at a payment wall: it tells a merchant facing a predicted breach
    that buying the quoted credit lets all of the run publish now. So this test *pays* — through
    the real purchase path, a checkout session completed by a webhook event — and then asserts the
    promise, in order: the breach is gone from the re-forecast, the run reaches ``done``, and every
    page of the plan is published and billed.

    It also pins the two halves that make the quote honest. The credit quoted is the shortfall
    against the cap (``forecast − headroom``), and buying it raises that same headroom by that same
    amount — so the two are one quantity, not a cap number sold as a credit number. And the brake
    is not simply removed: the run spends the cap **and** the funding, and no more.

    **Counterfactual (run):** delete ``funded_micros`` from
    :meth:`pdpd.stores.credits.CapStatus.headroom_micros` — i.e. restore the behaviour where a
    purchase moves only the balance, which nothing in the publish path reads — and this fails
    three times over: the re-forecast still predicts a breach, the run ends ``stopped_at_cap``, and
    two of the four pages come back as a saved remainder. The merchant would have paid and got
    nothing, which is what the door must never be able to do.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_rollout(migrated_instance, adapter, buckets=(_DEFAULT_TEMPLATE_GIDS[:4],))
    unit = pricing.unit_price_micros(None)
    # Room for two of the four pages — the same wall as the halt test below.
    _set_caps(engine, fx.store_id, daily_micros=2 * unit, monthly_micros=100 * unit)

    before = _forecast(engine, fx.run_id)
    assert before.breach_predicted is True
    door = {d.kind: d for d in before.doors}[forecast_service.PRE_BUY]
    assert door.available is True
    assert door.pages_now == before.billable_pages == 4
    assert door.credit_needed_micros == before.forecast_micros - before.spend.headroom_micros

    # TAKE THE DOOR — the real purchase path, priced at the discount the headline quoted.
    with build_sessionmaker(engine)() as db:
        purchase = purchase_service.start_checkout(
            db,
            store_id=fx.store_id,
            user_id=None,
            gateway=stripe.StubPaymentGateway(),
            credit_micros=door.credit_needed_micros,
        )
        assert purchase.amount_micros == door.price_micros
        result = purchase_service.apply_completed_event(
            db, event_id="evt_pre_buy_door", session_id=purchase.provider_session_id
        )
        assert result.status == "credited"
        assert result.credited_micros == door.credit_needed_micros
        db.commit()

    # THE PROMISE, RE-FORECAST: no breach, no doors, the whole plan inside the ceiling.
    after = _forecast(engine, fx.run_id)
    assert after.forecast_micros == before.forecast_micros == 4 * unit
    assert after.breach_predicted is False, "the credit the door quoted did not clear the breach"
    assert after.binding_cap is None
    assert after.doors == ()
    assert after.pages_before_cap == 4
    assert after.spend.balance_micros == door.credit_needed_micros

    # THE PROMISE, RUN: all four pages, all four billed.
    _start(engine, fx)
    assert _worker(migrated_instance, adapter).run_once() is True
    assert _run_state(engine, fx) == "done"
    outcomes = _outcomes(engine, fx)
    assert len(outcomes) == 4
    assert all(o.outcome == "published" for o in outcomes.values())
    assert len(_debits(engine, fx.run_id)) == 4
    assert -sum(d.entry_micros for d in _debits(engine, fx.run_id)) == after.forecast_micros

    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, fx.run_id)
        assert run.remainder_saved_action_id is None, "nothing was handed back — it all ran"
        spend = credit_service.store_spend(db, store_id=fx.store_id)
        # The cap itself was never raised, and "spent" is what was actually published.
        assert spend.daily.cap_micros == 2 * unit
        assert spend.daily.spent_micros == 4 * unit
        assert spend.daily.funded_micros == 2 * unit
        # The brake is back on: the run spent the cap and the funding, and there is no more.
        assert spend.daily.headroom_micros == 0
        assert spend.balance_micros == door.credit_needed_micros - 4 * unit
        db.commit()


def test_the_run_halts_at_the_cap_with_no_partial_page_and_a_resumable_remainder(
    migrated_instance,
):
    """The cap is **predicted, never hit**: the ledger stops one page short of it (§12.4/§12.7).

    With room for exactly two pages, a four-page run publishes two, goes ``stopped_at_cap``, and
    hands the remaining two back as a named saved bulk action. Nothing is half-published: the two
    pages the run did not reach still read as they did before it started, and they have no
    outcome row.

    **Counterfactual:** check the cap *after* debiting (``spent > cap``) instead of before
    (``next charge fits``) and this fails on the spend assertion — the run publishes a third page
    and the merchant's own brake is crossed before pdpd notices. Also run: remove the check
    entirely and all four pages publish, spending double the cap.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_rollout(migrated_instance, adapter, buckets=(_DEFAULT_TEMPLATE_GIDS[:4],))
    unit = pricing.unit_price_micros(None)
    _set_caps(engine, fx.store_id, daily_micros=2 * unit, monthly_micros=100 * unit)

    _start(engine, fx)
    assert _worker(migrated_instance, adapter).run_once() is True
    assert _run_state(engine, fx) == "stopped_at_cap"

    outcomes = _outcomes(engine, fx)
    assert len(outcomes) == 2, "the run stopped between pages, not inside one"
    assert all(o.outcome == "published" for o in outcomes.values())

    # THE CAP WAS NEVER CROSSED.
    with build_sessionmaker(engine)() as db:
        start, _end = credit_service.day_window()
        spent = credit_service.metered_spend_micros(db, store_id=fx.store_id, since=start)
        cap = credit_service.spend_cap_for(db, store_id=fx.store_id)
        assert spent <= cap.daily_micros
        assert spent == 2 * unit

    # The untouched pages are untouched — on the storefront, not merely unrecorded.
    touched = set(outcomes)
    for gid in _DEFAULT_TEMPLATE_GIDS[:4]:
        pdp_id, body_before = fx.pages[gid]
        if pdp_id not in touched:
            assert adapter.read_product(gid).description_html == body_before

    # The remainder came back as a saved bulk action carrying the run's own approved rule.
    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, fx.run_id)
        assert run.remainder_saved_action_id is not None
        action = db.get(SavedBulkAction, run.remainder_saved_action_id)
        assert action.status == "named"
        assert action.selection_rule_kind == run.selection_rule_kind
        assert action.exemplar_version_id == run.exemplar_version_id
        assert action.resolved_snapshot["size"] == 2
        assert set(action.resolved_snapshot["pdp_ids"]) == {
            str(p) for p in (set(fx.pages[g][0] for g in _DEFAULT_TEMPLATE_GIDS[:4]) - touched)
        }
        assert action.cost_estimate_at_save["forecast_micros"] == 2 * unit
        assert run.totals["stopped_at_cap"] is True
        assert run.totals["remaining_at_cap"] == 2

    # A cap-halted run has already ended, so Stop has nothing to stop (#77). Restoring
    # ``stopped_at_cap`` to ``STOPPABLE_STATES`` makes this pass silently rewrite the run to
    # ``done`` — erasing why it ended and the remainder it handed back — and this raises instead.
    with build_sessionmaker(engine)() as db:
        with pytest.raises(progress_service.RunControlError):
            progress_service.stop_run(db, run=db.get(BulkRun, fx.run_id))
    assert _run_state(engine, fx) == "stopped_at_cap"
    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, fx.run_id)
        assert run.remainder_saved_action_id is not None
        assert run.totals["stopped_at_cap"] is True


def test_a_cap_that_is_not_a_whole_multiple_of_the_page_price_still_stops_one_page_short(
    migrated_instance,
):
    """The halt asks *"does the next charge fit"*, not *"is the headroom gone"* (#77, §12.7).

    The sibling test above sets the cap to exactly two pages' worth, and at a whole multiple of
    the unit price those two questions fire on the *same* page — so that test cannot tell the
    property it is named for from its negation. This one sets a cap of **two and a half** pages
    (``2 * unit + unit // 2``), where the two questions diverge: after two pages there is half a
    page of headroom left, which is *not* gone but does *not* fit the next charge.

    ``CapsIn.daily_micros`` is ``int, ge=1`` with no granularity constraint, and a cap that is a
    whole multiple at one tier's page price is not one at another's, so this is the ordinary case,
    not the corner one.

    **Counterfactual (run):** weaken the halt predicate in
    :func:`pdpd.workers.bulk_publish` from ``headroom < spend.unit_price_micros`` to
    ``headroom <= 0`` and a third page publishes while the run still reports ``stopped_at_cap`` —
    the merchant billed past their own brake with nothing pre-bought. Measured: under that
    mutation this test fails (``3 == 2``, on the outcome count below) and it is the **only**
    failure in this file — the sibling whole-multiple test stays green.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_rollout(migrated_instance, adapter, buckets=(_DEFAULT_TEMPLATE_GIDS[:4],))
    unit = pricing.unit_price_micros(None)
    assert unit > 1, "the half-page cap below needs a unit price with room to halve"
    _set_caps(engine, fx.store_id, daily_micros=2 * unit + unit // 2, monthly_micros=100 * unit)

    _start(engine, fx)
    assert _worker(migrated_instance, adapter).run_once() is True
    assert _run_state(engine, fx) == "stopped_at_cap"

    outcomes = _outcomes(engine, fx)
    assert len(outcomes) == 2, "the third page's charge did not fit the half-page of headroom"
    assert all(o.outcome == "published" for o in outcomes.values())

    with build_sessionmaker(engine)() as db:
        spend = credit_service.store_spend(db, store_id=fx.store_id)
    assert spend.daily.spent_micros <= spend.daily.ceiling_micros, (
        f"THE LEDGER CROSSED THE DAILY CEILING: spent {spend.daily.spent_micros} "
        f"> ceiling {spend.daily.ceiling_micros}"
    )
    assert spend.daily.spent_micros == 2 * unit


def test_the_confidence_sample_bills_nothing_at_all(migrated_instance):
    """Sampled pages carry **no ledger row** — zero credit events, not a debit and a refund.

    A twelve-page run: the sample budget is one page (a tenth of the plan, :func:`sample_target`),
    so eleven pages are billed and one is handed over free. The page's ``bulk_page_outcome`` row
    says *why* it is in the sample, and no ``meter_debit`` anywhere in the ledger names its
    version.

    **Counterfactual:** have the sampler run *after* the commit and credit the page back (the
    obvious alternative design) and this fails on the last assertion: the sampled version would
    have a debit against it, and the ledger — the thing a merchant reads — would show pdpd
    charging for the page it called a free look. Also run: return ``True`` unconditionally from
    ``PublishIntent.charges_credits`` and the sampled page is billed, failing the count.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    # Twelve default-template pages, none of them the evidence page (1009) — so the plan is
    # twelve billable pages rather than eleven plus the exemplar the run publishes nothing to.
    gids = tuple(f"gid://shopify/Product/{n}" for n in range(1011, 1035, 2))
    assert len(gids) == 12
    fx = _seed_rollout(migrated_instance, adapter, buckets=(gids[:6], gids[6:]))

    forecast = _forecast(engine, fx.run_id)
    assert forecast.sample_budget_pages == sample_service.sample_target(12) == 1
    assert forecast.forecast_after_sample_micros == pricing.charge_micros(forecast.tier, 11)

    _start(engine, fx)
    assert _worker(migrated_instance, adapter).run_once() is True
    _continue(engine, fx)
    assert _worker(migrated_instance, adapter).run_once() is True
    assert _run_state(engine, fx) == "done"

    with build_sessionmaker(engine)() as db:
        sample = sample_service.read_sample(db, run=db.get(BulkRun, fx.run_id))

    assert sample.size == 1
    assert sample.size <= sample.target <= sample_service.SAMPLE_CAP
    assert sample.billed_micros == 0
    assert all(p.stratum in sample_service.STRATA for p in sample.pages)
    assert sample.strata_represented, "a sampled page with no stated reason is a shuffle"
    assert set(sample.strata_absent) & set(sample_service.STRATA) == set(
        sample_service.STRATA
    ) - set(sample.strata_represented)
    # ``strata_absent`` is absence and nothing more. MEASURED here: every one of the twelve pages
    # carries a measured diff and a judge tier, and the strata that read them are still absent —
    # the one-page budget was spent on coverage. So the field must never be presented as "pdpd
    # had no data for these"; that reading is what this assertion exists to keep out.
    assert sample_service.LARGEST_DIFF in sample.strata_absent
    with build_sessionmaker(engine)() as db:
        with_diff = db.scalar(
            select(func.count())
            .select_from(BulkPageOutcome)
            .where(
                BulkPageOutcome.bulk_run_id == fx.run_id,
                BulkPageOutcome.diff_magnitude.is_not(None),
            )
        )
    assert with_diff == 12, "twelve pages of measured diff behind an 'absent' stratum"

    published = [o for o in _outcomes(engine, fx).values() if o.outcome == "published"]
    assert len(published) == 12
    debits = _debits(engine, fx.run_id)
    assert len(debits) == 11, "eleven billed, one sampled — and nothing billed twice"

    sampled_versions = {p.version_id for p in sample.pages}
    assert sampled_versions
    assert not (sampled_versions & {d.version_id for d in debits}), (
        "a sampled page has a ledger row — the sample must cost zero events, not net zero"
    )
    # No rebate row anywhere: there is nothing to give back, because nothing was taken.
    assert "rebate" not in _ledger(engine, fx.store_id)

    rec = _reconcile(engine, fx.run_id)
    assert rec.sampled_pages == 1
    assert rec.billed_pages == 11
    assert rec.published_pages == 12
    assert rec.unbilled_published_pages == 1
    assert rec.sampled_value_micros == pricing.charge_micros(None, 1)
    assert rec.billed_micros == rec.forecast_after_sample_micros
    assert rec.agrees is True


def test_the_reconciliation_agrees_with_a_stopped_runs_totals(migrated_instance):
    """A user-stopped run's ledger and its stored counts tell the same story (unit 2 + #77).

    Unit 2 landed the reconcile that brings a stopped run's ``totals`` back onto
    ``bulk_page_outcome`` after the in-flight page lands. This asserts the third record — the
    **credit ledger** — agrees with both: the number of debits equals the number of published
    pages, which equals the number the run's own row states.

    **Counterfactual:** revert ``_reconcile_stopped_totals`` (unit 2's fix) and this fails on
    ``stored_published``: the run would permanently claim fewer published pages than the meter
    billed for, which is exactly the shape of a billing dispute nobody could settle.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=(_DEFAULT_TEMPLATE_GIDS[:2], _DEFAULT_TEMPLATE_GIDS[2:4]),
    )
    _start(engine, fx)
    assert _worker(migrated_instance, adapter).run_once() is True
    assert _run_state(engine, fx) == "paused_between_buckets"

    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, fx.run_id)
        progress_service.stop_run(db, run=run)
        db.commit()

    rec = _reconcile(engine, fx.run_id)
    assert rec.run_state == "done"
    assert rec.published_pages == 2
    assert rec.billed_pages == 2
    assert rec.stored_published == 2
    assert rec.unbilled_published_pages == 0
    assert rec.agrees is True
    # The forecast side is still the whole approved plan — a stopped run cost less than forecast,
    # and the reconciliation states both numbers rather than quietly shrinking the forecast.
    assert rec.forecast_micros == pricing.charge_micros(None, 4)
    assert rec.billed_micros == pricing.charge_micros(None, 2)


def test_the_evidence_page_is_published_and_billed_by_nobody_twice(migrated_instance):
    """The exemplar in a run's plan publishes nothing and bills nothing — and the books say so.

    The evidence page already carries the copy a human published and verified by hand; that
    publish billed once. Recording it as ``published`` with no version and no debit is the
    one-event-per-published-page rule holding across the boundary, and the reconciliation names
    the exemption rather than hiding a mismatch.

    **Counterfactual:** let the fan-out re-publish the evidence page and this fails on
    ``unbilled_published_pages`` (it becomes 0 while a second version and a second debit appear)
    — and the run would have superseded the exemplar the rest of it is authorised by.
    """
    engine = migrated_instance.engine
    adapter = MockShopifyAdapter()
    exemplar = "gid://shopify/Product/1009"
    fx = _seed_rollout(
        migrated_instance,
        adapter,
        buckets=((*_DEFAULT_TEMPLATE_GIDS[:2], exemplar),),
        exemplar_gid=exemplar,
    )
    _start(engine, fx)
    assert _worker(migrated_instance, adapter).run_once() is True
    assert _run_state(engine, fx) == "done"

    with build_sessionmaker(engine)() as db:
        run = db.get(BulkRun, fx.run_id)
        exemplar_row = db.scalar(
            select(BulkPageOutcome).where(
                BulkPageOutcome.bulk_run_id == run.id,
                BulkPageOutcome.pdp_id == run.exemplar_pdp_id,
            )
        )
        assert exemplar_row is not None
        assert exemplar_row.outcome == "published"
        assert exemplar_row.version_id == run.exemplar_version_id

    rec = _reconcile(engine, fx.run_id)
    assert rec.published_pages == 3
    assert rec.billed_pages == 2
    assert rec.evidence_page_carried is True
    assert rec.unbilled_published_pages == 1
    assert rec.agrees is True
    # …and the forecast never counted it either.
    assert rec.forecast_micros == pricing.charge_micros(None, 2)
