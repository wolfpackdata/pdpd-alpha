"""Unit: the meter's arithmetic, the sample's bounds, and the webhook signature (issue #77).

Everything here is pure — no cluster, no network, no key. Each test names the counterfactual: the
change that makes it fail.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import replace

import pytest

from pdpd.billing import pricing, stripe
from pdpd.billing.money import MICROS_PER_USD, format_usd, usd_to_micros
from pdpd.stores import bulk_sample as sample_service
from pdpd.stores import credits as credit_service

pytestmark = pytest.mark.unit


# --- the §15 identity: one arithmetic, two callers ---------------------------------------------
@pytest.mark.parametrize("tier", [pricing.TIER_1, pricing.TIER_2, pricing.TIER_3, None, "nonsense"])
@pytest.mark.parametrize("pages", [0, 1, 2, 3, 7, 25, 88, 1_000, 40_000, 1_000_000])
def test_the_forecast_is_the_meter_summed(tier, pages):
    """``charge_micros(t, n) == n × charge_micros(t, 1)`` — spec 01 §15's "same numbers".

    **Counterfactual:** give the forecast its own formula — e.g. a float price
    ``round(pages * 0.005, 2) * 1_000_000`` — and this fails at ``pages=3`` on tier 3, because
    ``0.005 * 3`` is not ``0.015`` in binary floating point. That drift is exactly what a merchant
    reconciling an invoice against a forecast would find, and it is why money is an integer here.
    """
    assert pricing.charge_micros(tier, pages) == pages * pricing.charge_micros(tier, 1)
    assert pricing.charge_micros(tier, pages) == pages * pricing.unit_price_micros(tier)


def test_the_ruled_launch_prices_are_what_the_pricing_doc_says():
    """$0.01 on tiers 1/2, $0.005 on tier 3 (planning 05 §3) — the ruled values, in micro-USD.

    **Counterfactual:** change any unit price and this fails; the numbers are a policy table with
    a citation, not something derived, so a silent edit must be loud.
    """
    assert pricing.unit_price_micros(pricing.TIER_1) == usd_to_micros("0.01") == 10_000
    assert pricing.unit_price_micros(pricing.TIER_2) == 10_000
    assert pricing.unit_price_micros(pricing.TIER_3) == usd_to_micros("0.005") == 5_000
    assert pricing.pricing_for(pricing.TIER_1).default_daily_cap_micros == 50 * MICROS_PER_USD
    assert pricing.pricing_for(pricing.TIER_3).default_daily_cap_micros == 100 * MICROS_PER_USD


def test_an_unknown_tier_is_priced_at_the_dearest_rate():
    """A store whose tier pdpd cannot read is **never under-forecast**.

    **Counterfactual:** fall back to tier 3's half-cent and this fails — and a merchant would be
    shown a forecast half the size of the bill, which is the one direction the error must not go.
    """
    dearest = max(
        pricing.unit_price_micros(t) for t in (pricing.TIER_1, pricing.TIER_2, pricing.TIER_3)
    )
    assert pricing.unit_price_micros(None) == dearest
    assert pricing.unit_price_micros("a tier that does not exist") == dearest


def test_pages_affordable_floors_and_never_goes_negative():
    """A page pdpd cannot pay for in full is a page it must not start.

    **Counterfactual:** round instead of floor and this fails at ``19_999`` micro-USD of headroom
    on a 10,000-micro page: the run would start a third page it can only half pay for, and the
    cap would be crossed — the exact thing "predicted, never hit" forbids.
    """
    assert pricing.pages_affordable(pricing.TIER_1, 19_999) == 1
    assert pricing.pages_affordable(pricing.TIER_1, 20_000) == 2
    assert pricing.pages_affordable(pricing.TIER_1, 0) == 0
    assert pricing.pages_affordable(pricing.TIER_1, -5) == 0


def test_the_pre_buy_discount_rounds_toward_the_merchant():
    """25% off, in exact integers, with every rounding error falling on pdpd (planning 05 §4).

    **Counterfactual:** swap the ceil in :func:`credits_for_payment_micros` for a floor and this
    fails: a merchant would pay for credit they did not receive.
    """
    assert pricing.pre_buy_price_micros(1_000_000) == 750_000
    assert pricing.credits_for_payment_micros(750_000) == 1_000_000
    for credit in (1, 7, 999, 1_000_003, 50_000_000):
        price = pricing.pre_buy_price_micros(credit)
        assert price <= credit
        assert pricing.credits_for_payment_micros(price) >= credit - 1


def test_pre_bought_credit_raises_the_window_ceiling_by_exactly_what_was_bought():
    """``headroom == max(0, cap + funded − spent)`` — the arithmetic the pre-buy door rests on.

    The door quotes ``forecast − headroom`` as the credit to buy. That is only an honest quote if
    buying it raises the same headroom by the same amount, which is this equation. ``spent`` is
    untouched by funding, because a merchant reading "spent today" wants what pdpd charged them,
    not a figure netted against a payment.

    **Counterfactual:** drop ``funded_micros`` from :meth:`CapStatus.headroom_micros` (the shipped
    behaviour before #77's round 3) and the second assertion fails with 0 — buying credit would
    move no number the publish path reads, and the door would be a payment that unblocks nothing.
    Also asserted: funding does not let headroom outlive the spend, so a merchant who pre-buys and
    then spends it all is braked again rather than being handed the funding twice.
    """
    bare = credit_service.CapStatus(window="daily", cap_micros=20_000, spent_micros=20_000)
    assert bare.headroom_micros == 0
    funded = replace(bare, funded_micros=20_000)
    assert funded.ceiling_micros == 40_000
    assert funded.headroom_micros == 20_000
    assert funded.spent_micros == 20_000, "funding is not netted out of what was actually spent"
    # Spend the funding and the brake is back on — the ceiling is not a standing raise.
    assert replace(funded, spent_micros=40_000).headroom_micros == 0
    assert replace(funded, spent_micros=50_000).headroom_micros == 0


def test_a_discount_at_the_floor_bps_prices_exactly_like_the_fixed_pre_buy_path():
    """``price_at_discount_micros(c, 2500)`` is M6's ``pre_buy_price_micros(c)`` for every ``c``.

    This is the identity that lets the bundle ladder reuse the purchase path rather than fork it
    (issue #89): the config resolves to the floor when no rung applies, and at the floor the general
    discount function and the fixed one are the same integer — ``c*7500//10000 == c*75//100``.

    **Counterfactual:** compute ``price_at_discount_micros`` with a float
    (``round(c * (1 - bps/10000))``) and the two drift apart on values like ``c = 3`` where the
    float and the integer floor disagree.
    """
    for credit in (0, 1, 3, 7, 999, 1_000_000, 1_000_003, 50_000_000):
        at_floor = pricing.price_at_discount_micros(credit, 2500)
        assert at_floor == pricing.pre_buy_price_micros(credit)


def test_a_deeper_discount_costs_less_and_credits_at_discount_rounds_toward_the_merchant():
    """A deeper bundle discount lowers the price; the inverse rounds up in the merchant's favour.

    **Counterfactual:** floor :func:`credits_at_discount_micros` instead of ceiling and a payment
    would buy less credit than it was quoted; drop the range guard and a 100% discount would price
    credit at nothing (a divide-by-zero on the inverse), i.e. free money.
    """
    deep = pricing.price_at_discount_micros(1_000_000, 3000)
    assert deep == 700_000
    assert deep < pricing.pre_buy_price_micros(1_000_000)
    assert pricing.credits_at_discount_micros(700_000, 3000) == 1_000_000
    for paid in (1, 7, 999, 700_003):
        credit = pricing.credits_at_discount_micros(paid, 3000)
        assert pricing.price_at_discount_micros(credit, 3000) >= paid - 1
    with pytest.raises(ValueError):
        pricing.price_at_discount_micros(1_000_000, 10_001)
    with pytest.raises(ValueError):
        pricing.credits_at_discount_micros(1_000_000, 10_000)  # 100% is not a purchase


def test_money_is_never_a_float():
    """``usd_to_micros`` refuses a float outright.

    **Counterfactual:** accept floats and ``usd_to_micros(0.005)`` silently starts from a value
    that is already not 0.005 — an approximation no later exactness can undo.
    """
    with pytest.raises(TypeError):
        usd_to_micros(0.005)
    assert format_usd(-1_234_500) == "-$1.23"
    assert format_usd(10_000) == "$0.01"


# --- the sample: bounded, stratified, deterministic --------------------------------------------
def _signals(index: int, *, bucket: uuid.UUID, template: str = "default", **kw):
    return sample_service.PageSignals(
        pdp_id=uuid.UUID(int=index),
        bucket_id=bucket,
        template_ref=template,
        diff_magnitude=kw.get("diff_magnitude", 0.0),
        judge_tier=kw.get("judge_tier", 1),
        judge_outcome=kw.get("judge_outcome", "pass"),
        revenue=kw.get("revenue"),
    )


def _sampler(plan_pages: int, *, revenue_threshold: float | None = None, seed: str = "run-a"):
    target = sample_service.sample_target(plan_pages)
    return sample_service.RunSampler(
        target=target,
        plan_pages=plan_pages,
        quotas=sample_service._quotas(target),
        revenue_threshold=revenue_threshold,
        seed=seed,
    )


@pytest.mark.parametrize("batch", [1, 10, 26, 100, 5_000, 250_000])
def test_the_sample_never_grows_with_the_batch(batch):
    """~25 at most, whatever the run's size — and never past the ~50 ceiling (spec 01 §12.8).

    **Counterfactual:** drop the ``min(SAMPLE_TARGET, …)`` and size the sample as a tenth of the
    batch and this fails from ``batch=260`` up; at 250,000 pages it would hand a human 25,000
    pages to look at, which is coverage pretending to be a sample.
    """
    target = sample_service.sample_target(batch)
    assert target <= sample_service.SAMPLE_TARGET
    assert target <= sample_service.SAMPLE_CAP
    assert target <= batch

    sampler = _sampler(batch, revenue_threshold=1.0)
    offered = min(batch, 400)
    taken = 0
    for i in range(1, offered + 1):
        # Every page qualifies for several strata at once, so only the bound can stop the sampler.
        if sampler.offer(
            _signals(
                i,
                bucket=uuid.UUID(int=i % 7 + 1),
                template=f"t{i % 5}",
                judge_tier=2,
                diff_magnitude=1.0,
                revenue=10.0,
            )
        ):
            taken += 1
    assert taken == min(target, offered)
    assert sampler.room == 0 or offered < target


def test_a_run_too_small_for_a_sample_gets_none_rather_than_being_free():
    """A four-page run's sample is empty — the sample is a sample, never the batch.

    **Counterfactual:** drop :data:`SAMPLE_MAX_FRACTION` (target = ``min(25, plan)``) and this
    fails with a target of 4: every page of a four-page run would be sampled, the run would bill
    **nothing**, and planning 05 §2's "a 100-listing run that buckets 12 bills 88 units" would be
    false for every small run pdpd ever does.
    """
    assert sample_service.sample_target(4) == 0
    assert sample_service.sample_target(9) == 0
    assert sample_service.sample_target(10) == 1
    assert sample_service.sample_target(1_000) == sample_service.SAMPLE_TARGET
    sampler = _sampler(4)
    assert sampler.offer(_signals(1, bucket=uuid.UUID(int=1), judge_tier=2)) is None


def test_coverage_comes_first_so_a_bucket_is_never_unseen():
    """*"one per template/bucket"* — the first page of each bucket is taken for coverage (§12.8).

    **Counterfactual:** offer the signal strata before coverage and this fails: with the quotas
    spent on near-misses, a merchant could be told a whole bucket is fine having seen none of it.
    """
    sampler = _sampler(300)
    buckets = [uuid.UUID(int=i + 1) for i in range(4)]
    strata = [
        sampler.offer(_signals(i + 1, bucket=buckets[i], template="default")) for i in range(4)
    ]
    assert strata == [sample_service.PER_BUCKET] * 4
    # A second page from a covered bucket, on a template not yet seen, takes the template slot.
    assert (
        sampler.offer(_signals(99, bucket=buckets[0], template="pagefly"))
        == sample_service.PER_TEMPLATE
    )


def test_each_signal_stratum_selects_on_its_own_measured_threshold():
    """Near-miss, largest diff and top revenue each take a page, and each is labelled.

    **Counterfactual:** delete the near-miss stratum and this fails; §12.8 names the strata, and a
    sample that quietly dropped one would still *look* stratified while systematically hiding the
    pages the judge had something to say about.
    """
    bucket = uuid.UUID(int=1)
    sampler = _sampler(300, revenue_threshold=1_000.0)
    sampler.covered_buckets.add(bucket)
    sampler.covered_templates.add("default")

    assert sampler.offer(_signals(1, bucket=bucket, judge_tier=2)) == (
        sample_service.JUDGE_NEAR_MISS
    )
    assert sampler.offer(_signals(2, bucket=bucket, judge_outcome="soft_fail")) == (
        sample_service.JUDGE_NEAR_MISS
    )
    assert (
        sampler.offer(
            _signals(3, bucket=bucket, diff_magnitude=sample_service.LARGE_DIFF_THRESHOLD)
        )
        == sample_service.LARGEST_DIFF
    )
    assert sampler.offer(_signals(4, bucket=bucket, revenue=5_000.0)) == (
        sample_service.TOP_REVENUE
    )


def test_a_page_that_qualifies_for_no_stratum_is_billed():
    """The sampler's default answer is ``None`` — i.e. *charge for this page*.

    **Counterfactual:** return a stratum when nothing matched and every page would be free; the
    meter would bill nothing at all, which is the failure mode a "bills nothing" feature is one
    line away from.
    """
    bucket = uuid.UUID(int=1)
    sampler = _sampler(300, revenue_threshold=1_000.0)
    sampler.covered_buckets.add(bucket)
    sampler.covered_templates.add("default")
    unremarkable = [i for i in range(1_000, 1_400) if not sampler._random_hit(uuid.UUID(int=i))]
    assert unremarkable, "the seeded coin flip cannot select every page"
    for i in unremarkable[:20]:
        assert sampler.offer(_signals(i, bucket=bucket, diff_magnitude=0.01, revenue=1.0)) is None


def test_a_stratum_with_no_data_contributes_nothing_rather_than_guessing():
    """No revenue read for this store → no top-revenue pages at all.

    **Counterfactual:** default the threshold to ``0.0`` when nothing was measured and this fails:
    every page would qualify as "top revenue", i.e. pdpd would state a finding about a store's
    best sellers from a distribution it never read.
    """
    bucket = uuid.UUID(int=1)
    sampler = _sampler(300, revenue_threshold=None)
    sampler.covered_buckets.add(bucket)
    sampler.covered_templates.add("default")
    for i in range(1, 20):
        assert sampler.offer(_signals(500_000 + i, bucket=bucket, revenue=999_999.0)) in (
            None,
            sample_service.RANDOM,
        )


def test_the_revenue_threshold_needs_a_distribution_not_a_number():
    """Fewer than a handful of readings → no threshold, so the stratum stands down.

    **Counterfactual:** compute a percentile from one reading and this fails — pdpd would call a
    single observed SKU the store's top decile.
    """
    assert sample_service._revenue_threshold([10.0, 20.0]) is None
    assert sample_service._revenue_threshold([1.0, 2.0, 3.0, 4.0, 5.0]) == 5.0


def test_the_random_stratum_is_seeded_by_the_run_and_stable_across_resumes():
    """The same run picks the same "random" pages every time it is asked.

    **Counterfactual:** use :func:`random.random` and this fails: a killed-and-resumed claim would
    pick different pages, so one run could end up handing out two samples' worth of free pages.
    """
    a = _sampler(300, seed="run-a")
    b = _sampler(300, seed="run-a")
    c = _sampler(300, seed="run-b")
    ids = [uuid.UUID(int=i) for i in range(1, 300)]
    assert [a._random_hit(i) for i in ids] == [b._random_hit(i) for i in ids]
    assert [a._random_hit(i) for i in ids] != [c._random_hit(i) for i in ids]


def test_no_single_signal_stratum_can_eat_the_sample():
    """Per-stratum quotas: a run of nothing but near-misses does not fill the sample with them.

    Scoped to the **signal** strata — coverage is unquota'd on purpose and the test below
    measures that, so this one starts with both coverage sets already satisfied.

    **Counterfactual:** drop the quotas and this fails — the first stratum in the offer order
    takes every slot, and "stratified" degrades to "sorted by whichever signal fired first".
    """
    bucket = uuid.UUID(int=1)
    sampler = _sampler(1_000)
    sampler.covered_buckets.add(bucket)
    sampler.covered_templates.add("default")
    taken = [sampler.offer(_signals(i, bucket=bucket, judge_tier=2)) for i in range(1, 100)]
    near = [t for t in taken if t == sample_service.JUDGE_NEAR_MISS]
    assert near, "the near-miss stratum must select something"
    assert len(near) <= sample_service.SAMPLE_TARGET * 3 // 10
    assert len([t for t in taken if t]) < sample_service.SAMPLE_TARGET


def test_coverage_is_unquotad_and_can_fill_the_whole_sample():
    """``per_bucket`` / ``per_template`` have no quota — a bucket-per-page plan is all coverage.

    This pins the behaviour :meth:`RunSampler.offer` now states outright, because the previous
    docstring claimed the opposite ("each stratum has its own quota so no single one can eat the
    sample") and nothing measured it. Every page here is *also* a near-miss with a maximal diff
    and top revenue, so if coverage were quota'd the signal strata would take a share.

    **Counterfactual, run:** make the coverage strata quota-checked the way the signals are
    (an entry in :func:`_quotas` *and* the same ``quotas.get(...) > 0`` guard on the two coverage
    branches) and this fails — which is the point: whichever way the precedence is ruled, it is
    now ruled by a test rather than by a sentence.
    """
    sampler = _sampler(1_000, revenue_threshold=1.0)
    taken = [
        sampler.offer(
            _signals(
                i,
                bucket=uuid.UUID(int=i),
                template=f"t{i}",
                judge_tier=2,
                diff_magnitude=1.0,
                revenue=5_000.0,
            )
        )
        for i in range(1, 100)
    ]
    selected = [t for t in taken if t]
    assert len(selected) == sample_service.SAMPLE_TARGET == sampler.target
    assert set(selected) == {sample_service.PER_BUCKET}, (
        "coverage is deliberately unbounded — the sample can be entirely per-bucket"
    )


# --- the webhook signature ----------------------------------------------------------------------
def test_a_genuine_signature_verifies_and_a_tampered_body_does_not():
    """The HMAC is over ``"<t>.<raw body>"`` — Stripe's own scheme (planning 05 §1).

    **Counterfactual:** compare the header's digest against the digest of the body alone (dropping
    the timestamp prefix) and the tampered-body case still fails, but the stale-signature test
    below stops meaning anything — the two together are what make verification real rather than a
    string comparison against a fixture.
    """
    secret = "whsec_test_abc"
    body = b'{"id":"evt_1","type":"checkout.session.completed"}'
    header = stripe.sign_payload(body, secret)
    assert stripe.verify_signature(body, header, secret) > 0
    with pytest.raises(stripe.SignatureInvalid):
        stripe.verify_signature(body + b" ", header, secret)
    with pytest.raises(stripe.SignatureInvalid):
        stripe.verify_signature(body, header, "whsec_test_wrong")
    with pytest.raises(stripe.SignatureInvalid):
        stripe.verify_signature(body, None, secret)
    with pytest.raises(stripe.SignatureInvalid):
        stripe.verify_signature(body, "t=123", secret)


def test_a_stale_signature_is_refused_even_though_it_is_valid():
    """A captured delivery replayed tomorrow has a perfect signature and must still fail.

    **Counterfactual:** drop the tolerance check and this fails — and anyone who captured one
    delivery could credit a balance with it forever.
    """
    secret = "whsec_test_abc"
    body = b"{}"
    old = int(time.time()) - stripe.DEFAULT_TOLERANCE_SECONDS - 60
    header = stripe.sign_payload(body, secret, timestamp=old)
    with pytest.raises(stripe.SignatureInvalid):
        stripe.verify_signature(body, header, secret)
    # …and it verifies when the clock is where the signature says it is.
    assert stripe.verify_signature(body, header, secret, now=old) == old


def test_live_keys_and_live_events_are_refused():
    """Test mode is enforced, not documented (the standing constraint for this milestone).

    **Counterfactual:** make :func:`assert_test_mode` a no-op and this fails — and a live key
    could be configured, or a live-mode event could credit a balance, with nothing to stop it.
    """
    with pytest.raises(stripe.LiveModeRefused):
        stripe.StripeTestModeGateway("sk_live_deadbeef")
    with pytest.raises(stripe.LiveModeRefused):
        stripe.assert_test_mode(livemode=True)
    stripe.assert_test_mode(api_key="sk_test_ok", livemode=False)


def test_the_stub_gateway_talks_to_nothing_and_is_test_mode():
    """The suite's gateway mints a session and makes no claim about Stripe's behaviour."""
    gateway = stripe.StubPaymentGateway()
    session = gateway.create_checkout_session(
        store_id=uuid.UUID(int=1), amount_micros=750_000, credit_micros=1_000_000, memo="x"
    )
    assert session.session_id.startswith("cs_test_")
    assert session.livemode is False
    assert replace(session, livemode=True).livemode is True
