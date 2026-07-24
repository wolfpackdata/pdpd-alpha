"""Bucket derivation — pdpd defines the buckets, the user only orders them (spec 01 §12.5).

The catalog's *natural breaks* — collections, tags, URL structure, product type, vendor/brand,
template — are read from M1's ``catalog_dimensions`` work (the per-page facts the same scan
produces). This module turns a resolved page set into a bucket plan with three guarantees:

* **Disjoint.** Every page lands in exactly one bucket. That is true of the derivation
  (:func:`derive_buckets` assigns each page a single primary value) *and* of the record
  (``bulk_bucket_member`` carries a unique ``(bulk_run_id, pdp_id)``), so it survives a bug as well
  as a review.
* **Non-empty.** A bucket exists because pages are in it; there is no empty bucket to skip past,
  and ``bulk_bucket.size > 0`` is a CHECK.
* **Announced when it is a fallback.** No usable structure → size-based tranches, and the plan says
  so out loud (``derivation='size_fallback'``, :attr:`BucketPlan.announced`). pdpd never presents a
  tranche as if it were a natural break.

* **The announcement names only dimensions pdpd measured.** A fallback is a finding about the
  dimensions this selection actually had values for (:attr:`BucketPlan.dimensions_with_data`).
  Anything pdpd holds no data for is reported as *unavailable*
  (:attr:`BucketPlan.dimensions_without_data`) and gets no finding — telling a merchant their
  collections do not split their catalog, having never read their collections, is the same defect
  :class:`pdpd.stores.bulk_setup.SelectionRuleUnresolvable` exists to refuse. Collection membership
  is measured wherever the adapter surfaces it (issue #80): on a Shopify/BigCommerce ingest the
  collection dimension carries real values and may be named, and it is reported *unavailable* only
  for a platform that surfaces none — never as a break that failed.
  **And a finding says how much data it rests on.** "Examined" means *at least one page carried a
  value*, which can be one page in ten thousand — so the plan carries the counted coverage
  (:attr:`BucketPlan.coverage` over :attr:`BucketPlan.coverage_of` pages) and the announcement
  states it inline ("tags (3 of 480 pages)"). The merchant reads how strong the finding is instead
  of being asked to assume it.
  **And "pdpd holds data for it" is not "pdpd weighed it."** Coverage is read for every candidate;
  the split search stops at the first usable one. Those are two different facts about the same
  dimension, so the plan carries them as two fields — :attr:`BucketPlan.dimensions_considered` and
  :attr:`BucketPlan.dimensions_not_considered` partition :attr:`BucketPlan.dimensions_with_data` —
  rather than leaving a surface to render one list beside a sentence that appears to deny it
  (issue #82).

**Choosing the dimension.** The candidates are tried in the spec's own order — collection, tag,
URL, product type, vendor, template. A dimension is *usable* when every page in the set has a value
for it (so the buckets partition the whole set with nothing left over) and it yields at least two
distinct values (one bucket is not a staged rollout). The first usable candidate wins. Multi-valued
dimensions (collections, tags) need a single primary value per page: the lexicographically first
value the page carries — deterministic, explainable, and recorded, so the same catalog always
produces the same plan.

**Default order: rising uncertainty, starting from the exemplar's own bucket.** The exemplar's
bucket is first because it is the one pdpd has evidence for. The rest are ordered by a *measured*
uncertainty: the fraction of the bucket's pages whose template differs from the exemplar's — the
most like-the-evidence bucket next, the least like it last. When the exemplar's template is unknown
that fraction is not measurable, so it is **absent, not zero**: ``uncertainty`` stays ``None`` and
the order falls back to largest-first (the most established shape of the catalog first). The user
reorders whatever they like; pdpd only proposes.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.bulk import BulkBucket, BulkBucketMember, BulkRun
from pdpd.db.models.catalog import Pdp
from pdpd.stores.bulk_evidence import APPROVED, PENDING_EVIDENCE

__all__ = [
    "PageFacts",
    "DerivedBucket",
    "BucketPlan",
    "CANDIDATE_DIMENSIONS",
    "DEFAULT_TRANCHE_SIZE",
    "derive_buckets",
    "collect_page_facts",
    "persist_plan",
    "list_buckets",
    "bucket_members",
    "reorder_buckets",
    "BucketOrderError",
    "BucketPlanLocked",
    "PLANNABLE_STATES",
]

#: The run states in which a bucket plan may still be written, replaced, or **reordered** — before
#: anything has touched a page. Once a run is ``running``/``paused_between_buckets`` (or has
#: finished) the plan is the record of work in flight: ``bulk_page_outcome.bucket_id`` points at
#: these rows, so replacing them would destroy the per-page exactly-once anchor the fan-out resumes
#: from, and ``user_order`` is the queue the worker walks, so rewriting it would move the cursor.
PLANNABLE_STATES = (PENDING_EVIDENCE, APPROVED)


class BucketPlanLocked(RuntimeError):
    """The run has left the planning states — its buckets are a record, not a draft.

    :attr:`code` is the renderable name of this refusal; the message is pdpd's own words and is for
    a log (see :data:`pdpd.stores.bulk_setup.SELECTION_UNRESOLVABLE`).
    """

    code = "plan_locked"


#: The natural breaks of spec 01 §12.5, in the spec's own preference order.
CANDIDATE_DIMENSIONS = ("collection", "tag", "url", "product_type", "vendor", "template")

#: How each dimension is named to the user. The announcement is assembled from these rather than
#: from a hard-coded sentence, so it can only ever name dimensions pdpd actually looked at.
DIMENSION_LABELS = {
    "collection": "collection membership",
    "tag": "tags",
    "url": "URL shape",
    "product_type": "product type",
    "vendor": "vendor",
    "template": "template",
}

#: Pages per tranche when nothing else partitions the set. Small enough that the between-bucket
#: stop is still "a look at catalog scale" rather than a whole run.
DEFAULT_TRANCHE_SIZE = 250

SIZE_FALLBACK = "size_fallback"


class BucketOrderError(ValueError):
    """A proposed bucket order is not a permutation of this run's buckets."""


@dataclass(frozen=True)
class PageFacts:
    """One page's dimension values — the measured input to derivation.

    Multi-valued dimensions arrive as tuples; single-valued ones as optional scalars. A value pdpd
    has not measured is ``None`` / empty, and a dimension with any such page is simply not usable —
    it is never filled in with an "other" bucket that pretends to be a natural break.
    """

    pdp_id: uuid.UUID
    template_ref: str | None = None
    url: str | None = None
    title: str | None = None
    sku: str | None = None
    tags: tuple[str, ...] = ()
    collections: tuple[str, ...] = ()
    vendor: str | None = None
    product_type: str | None = None


@dataclass(frozen=True)
class DerivedBucket:
    """One bucket of a plan: what it was derived from, which pages, and how certain it is."""

    derivation: str
    value: str
    pdp_ids: tuple[uuid.UUID, ...]
    #: Fraction of pages whose template differs from the exemplar's — measured, or ``None`` when
    #: the exemplar's template is unknown (an unmeasurable number is absent, never zero).
    uncertainty: float | None = None
    is_exemplar_bucket: bool = False

    @property
    def size(self) -> int:
        return len(self.pdp_ids)


@dataclass(frozen=True)
class BucketPlan:
    """The derived buckets in their default order, plus what the user is owed as an explanation."""

    derivation: str
    buckets: tuple[DerivedBucket, ...]
    #: True when the derivation is the size fallback — the plan the UI must announce as such.
    announced: bool = False
    #: Human-readable statement of what pdpd did and why. Always populated.
    announcement: str = ""
    #: How multi-valued dimensions were reduced to one bucket per page, when that happened.
    notes: tuple[str, ...] = field(default_factory=tuple)
    #: The candidate dimensions pdpd had at least one measured value for in this selection — the
    #: only ones any finding may be stated about.
    dimensions_with_data: tuple[str, ...] = field(default_factory=tuple)
    #: The candidate dimensions pdpd had **no** data for here. Named as unavailable, never as a
    #: dimension that failed to split the catalog: that would be a finding about something nobody
    #: measured.
    dimensions_without_data: tuple[str, ...] = field(default_factory=tuple)
    #: The dimensions pdpd actually **weighed as a split for this plan** — the ones it reached
    #: while walking :data:`CANDIDATE_DIMENSIONS`, up to and including the one it stopped on.
    #:
    #: This is a different question from :attr:`dimensions_with_data`, and conflating the two is
    #: what made one response read as if it disagreed with itself (issue #82, NB-4): coverage is
    #: read for *every* dimension, while the split search stops at the first usable one. So a
    #: dimension can truthfully be one pdpd holds data for **and** one it never weighed. The
    #: announcement says "pdpd stopped before X"; ``dimensions_not_considered`` is exactly that X,
    #: so a surface can render the two lists side by side without either contradicting the prose.
    #:
    #: Invariant: ``considered`` and ``not_considered`` partition :attr:`dimensions_with_data`.
    dimensions_considered: tuple[str, ...] = field(default_factory=tuple)
    #: Dimensions pdpd holds data for here and **did not weigh** — the search stopped first. Never
    #: a finding: pdpd says nothing about how these would have split the selection.
    dimensions_not_considered: tuple[str, ...] = field(default_factory=tuple)
    #: dimension → how many pages of this selection carry a value for it. The strength of every
    #: statement in :attr:`announcement` about an examined dimension, in numbers pdpd counted.
    coverage: Mapping[str, int] = field(default_factory=dict)
    #: The pages the coverage counts were taken over — the denominator, counted, never assumed.
    coverage_of: int = 0

    @property
    def total_pages(self) -> int:
        return sum(b.size for b in self.buckets)


def url_segment(url: str | None) -> str | None:
    """The URL-structure signal a bucket keys on: the first path segment (e.g. ``/products/``)."""
    if not url:
        return None
    path = urlsplit(url).path
    first = next((seg for seg in path.split("/") if seg), "")
    return f"/{first}/" if first else "/"


def _value_for(page: PageFacts, dimension: str) -> str | None:
    """This page's single primary value for a dimension, or ``None`` when it has none."""
    if dimension == "collection":
        return min(page.collections) if page.collections else None
    if dimension == "tag":
        return min(page.tags) if page.tags else None
    if dimension == "url":
        return url_segment(page.url)
    if dimension == "product_type":
        return page.product_type or None
    if dimension == "vendor":
        return page.vendor or None
    if dimension == "template":
        return page.template_ref or None
    raise ValueError(f"unknown bucket dimension {dimension!r}")  # pragma: no cover


def _partition(pages: Sequence[PageFacts], dimension: str) -> dict[str, list[PageFacts]] | None:
    """Group the pages by their primary value, or ``None`` when the dimension is not usable.

    Usable = every page has a value (the buckets cover the whole set) **and** there are at least
    two distinct values (one bucket is not a staged rollout).
    """
    groups: dict[str, list[PageFacts]] = {}
    for page in pages:
        value = _value_for(page, dimension)
        if value is None:
            return None
        groups.setdefault(value, []).append(page)
    return groups if len(groups) >= 2 else None


def _measured_coverage(pages: Sequence[PageFacts]) -> dict[str, int]:
    """How many pages of this selection carry a value for each candidate dimension — counted."""
    return {d: sum(1 for p in pages if _value_for(p, d) is not None) for d in CANDIDATE_DIMENSIONS}


def _coverage(pages: Sequence[PageFacts]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Split the candidate dimensions into the ones pdpd measured here and the ones it did not.

    "Measured" is deliberately weak — *at least one page in this selection carries a value*. That
    is the line between a finding and a fabrication: a dimension some pages have is one pdpd looked
    at and can report on (it did not cover the set, or it did not split it); a dimension **no** page
    has is one pdpd never saw data for, and it gets no finding at all.

    **Weak is not the same as hidden.** One page in ten thousand carrying a tag is thin grounds for
    "tags did not split this selection", so the plan also carries the *counts*
    (:attr:`BucketPlan.coverage`) and the announcement states them
    (:func:`_phrase`: "tags (3 of 480 pages)"). The finding is then exactly as strong as the data
    it rests on, and the merchant can see how strong that is instead of taking pdpd's word for it.

    Collection membership is measured wherever the adapter surfaces it (issue #80): a page that
    carries a collection puts it in the first group, and a finding may name it. It falls in the
    second group only for a platform that surfaces no membership, or a selection whose pages are in
    no collection — where the announcement says *unavailable*, never that collections do not split
    the catalog, which for a store that has them is exactly the wrong claim to guess at.
    """
    coverage = _measured_coverage(pages)
    examined = tuple(d for d in CANDIDATE_DIMENSIONS if coverage[d] > 0)
    return examined, tuple(d for d in CANDIDATE_DIMENSIONS if d not in examined)


def _phrase(
    dimensions: Sequence[str],
    coverage: Mapping[str, int] | None = None,
    total: int = 0,
) -> str:
    """Name dimensions to the user; with ``coverage``, name how many pages backed each one.

    The counts are the honesty half: a dimension "pdpd examined" may have been carried by a single
    page, and a finding about it is only worth what its coverage says it is.
    """
    labels = [
        (
            DIMENSION_LABELS[d]
            if coverage is None
            else f"{DIMENSION_LABELS[d]} ({_of_pages(coverage.get(d, 0), total)})"
        )
        for d in dimensions
    ]
    if len(labels) == 1:
        return labels[0]
    return ", ".join(labels[:-1]) + f" and {labels[-1]}"


def _of_pages(carrying: int, total: int) -> str:
    return f"{carrying} of {total} {'page' if total == 1 else 'pages'}"


def _uncertainty(pages: Sequence[PageFacts], exemplar_template: str | None) -> float | None:
    """Fraction of a bucket's pages whose template differs from the exemplar's — measured."""
    if exemplar_template is None or not pages:
        return None
    differing = sum(1 for p in pages if p.template_ref != exemplar_template)
    return differing / len(pages)


def _tranches(pages: Sequence[PageFacts], tranche_size: int) -> list[tuple[str, list[PageFacts]]]:
    """Deterministic size-based tranches — the announced no-usable-structure fallback."""
    ordered = sorted(pages, key=lambda p: (p.sku or "", p.url or "", p.title or "", str(p.pdp_id)))
    chunks: list[tuple[str, list[PageFacts]]] = []
    for index in range(0, len(ordered), tranche_size):
        chunk = ordered[index : index + tranche_size]
        chunks.append((f"tranche {len(chunks) + 1}", chunk))
    return chunks


def derive_buckets(
    pages: Iterable[PageFacts],
    *,
    exemplar_pdp_id: uuid.UUID | None = None,
    tranche_size: int = DEFAULT_TRANCHE_SIZE,
) -> BucketPlan:
    """Derive the buckets for a resolved page set — pure, deterministic, no I/O.

    Returns buckets already in their **default order**: the exemplar's own bucket first, then
    rising uncertainty. The user reorders; pdpd never asks them to define a bucket.
    """
    pages = list(pages)
    if not pages:
        return BucketPlan(
            derivation=SIZE_FALLBACK,
            buckets=(),
            announced=True,
            announcement="This selection matches no pages, so there is nothing to group.",
            dimensions_without_data=CANDIDATE_DIMENSIONS,
        )

    examined, unavailable = _coverage(pages)
    coverage = _measured_coverage(pages)
    total = len(pages)
    by_id = {p.pdp_id: p for p in pages}
    exemplar = by_id.get(exemplar_pdp_id) if exemplar_pdp_id is not None else None
    exemplar_template = exemplar.template_ref if exemplar is not None else None

    notes: list[str] = []
    chosen: str | None = None
    groups: dict[str, list[PageFacts]] | None = None
    for dimension in CANDIDATE_DIMENSIONS:
        groups = _partition(pages, dimension)
        if groups is not None:
            chosen = dimension
            break

    if chosen is None or groups is None:
        chunks = _tranches(pages, tranche_size)
        buckets = tuple(
            DerivedBucket(
                derivation=SIZE_FALLBACK,
                value=label,
                pdp_ids=tuple(p.pdp_id for p in chunk),
                uncertainty=_uncertainty(chunk, exemplar_template),
                is_exemplar_bucket=exemplar is not None and exemplar in chunk,
            )
            for label, chunk in chunks
        )
        buckets = _order(buckets)
        # The announcement may name ONLY dimensions this selection was actually measured on. The
        # finding sentence is built from `examined`; anything pdpd had no data for is reported as
        # unavailable in its own sentence and carries no finding.
        #
        # It is also **the merchant's own sentence**, rendered verbatim on the ordering step, so it
        # is written in the words that screen uses — *ranges*, *groups* — and never in pdpd's
        # internal ones. `test_the_announcement_is_written_in_merchant_words` is the enforcement.
        if examined:
            finding = (
                f"pdpd found no usable structure in the dimensions it measured for this selection "
                f"— {_phrase(examined, coverage, total)} — so these ranges are same-sized batches "
                f"of up to {tranche_size} pages, not natural breaks."
            )
        else:
            finding = (
                "pdpd found no usable structure to group this selection by: it has no measured "
                f"values for any of the dimensions it groups on, so these ranges are same-sized "
                f"batches of up to {tranche_size} pages, not natural breaks."
            )
        caveat = (
            f" pdpd has no data for {_phrase(unavailable)} on these pages, so it was not examined "
            "and pdpd says nothing about whether it would have split them."
            if unavailable
            else ""
        )
        return BucketPlan(
            derivation=SIZE_FALLBACK,
            buckets=buckets,
            announced=True,
            announcement=finding + caveat,
            dimensions_with_data=examined,
            dimensions_without_data=unavailable,
            # The fallback is reached only by walking every candidate and finding none usable, so
            # every dimension pdpd had data for here was weighed. Nothing was left unconsidered.
            dimensions_considered=examined,
            dimensions_not_considered=(),
            coverage=coverage,
            coverage_of=total,
        )

    if chosen in ("collection", "tag"):
        notes.append(
            f"Pages carrying more than one {chosen} are grouped by their first {chosen} "
            "alphabetically, so every page lands in exactly one range."
        )

    buckets = tuple(
        DerivedBucket(
            derivation=chosen,
            value=value,
            pdp_ids=tuple(p.pdp_id for p in members),
            uncertainty=_uncertainty(members, exemplar_template),
            is_exemplar_bucket=exemplar is not None and exemplar in members,
        )
        for value, members in sorted(groups.items())
    )
    buckets = _order(buckets)
    measured = exemplar_template is not None
    # What pdpd may say here is exactly what it did: walk CANDIDATE_DIMENSIONS in the spec's fixed
    # order and stop at the first that covers every page and yields more than one bucket. It ranked
    # no split against any other — it never even looked at the dimensions after the one it stopped
    # on — so "the catalog's clearest natural break here" was a comparative claim across dimensions
    # pdpd had not compared, and several it had not measured at all. The announcement now names the
    # dimension it split by, the ones it examined first and why they were not usable, the ones it
    # had no data for, and the ones it never got to; no superlative survives.
    index = CANDIDATE_DIMENSIONS.index(chosen)
    tried_first = tuple(d for d in CANDIDATE_DIMENSIONS[:index] if d in examined)
    never_reached = tuple(d for d in CANDIDATE_DIMENSIONS[index + 1 :] if d in examined)
    announcement = (
        f"pdpd split this selection by {DIMENSION_LABELS[chosen]} ({len(buckets)} ranges): it "
        "takes the dimensions it groups on in a fixed order and stops at the first that has a "
        "value for every page in the selection and yields more than one range."
        + (
            f" It measured {_phrase(tried_first, coverage, total)} first, which did not both "
            "cover every page and split it in two."
            if tried_first
            else ""
        )
        + (
            f" pdpd has no data for {_phrase(unavailable)} on these pages, so it was not examined "
            "and pdpd says nothing about how it would have split this selection."
            if unavailable
            else ""
        )
        + (
            f" pdpd stopped before {_phrase(never_reached)}, so it makes no claim about how this "
            "split compares with those."
            if never_reached
            else ""
        )
        + " "
        + (
            "They are ordered from the range the page you checked is in outward, most like it "
            "first."
            if measured
            else "The template of the page you checked is unknown, so pdpd cannot measure how "
            "like it each range is; the order is largest range first. Reorder them as you see fit."
        )
    )
    return BucketPlan(
        derivation=chosen,
        buckets=buckets,
        announced=False,
        announcement=announcement,
        notes=tuple(notes),
        dimensions_with_data=examined,
        dimensions_without_data=unavailable,
        # The two halves of `examined` the announcement already distinguishes in prose, now
        # distinguished in the payload too (issue #82, NB-4): what pdpd weighed, and what it
        # holds data for but stopped before.
        dimensions_considered=(*tried_first, chosen),
        dimensions_not_considered=never_reached,
        coverage=coverage,
        coverage_of=total,
    )


def _order(buckets: Sequence[DerivedBucket]) -> tuple[DerivedBucket, ...]:
    """Default order: the exemplar's bucket first, then rising uncertainty (largest as tiebreak)."""

    def key(bucket: DerivedBucket) -> tuple:
        return (
            0 if bucket.is_exemplar_bucket else 1,
            # An unmeasurable uncertainty sorts after every measured one rather than as 0.
            (1, 0.0) if bucket.uncertainty is None else (0, bucket.uncertainty),
            -bucket.size,
            bucket.value,
        )

    return tuple(sorted(buckets, key=key))


# --- gathering the measured facts --------------------------------------------------------------
def collect_page_facts(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    pdp_ids: Sequence[uuid.UUID],
    adapter=None,
    collections_by_pdp: Mapping[uuid.UUID, tuple[str, ...]] | None = None,
) -> tuple[PageFacts, ...]:
    """Read the dimension facts for a resolved set — index columns, plus the adapter's taxonomy.

    ``template_ref``, ``url``, ``title`` and ``sku`` come from the ``pdp`` identifier index (already
    ingested). Tags, vendor and product type come from the platform read, one call per *distinct
    product* (variants share a product), through the adapter's rate budget. With no adapter the
    facts are index-only — honest, and usually enough for the URL/template dimensions.

    Collection membership (issue #80) is read from the *same* per-product adapter call, for a
    platform whose ``capabilities().surfaces_collection_membership`` is declared — so on the
    production path :attr:`PageFacts.collections` is populated and the collection dimension is
    measured for real. A platform that surfaces none leaves it empty, and the plan's announcement
    reports the dimension as *unavailable* rather than as one that failed to split the catalog.
    ``collections_by_pdp`` is an explicit override for a caller that has already resolved
    membership (or a test with no adapter); when given for a page it wins over the adapter read.

    A product the platform will not serve (deleted since ingest, for instance) contributes **no
    taxonomy** rather than blowing up the whole derivation — and, because a dimension is usable only
    with full coverage, that page's absence disqualifies the dimensions it would have fed instead of
    quietly guessing a value for it. Rate-budget and transport failures are *not* swallowed: they
    propagate, because a throttled read is a reason to slow down, not a reason to bucket blind.
    """
    rows = (
        db.execute(
            select(Pdp).where(Pdp.store_id == store_id, Pdp.id.in_(list(pdp_ids))).order_by(Pdp.id)
        )
        .scalars()
        .all()
    )

    # Collections are read from the same per-product adapter call — but only when the platform
    # declares it surfaces membership (issue #80). A platform that does not leaves collections
    # empty, and the plan reports the dimension as *unavailable* rather than as one that failed to
    # split the catalog. An explicit ``collections_by_pdp`` still overrides, for a caller that has
    # already resolved membership (or a test that has no adapter).
    read_collections = adapter is not None and adapter.capabilities().surfaces_collection_membership
    product_taxonomy: dict[
        str, tuple[tuple[str, ...], str | None, str | None, tuple[str, ...]]
    ] = {}
    if adapter is not None:
        for platform_product_id in sorted({r.platform_product_id for r in rows}):
            try:
                product = adapter.read_product(platform_product_id)
            except KeyError:
                # The platform no longer has this product. Absent taxonomy, not invented taxonomy.
                continue
            product_taxonomy[platform_product_id] = (
                tuple(product.tags),
                product.vendor,
                product.product_type,
                tuple(product.collections) if read_collections else (),
            )

    facts: list[PageFacts] = []
    for row in rows:
        tags, vendor, product_type, product_collections = product_taxonomy.get(
            row.platform_product_id, ((), None, None, ())
        )
        # An explicit membership map wins; otherwise the adapter's per-product read supplies it.
        if collections_by_pdp is not None and row.id in collections_by_pdp:
            collections = tuple(collections_by_pdp[row.id])
        else:
            collections = product_collections
        facts.append(
            PageFacts(
                pdp_id=row.id,
                template_ref=row.template_ref,
                url=row.url,
                title=row.title,
                sku=row.sku,
                tags=tags,
                collections=collections,
                vendor=vendor,
                product_type=product_type,
            )
        )
    return tuple(facts)


# --- persistence -------------------------------------------------------------------------------
def persist_plan(db: DbSession, *, bulk_run_id: uuid.UUID, plan: BucketPlan) -> list[BulkBucket]:
    """Write a plan's buckets and their membership, replacing any previous plan for the run.

    Membership rides ``bulk_bucket_member``'s unique ``(bulk_run_id, pdp_id)``, so a plan that put a
    page in two buckets could not be written at all. Empty buckets are impossible by CHECK; this
    function never constructs one. Does not commit — the caller owns the transaction.

    **Only a run that has not started may be planned** (:data:`PLANNABLE_STATES`). Replacing the
    plan deletes every bucket and membership row for the run, so on a run that is already fanning
    out it would destroy the ordering the user chose, the per-bucket progress, and — once outcomes
    exist — the ``bulk_page_outcome.bucket_id`` anchor that makes publishing exactly-once across a
    worker death. The guard lives here rather than in the route so no future caller can skip it.
    """
    run = db.get(BulkRun, bulk_run_id)
    if run is not None and run.state not in PLANNABLE_STATES:
        raise BucketPlanLocked(
            f"this run is {run.state!r}: its buckets are the record of a run in flight and cannot "
            f"be re-derived (plannable states: {', '.join(PLANNABLE_STATES)})"
        )
    existing = (
        db.execute(select(BulkBucket).where(BulkBucket.bulk_run_id == bulk_run_id)).scalars().all()
    )
    if existing:
        db.execute(
            BulkBucketMember.__table__.delete().where(BulkBucketMember.bulk_run_id == bulk_run_id)
        )
        for row in existing:
            db.delete(row)
        db.flush()

    written: list[BulkBucket] = []
    for order, bucket in enumerate(plan.buckets):
        row = BulkBucket(
            bulk_run_id=bulk_run_id,
            derivation=bucket.derivation,
            derivation_value=bucket.value,
            user_order=order,
            size=bucket.size,
            uncertainty=bucket.uncertainty,
            state="pending",
        )
        db.add(row)
        db.flush()
        for pdp_id in bucket.pdp_ids:
            db.add(BulkBucketMember(bulk_run_id=bulk_run_id, bucket_id=row.id, pdp_id=pdp_id))
        written.append(row)
    db.flush()
    return written


def list_buckets(db: DbSession, *, bulk_run_id: uuid.UUID) -> list[BulkBucket]:
    return list(
        db.execute(
            select(BulkBucket)
            .where(BulkBucket.bulk_run_id == bulk_run_id)
            .order_by(BulkBucket.user_order)
        )
        .scalars()
        .all()
    )


def bucket_members(db: DbSession, *, bucket_id: uuid.UUID) -> list[uuid.UUID]:
    return list(
        db.execute(
            select(BulkBucketMember.pdp_id)
            .where(BulkBucketMember.bucket_id == bucket_id)
            .order_by(BulkBucketMember.pdp_id)
        )
        .scalars()
        .all()
    )


def reorder_buckets(
    db: DbSession, *, bulk_run_id: uuid.UUID, ordering: Sequence[uuid.UUID]
) -> list[BulkBucket]:
    """Apply the user's order — **the only thing the user may change about a bucket**.

    ``ordering`` must be a permutation of the run's buckets: a reorder cannot add, drop, merge or
    split one, which is what "the user orders them, never defines them" means mechanically.

    **Only a run that has not started may be reordered** (:data:`PLANNABLE_STATES`), for the same
    reason :func:`persist_plan` is gated: ``user_order`` *is* the work queue the fan-out worker
    reads, so reshuffling it under a live run would move the cursor out from under work already
    done. The order is chosen before the run starts and is then part of the record. Like the
    planning guard, this lives in the store rather than the route so no future caller can skip it.
    """
    run = db.get(BulkRun, bulk_run_id)
    if run is not None and run.state not in PLANNABLE_STATES:
        raise BucketPlanLocked(
            f"this run is {run.state!r}: its bucket order is the work queue of a run in flight and "
            f"cannot be rewritten (reorderable states: {', '.join(PLANNABLE_STATES)})"
        )
    buckets = list_buckets(db, bulk_run_id=bulk_run_id)
    known = {b.id for b in buckets}
    proposed = list(ordering)
    if len(proposed) != len(known) or set(proposed) != known:
        raise BucketOrderError(
            "a bucket order must list every bucket of this run exactly once — pdpd defines the "
            "buckets, you order them"
        )
    by_id = {b.id: b for b in buckets}
    # Park the orders out of the way first: ``(bulk_run_id, user_order)`` is unique, so a direct
    # rewrite would collide mid-permutation.
    for offset, bucket in enumerate(buckets):
        bucket.user_order = -(offset + 1)
    db.flush()
    for position, bucket_id in enumerate(proposed):
        by_id[bucket_id].user_order = position
    db.flush()
    return list_buckets(db, bulk_run_id=bulk_run_id)
