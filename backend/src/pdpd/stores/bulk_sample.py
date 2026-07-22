"""The confidence sample — bounded, stratified, and **billing nothing** (spec 01 §12.7/§12.8).

> **Confidence sample:** ~25 pages, cap ~50, **stratified** (judge near-misses, largest diffs,
> top-revenue SKUs, one per template/bucket, a couple random) — presented as a confidence sample,
> **never as the safety net**. … skipped/flagged pages **and the sample bill nothing**.

**Why the sample is chosen online, page by page, rather than at the end of the run.** "The sample
bills nothing" and "one credit event per PDP successfully published" are only compatible if the
decision *precedes* the charge — a page settled first and credited back afterwards has been
billed, however briefly, and the ledger would show it. So membership is decided **inside the
page's own transaction**, with the page's judge verdict in hand
(:attr:`pdpd.stores.publish.PublishIntent.meter_decision`), and a sampled page's debit is simply
never written. Zero events, not a debit and a refund.

That forces each stratum to be a **threshold on measured signals** rather than a rank over the
finished run — a page cannot know at commit time whether its diff is the run's largest. The
thresholds below are therefore **policy lines, not measurements**, in exactly the sense
:mod:`pdpd.stores.bulk_pipeline`'s ``MIN_STRUCTURE_SIMILARITY`` is: the page's number is measured
and reported, and the line it was compared against is stated. Every sampled page records **which**
stratum selected it (``bulk_page_outcome.sample_stratum``), so the user is told why a page is in
front of them.

**Why the sample is bounded twice.** :data:`SAMPLE_TARGET` (~25) is the §12.8 size and it never
grows with the batch. :data:`SAMPLE_MAX_FRACTION` is the second bound, and it exists because of a
tension worth naming: the meter's unit is one published page, and planning 05 §2's worked example
bills **88 of 88** published pages. A sample that could be the whole run would make small runs
free, which is not what either document means by *a sample*. So the sample is at most one tenth of
the run's plan — a 40-page run offers four pages for a look, a 4-page run offers none and the
report says so. Deliberately a policy line, cited, and the reason it exists is written here rather
than left for someone to infer from a constant.

**Resume-safe.** The sampler's quotas are rebuilt at the start of every claim from the sampled
rows already on ``bulk_page_outcome``, so a killed and resumed run continues one sample rather
than starting a second.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field

import sqlalchemy as sa
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.bulk import BulkBucketMember, BulkPageOutcome, BulkRun
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.metrics import MetricsObservation

__all__ = [
    "SAMPLE_TARGET",
    "SAMPLE_CAP",
    "SAMPLE_MAX_FRACTION",
    "RANDOM_PAGES",
    "LARGE_DIFF_THRESHOLD",
    "TOP_REVENUE_PERCENTILE",
    "STRATA",
    "PageSignals",
    "RunSampler",
    "SampledPage",
    "ConfidenceSample",
    "sample_target",
    "build_sampler",
    "read_sample",
]

#: About 25 pages — the §12.8 size. **Independent of the batch**: a 200-page run and a 200,000-page
#: run both offer about this many, because a sample that scaled would be pretending to be coverage
#: and no human reviews 20,000 pages either way.
SAMPLE_TARGET = 25
#: The absolute ceiling of §12.8. :func:`sample_target` can never exceed it; asserted in the tests
#: so a future change to the sizing rule cannot quietly walk past it.
SAMPLE_CAP = 50
#: The second bound — see the module docstring. A **policy line** (planning 05 §2's worked example
#: is what it protects), not a measurement.
SAMPLE_MAX_FRACTION = 0.10
#: The "couple random" of §12.8 — the pages no signal would have surfaced.
RANDOM_PAGES = 2
#: A page whose visible prose moved at least this far is a *large diff* (0.0 identical … 1.0
#: nothing in common, :func:`pdpd.stores.bulk_pipeline.measure_diff_magnitude`). Policy line.
LARGE_DIFF_THRESHOLD = 0.5
#: A SKU at or above this percentile of the plan's **measured** trailing-30d revenue is a
#: top-revenue SKU. Computed from the store's own observations, or absent when the platform has
#: reported none — a stratum with no data contributes nothing rather than guessing.
TOP_REVENUE_PERCENTILE = 0.9
#: How many measured revenue readings the plan needs before a percentile means anything. Below it
#: pdpd has a number but not a distribution, and it declines to rank on one.
MIN_REVENUE_READINGS = 5

JUDGE_NEAR_MISS = "judge_near_miss"
LARGEST_DIFF = "largest_diff"
TOP_REVENUE = "top_revenue"
PER_BUCKET = "per_bucket"
PER_TEMPLATE = "per_template"
RANDOM = "random"

#: In the order §12.8 lists them, and in the order the sampler offers a page to them.
STRATA = (PER_BUCKET, PER_TEMPLATE, JUDGE_NEAR_MISS, LARGEST_DIFF, TOP_REVENUE, RANDOM)

#: The window whose revenue the top-revenue stratum reads — trailing 30 days is the one window
#: every tier has (spec 01 §14), so the stratum works on free and paid alike.
_REVENUE_WINDOW = "30d"


def sample_target(plan_pages: int) -> int:
    """How many pages this run's sample may hold: ``min(~25, a tenth of the plan)``.

    Bounded by both numbers on purpose (module docstring): the first keeps the sample from growing
    with the batch, the second keeps it from *being* the batch.
    """
    if plan_pages <= 0:
        return 0
    return min(SAMPLE_TARGET, SAMPLE_CAP, int(plan_pages * SAMPLE_MAX_FRACTION))


@dataclass(frozen=True)
class PageSignals:
    """Everything measured about one page at the moment its publish transaction is open.

    All six are readings, not estimates: the bucket and template are the run's own plan rows, the
    diff is :func:`pdpd.stores.bulk_pipeline.measure_diff_magnitude` over the body that was live
    and the body being published, the judge fields are this page's verdict, and the revenue is the
    store's latest platform observation (``None`` where the platform reported none).
    """

    pdp_id: uuid.UUID
    bucket_id: uuid.UUID | None
    template_ref: str | None
    diff_magnitude: float | None
    judge_tier: int | None
    judge_outcome: str | None
    revenue: float | None


@dataclass
class RunSampler:
    """Decides, page by page, whether a page joins the run's confidence sample.

    Stateful and per-claim: :func:`build_sampler` rebuilds it from the sampled rows already
    recorded, so a resumed run continues the same sample. :meth:`offer` is called **inside** the
    page's publish transaction and its answer decides whether the page is debited at all.
    """

    target: int
    plan_pages: int
    quotas: dict[str, int]
    revenue_threshold: float | None
    seed: str
    taken: int = 0
    covered_buckets: set[uuid.UUID] = field(default_factory=set)
    covered_templates: set[str | None] = field(default_factory=set)

    @property
    def room(self) -> int:
        return max(0, self.target - self.taken)

    def _random_hit(self, pdp_id: uuid.UUID) -> bool:
        """A deterministic stand-in for a coin flip: seeded by the run, stable across resumes.

        ``random.random()`` would give a different sample every time a claim restarted, and two
        people looking at the same finished run would see different pages.
        """
        if self.plan_pages <= 0:
            return False
        digest = hashlib.sha256(f"{self.seed}:{pdp_id}".encode()).digest()
        return int.from_bytes(digest[:8], "big") % self.plan_pages < RANDOM_PAGES

    def offer(self, signals: PageSignals) -> str | None:
        """The stratum that takes this page, or ``None`` — the page is then billed normally.

        Coverage first (*one per template/bucket*), then the signal strata in §12.8's order.

        **The two coverage strata are deliberately unquota'd**, and that is a real consequence,
        not a formality: they are bounded only by how many distinct buckets and templates the
        plan holds, so a plan with more of those than :attr:`target` fills the whole sample with
        coverage and no signal stratum ever runs. That is the intended precedence — §12.8 asks
        for *one per template/bucket* and being shown a page from every bucket beats being shown
        the near-misses of some of them — but it means "each stratum has its own share" is true
        only of the **signal** strata below, which do carry per-stratum quotas
        (:func:`_quotas`) so no one of them can eat what coverage leaves. Measured in
        ``test_coverage_is_unquotad_and_can_fill_the_whole_sample``.
        """
        if self.room <= 0:
            return None

        if signals.bucket_id is not None and signals.bucket_id not in self.covered_buckets:
            self.covered_buckets.add(signals.bucket_id)
            self.covered_templates.add(signals.template_ref)
            self.taken += 1
            return PER_BUCKET

        if signals.template_ref not in self.covered_templates:
            self.covered_templates.add(signals.template_ref)
            self.taken += 1
            return PER_TEMPLATE

        near_miss = signals.judge_tier == 2 or signals.judge_outcome == "soft_fail"
        candidates = (
            (JUDGE_NEAR_MISS, near_miss),
            (
                LARGEST_DIFF,
                signals.diff_magnitude is not None
                and signals.diff_magnitude >= LARGE_DIFF_THRESHOLD,
            ),
            (
                TOP_REVENUE,
                self.revenue_threshold is not None
                and signals.revenue is not None
                and signals.revenue >= self.revenue_threshold,
            ),
            (RANDOM, self._random_hit(signals.pdp_id)),
        )
        for stratum, qualifies in candidates:
            if qualifies and self.quotas.get(stratum, 0) > 0:
                self.quotas[stratum] -= 1
                self.taken += 1
                return stratum
        return None


def _quotas(target: int) -> dict[str, int]:
    """Per-stratum shares of the target for the **signal** strata.

    Coverage (``per_bucket`` / ``per_template``) has no entry here on purpose — see
    :meth:`RunSampler.offer`. These four shares stop any one *signal* from taking everything
    coverage left.
    """
    return {
        JUDGE_NEAR_MISS: max(1, target * 3 // 10),
        LARGEST_DIFF: max(1, target * 3 // 10),
        TOP_REVENUE: max(1, target * 2 // 10),
        RANDOM: min(RANDOM_PAGES, max(1, target)),
    }


def plan_revenue(db: DbSession, *, run: BulkRun) -> dict[uuid.UUID, float]:
    """Latest trailing-30d revenue for the run's planned pages, **only where reported**.

    Absence is absence (spec 03 §6): a SKU with no observation, or an observation whose ``kpis``
    carry no ``revenue``, is simply not in the map. Never a zero — that would rank an unmeasured
    page as the store's worst seller rather than as the unmeasured page it is.
    """
    latest = (
        sa.select(
            MetricsObservation.pdp_id.label("pdp_id"),
            sa.func.max(MetricsObservation.observed_at).label("observed_at"),
        )
        .where(
            MetricsObservation.store_id == run.store_id,
            MetricsObservation.window == _REVENUE_WINDOW,
            MetricsObservation.pdp_id.in_(
                sa.select(BulkBucketMember.pdp_id).where(BulkBucketMember.bulk_run_id == run.id)
            ),
        )
        .group_by(MetricsObservation.pdp_id)
        .subquery()
    )
    rows = db.execute(
        sa.select(MetricsObservation.pdp_id, MetricsObservation.kpis).join(
            latest,
            sa.and_(
                MetricsObservation.pdp_id == latest.c.pdp_id,
                MetricsObservation.observed_at == latest.c.observed_at,
            ),
        )
    ).all()
    out: dict[uuid.UUID, float] = {}
    for pdp_id, kpis in rows:
        revenue = (kpis or {}).get("revenue")
        amount = revenue.get("amount") if isinstance(revenue, dict) else revenue
        if amount is None:
            continue
        try:
            out[pdp_id] = float(amount)
        except (TypeError, ValueError):  # pragma: no cover - a platform sending nonsense
            continue
    return out


def _revenue_threshold(values: list[float]) -> float | None:
    """The plan's top-revenue line, or ``None`` when there is not enough data to draw one."""
    if len(values) < MIN_REVENUE_READINGS:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(len(ordered) * TOP_REVENUE_PERCENTILE))
    return ordered[index]


def build_sampler(db: DbSession, *, run: BulkRun) -> RunSampler:
    """Build (or rebuild, after a resume) the run's sampler from what is already recorded."""
    plan_pages = int(
        db.scalar(
            sa.select(sa.func.count())
            .select_from(BulkBucketMember)
            .where(BulkBucketMember.bulk_run_id == run.id)
        )
        or 0
    )
    target = sample_target(plan_pages)
    quotas = _quotas(target)
    sampler = RunSampler(
        target=target,
        plan_pages=plan_pages,
        quotas=quotas,
        revenue_threshold=_revenue_threshold(list(plan_revenue(db, run=run).values())),
        seed=str(run.id),
    )
    # Replay what a previous claim already sampled, so the quotas and the coverage sets continue
    # rather than reset — a resumed run must not sample a second time round.
    existing = db.execute(
        sa.select(BulkPageOutcome.bucket_id, BulkPageOutcome.sample_stratum, Pdp.template_ref)
        .join(Pdp, Pdp.id == BulkPageOutcome.pdp_id)
        .where(BulkPageOutcome.bulk_run_id == run.id, BulkPageOutcome.sampled.is_(True))
    ).all()
    for bucket_id, stratum, template_ref in existing:
        sampler.taken += 1
        if bucket_id is not None:
            sampler.covered_buckets.add(bucket_id)
        sampler.covered_templates.add(template_ref)
        if stratum in sampler.quotas:
            sampler.quotas[stratum] = max(0, sampler.quotas[stratum] - 1)
    return sampler


@dataclass(frozen=True)
class SampledPage:
    """One page in the sample, with the measured reason it is there."""

    pdp_id: uuid.UUID
    bucket_id: uuid.UUID | None
    version_id: uuid.UUID | None
    stratum: str
    diff_magnitude: float | None
    judge_tier: int | None


@dataclass(frozen=True)
class ConfidenceSample:
    """The run's confidence sample as the report presents it.

    ``strata_represented`` and ``strata_absent`` are read off the sampled rows and say exactly
    that much: which strata **contributed a page** and which did not. A stratum is absent for any
    of three reasons pdpd does not record — no page qualified, its quota was spent, or the
    sample's :attr:`target` was filled by earlier strata before it was ever offered a page — and
    the names say "absent", not "unmeasured", because pdpd cannot tell those apart from the rows
    it keeps. (An earlier draft called this ``strata_unmeasured`` and documented it as *"strata
    pdpd had no data for"*; on this unit's own twelve-page run, five strata were reported that
    way while every one of the twelve pages carried a measured diff and a judge tier — the sample
    budget was simply one page. Distinguishing the three causes needs a per-stratum
    offered/declined count that is not recorded today.) ``billed_micros`` is zero **because no
    debit was ever written** for these pages — not because one was written and refunded.
    """

    run_id: uuid.UUID
    pages: tuple[SampledPage, ...]
    plan_pages: int
    published_pages: int
    target: int
    cap: int
    #: The strata that put a page in front of the merchant, read off ``sample_stratum``.
    strata_represented: tuple[str, ...]
    #: The rest of :data:`STRATA` — contributed no page, for a reason pdpd does not record.
    strata_absent: tuple[str, ...]
    billed_micros: int = 0

    @property
    def size(self) -> int:
        return len(self.pages)


def read_sample(db: DbSession, *, run: BulkRun) -> ConfidenceSample:
    """The run's sample, read from the rows. Selects nothing and writes nothing."""
    rows = db.execute(
        sa.select(
            BulkPageOutcome.pdp_id,
            BulkPageOutcome.bucket_id,
            BulkPageOutcome.version_id,
            BulkPageOutcome.sample_stratum,
            BulkPageOutcome.diff_magnitude,
            BulkPageOutcome.judge_tier,
        )
        .where(BulkPageOutcome.bulk_run_id == run.id, BulkPageOutcome.sampled.is_(True))
        .order_by(BulkPageOutcome.pdp_id)
    ).all()
    pages = tuple(
        SampledPage(
            pdp_id=r[0],
            bucket_id=r[1],
            version_id=r[2],
            stratum=r[3] or RANDOM,
            diff_magnitude=r[4],
            judge_tier=r[5],
        )
        for r in rows
    )
    plan_pages = int(
        db.scalar(
            sa.select(sa.func.count())
            .select_from(BulkBucketMember)
            .where(BulkBucketMember.bulk_run_id == run.id)
        )
        or 0
    )
    published = int(
        db.scalar(
            sa.select(sa.func.count())
            .select_from(BulkPageOutcome)
            .where(BulkPageOutcome.bulk_run_id == run.id, BulkPageOutcome.outcome == "published")
        )
        or 0
    )
    represented = tuple(s for s in STRATA if any(p.stratum == s for p in pages))
    return ConfidenceSample(
        run_id=run.id,
        pages=pages,
        plan_pages=plan_pages,
        published_pages=published,
        target=sample_target(plan_pages),
        cap=SAMPLE_CAP,
        strata_represented=represented,
        strata_absent=tuple(s for s in STRATA if s not in represented),
    )
