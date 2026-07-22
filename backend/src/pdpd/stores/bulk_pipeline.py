"""The per-page bulk pipeline (spec 01 §12.6) — what a staged rollout does to one page.

The run's fan-out (:mod:`pdpd.workers.bulk_publish`) walks the persisted bucket plan; this module
is what it does when it arrives at a page, in the spec's own order:

1. **Pre-flight read.** The live product, read through the adapter — and therefore through the
   store's rate budget. Everything below is decided against what the platform says *now*, not
   against pdpd's index.
2. **CSS-consistency check** vs. the template the evidence was verified through
   (:func:`check_css_consistency`). A page that renders through a different template is
   **bucketed, not forced**: the preview the human approved says nothing about how this page
   renders, so pdpd records ``css_mismatch`` and moves on.
3. **Divergence check** (:func:`measure_divergence`). A page *wildly different* from the evidence
   page is **flagged and skipped** into the review bucket (``flagged_skipped``) — the run refuses
   to act and escalates to a human, which is the ruling this check exists to implement.
4. **The candidate.** The evidence page's own before → after is the transformation the human
   approved; :func:`build_candidate` turns it into the turn prompt and runs the *editor's* turn
   pipeline (fence-and-mask → gateway → verified re-injection → class-emission bound). Bulk gets
   no weaker guarantees than a hand edit because it runs the same code.
5. **Judge → field-scoped push → read-back → version commit**, by calling
   :func:`pdpd.stores.publish.publish_pdp` with a bulk intent. Bulk does not have its own
   write-back path: "no adapter may shortcut the sequence" (spec 04 §5) would be a slogan if the
   fan-out had one.

**Every page ends in exactly one ``bulk_page_outcome`` row, and that row is the idempotency
anchor.** :func:`settled_pages` is what a resumed run consults before touching anything, and the
unique ``(bulk_run_id, pdp_id)`` means a second attempt at the same page cannot even be recorded.
:func:`publish_page` writes the outcome row **in the same transaction as** the version commit and
the publish meter event — so "one credit event per successfully published page" survives a worker
death: either the page's version, its meter row and its outcome row are all there, or none of them
is and the page is simply not yet done.

**The outcome vocabulary is the schema's five values, and each one means something.**

* ``published`` — the version committed and the meter recorded. The only outcome that bills.
* ``css_mismatch`` — the page renders through a template the evidence did not.
* ``flagged_skipped`` — pdpd refused to act and wants a human: wildly different from the evidence,
  a live page that changed under the run, or a page whose body pdpd cannot own (builder/headless).
  The live page is untouched in every one of these.
* ``judge_failed`` — the preservation judge blocked the rewrite. There is no bulk override: the
  typed "publish anyway" is per-product and never bulk (spec 01 §6).
* ``error`` — pdpd tried and could not finish: the turn failed, the platform write failed and was
  rolled back, the read-back could not be verified (the page was auto-reverted), or a check could
  not be *made* at all. An unmeasurable check is an error with its reason, never a finding: pdpd
  does not report a CSS mismatch it did not measure.

A rate-budget exhaustion is **not** an outcome — nothing happened to the page. It propagates to
the worker, which parks the job with its cursor so the run slows instead of retrying (spec 01 §12
failure modes).

**The evidence page is never published to.** It is in the run's approved scope (it has to be — the
evidence must be a page the run covers), so it can be in the plan; but the human already took it
through the editor and published it live, which is what makes it evidence. Running the treatment
over it again would apply the change twice *and* commit a version superseding the exemplar the rest
of the run is authorised by. :func:`publish_page` records it as ``published`` — which is true, that
is the copy live on it — with no write and no meter event.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.interface import PlatformAdapter
from pdpd.ai.editing import run_turn
from pdpd.ai.fence_mask import extract_defined_classes
from pdpd.ai.prompt_assembly import assemble_session_prompt
from pdpd.catalog.scan import normalize_template_signal
from pdpd.db.models.bulk import BulkBucket, BulkPageOutcome, BulkRun
from pdpd.db.models.catalog import CssTemplate, Pdp
from pdpd.db.models.versions import PdpVersion
from pdpd.seams.blobstore import BlobStore
from pdpd.seams.model_gateway import ModelGateway
from pdpd.stores import bulk_sample as sample_service
from pdpd.stores import publish as publish_service
from pdpd.stores import versions as version_queries

__all__ = [
    "PUBLISHED",
    "FLAGGED_SKIPPED",
    "CSS_MISMATCH",
    "JUDGE_FAILED",
    "ERROR",
    "OUTCOMES",
    "MIN_STRUCTURE_SIMILARITY",
    "LENGTH_RATIO_BAND",
    "CssConsistency",
    "Divergence",
    "Evidence",
    "EvidenceUnavailable",
    "PageResult",
    "EscalationAccounting",
    "BucketReport",
    "escalation_accounting",
    "bucket_reports",
    "run_totals",
    "evidence_instruction",
    "visible_text",
    "check_css_consistency",
    "measure_divergence",
    "measure_diff_magnitude",
    "load_evidence",
    "build_candidate",
    "publish_page",
    "settled_pages",
    "record_outcome",
    "outcome_for_publish_status",
]

# --- the five outcomes (spec 03 §4's enum) -----------------------------------------------------
PUBLISHED = "published"
FLAGGED_SKIPPED = "flagged_skipped"
CSS_MISMATCH = "css_mismatch"
JUDGE_FAILED = "judge_failed"
ERROR = "error"
OUTCOMES = (PUBLISHED, FLAGGED_SKIPPED, CSS_MISMATCH, JUDGE_FAILED, ERROR)

#: How much of the evidence page's element profile a target page must share before pdpd will treat
#: the evidence as describing it. **A policy line, not a measurement** — the similarity itself is
#: measured per page and reported with the flag, so a merchant reads the number pdpd got and the
#: line it was compared against, never a bare verdict.
MIN_STRUCTURE_SIMILARITY = 0.35

#: The band a target's visible-text length may sit in relative to the evidence page's, as a
#: multiple. Outside it the two pages are not the same kind of page — a 40-word stub is not the
#: 900-word page the human approved a treatment for. Policy, like the line above.
LENGTH_RATIO_BAND = (0.2, 5.0)

_BODY_FIELD = "description"


@dataclass(frozen=True)
class CssConsistency:
    """Whether this page renders through the template the evidence was verified through.

    ``checkable`` is the honesty flag: with no stylesheet loaded for the store, or no template
    recorded for the evidence page, pdpd has not measured what it would need to answer — and an
    unanswerable check is reported as unmeasurable, never as a pass and never as a mismatch.
    """

    checkable: bool
    consistent: bool
    loaded_template: str | None
    page_template: str | None
    message: str


@dataclass(frozen=True)
class Divergence:
    """How far this page's live body sits from the evidence page's — measured, then judged.

    ``structure_similarity`` is the weighted Jaccard overlap of the two bodies' element profiles;
    ``length_ratio`` the ratio of their visible-text lengths. Both are counted from the two
    documents. ``divergent`` applies :data:`MIN_STRUCTURE_SIMILARITY` /
    :data:`LENGTH_RATIO_BAND` to them.
    """

    divergent: bool
    structure_similarity: float
    length_ratio: float
    message: str


@dataclass(frozen=True)
class Evidence:
    """The approved exemplar as the fan-out uses it: the page, its before, and its after.

    ``before_body`` is what the evidence page said *before* the human's edit and ``after_body``
    what it says now — together they are the transformation that was approved, and the only
    instruction bulk has. ``template_ref`` is the template it renders through: the "loaded
    template" every CSS-consistency check is against.
    """

    pdp_id: uuid.UUID
    version_id: uuid.UUID
    template_ref: str | None
    before_body: str
    after_body: str


@dataclass(frozen=True)
class PageResult:
    """What happened to one page — the shape a ``bulk_page_outcome`` row is written from."""

    pdp_id: uuid.UUID
    outcome: str
    detail: str
    version_id: uuid.UUID | None = None
    judge_tier: int | None = None
    #: How far the publish moved this page's prose (:func:`measure_diff_magnitude`). ``None``
    #: where nothing was published and there is therefore nothing to compare.
    diff_magnitude: float | None = None
    #: The confidence-sample stratum that took this page, or ``None``. Set **inside** the page's
    #: publish transaction, because it is the same decision as "do not bill this page".
    sample_stratum: str | None = None

    @property
    def sampled(self) -> bool:
        return self.sample_stratum is not None

    #: The measured checks, kept for the report and for tests to assert against.
    css: CssConsistency | None = None
    divergence: Divergence | None = None

    @property
    def published(self) -> bool:
        return self.outcome == PUBLISHED


# --- measured checks (pure) --------------------------------------------------------------------
def visible_text(html: str) -> str:
    """The page body's visible prose, whitespace-normalized — markup stripped, nothing invented."""
    from bs4 import BeautifulSoup

    return " ".join(BeautifulSoup(html or "", "html.parser").get_text(" ").split())


def _element_profile(html: str) -> Counter:
    """The multiset of element tags in a body — its structural shape, counted."""
    from bs4 import BeautifulSoup

    return Counter(tag.name for tag in BeautifulSoup(html or "", "html.parser").find_all(True))


def _weighted_jaccard(left: Counter, right: Counter) -> float:
    """Overlap of two counted profiles: Σ min / Σ max. 1.0 identical, 0.0 disjoint."""
    keys = set(left) | set(right)
    if not keys:
        return 1.0
    intersection = sum(min(left[k], right[k]) for k in keys)
    union = sum(max(left[k], right[k]) for k in keys)
    return intersection / union if union else 1.0


def measure_diff_magnitude(before: str, after: str) -> float:
    """How far a publish moved the page's prose: ``0.0`` identical … ``1.0`` nothing in common.

    The *"largest diffs"* stratum of the confidence sample (spec 01 §12.8) needs a number, and
    this is it — ``1 - SequenceMatcher.ratio()`` over the two bodies' **visible text**, so the
    measure tracks what a merchant would read as changed rather than markup churn they would
    never see. Recorded per page on ``bulk_page_outcome.diff_magnitude`` at publish time, because
    it is measured against the body that was live *then*; recomputing it later would compare
    against a page that has since moved.
    """
    from difflib import SequenceMatcher

    left, right = visible_text(before), visible_text(after)
    if not left and not right:
        return 0.0
    return 1.0 - SequenceMatcher(None, left, right).ratio()


def check_css_consistency(
    *,
    has_stylesheet: bool,
    loaded_template: str | None,
    page_template: str | None,
) -> CssConsistency:
    """Compare the template a page renders through against the evidence page's (spec 01 §12.6).

    pdpd holds **one** stylesheet bundle per store; what varies page to page is the *template* it
    is applied through (``pdp.template_ref`` at ingest, the platform's template signal live). So
    the consistency question a bulk run can actually answer is: does this page render through the
    same template as the page whose rendering a human looked at and approved? A different template
    is a different rendering, and the evidence does not cover it — hence bucketed, not forced.

    Both sides arrive **normalized** (:func:`pdpd.catalog.scan.normalize_template_signal`), so a
    platform reporting no template variant is the single label ``"default"`` on both sides rather
    than a null that would compare unequal to itself and manufacture a mismatch.

    Two unmeasurable cases are reported as such: a store with no stylesheet at all (nothing was
    ever loaded to be consistent with) and an evidence page with no recorded template (there is no
    left-hand side). Both return ``checkable=False``, and the caller records an ``error`` with the
    reason rather than a mismatch pdpd did not measure.
    """
    if not has_stylesheet:
        return CssConsistency(
            checkable=False,
            consistent=False,
            loaded_template=loaded_template,
            page_template=page_template,
            message=(
                "pdpd has no stylesheet loaded for this store, so it could not check whether this "
                "page renders the way the evidence page does. Read the theme CSS (or upload it) "
                "and run this page again."
            ),
        )
    if loaded_template is None:
        return CssConsistency(
            checkable=False,
            consistent=False,
            loaded_template=None,
            page_template=page_template,
            message=(
                "pdpd has no template recorded for the evidence page, so there is nothing to "
                "check this page's rendering against. Re-ingest the catalog and run this page "
                "again."
            ),
        )
    if page_template == loaded_template:
        return CssConsistency(
            checkable=True,
            consistent=True,
            loaded_template=loaded_template,
            page_template=page_template,
            message=f"renders through {loaded_template!r}, the evidence page's template",
        )
    return CssConsistency(
        checkable=True,
        consistent=False,
        loaded_template=loaded_template,
        page_template=page_template,
        message=(
            f"this page renders through template {page_template!r}, not the evidence page's "
            f"{loaded_template!r} — the page you approved says nothing about how this one renders, "
            "so pdpd bucketed it instead of publishing to it."
        ),
    )


def measure_divergence(evidence_body: str, page_body: str) -> Divergence:
    """Measure how far a target page sits from the evidence page, then apply the flag line.

    Two measurements, both counted off the two documents: the weighted overlap of their element
    profiles (is this the same *shape* of page?) and the ratio of their visible-text lengths (is it
    the same *size* of page?). Either one outside its line makes the page "wildly different" — the
    condition pdpd is ruled to refuse and escalate on rather than treat.

    The returned message states the numbers pdpd measured **and** the line it compared them
    against, because a merchant deciding whether pdpd was right needs both.
    """
    evidence_len = len(visible_text(evidence_body))
    page_len = len(visible_text(page_body))
    if evidence_len == 0:
        ratio = 1.0 if page_len == 0 else float("inf")
    else:
        ratio = page_len / evidence_len
    similarity = _weighted_jaccard(_element_profile(evidence_body), _element_profile(page_body))

    low, high = LENGTH_RATIO_BAND
    structure_off = similarity < MIN_STRUCTURE_SIMILARITY
    length_off = ratio < low or ratio > high
    if not (structure_off or length_off):
        return Divergence(
            divergent=False,
            structure_similarity=similarity,
            length_ratio=ratio,
            message=(
                f"{similarity:.2f} element-profile overlap with the evidence page and "
                f"{ratio:.2f}× its visible length"
            ),
        )
    reasons = []
    if structure_off:
        reasons.append(
            f"it shares {similarity:.2f} of its element profile with the evidence page "
            f"(pdpd flags below {MIN_STRUCTURE_SIMILARITY:.2f})"
        )
    if length_off:
        reasons.append(
            f"its visible text is {ratio:.2f}× the evidence page's "
            f"(pdpd flags outside {low:g}×–{high:g}×)"
        )
    return Divergence(
        divergent=True,
        structure_similarity=similarity,
        length_ratio=ratio,
        message=(
            "pdpd flagged this page instead of touching it: "
            + " and ".join(reasons)
            + ". It is in the review bucket for you to look at."
        ),
    )


# --- the evidence, and the candidate it implies ------------------------------------------------
def _predecessor_of(db: DbSession, version: PdpVersion) -> PdpVersion | None:
    """The version that was live on the page immediately before ``version`` — its "before"."""
    return db.scalar(
        select(PdpVersion)
        .where(
            PdpVersion.pdp_id == version.pdp_id,
            PdpVersion.kind != "draft",
            PdpVersion.id != version.id,
            PdpVersion.live_from <= version.live_from,
        )
        .order_by(PdpVersion.live_from.desc(), PdpVersion.created_at.desc())
        .limit(1)
    )


class EvidenceUnavailable(RuntimeError):
    """The run's exemplar cannot be read, so there is no transformation to apply."""


def load_evidence(db: DbSession, *, run: BulkRun, blobs: BlobStore) -> Evidence:
    """Read the run's approved exemplar: its page, its template, and its before → after.

    Raises :class:`EvidenceUnavailable` rather than inventing an instruction when the run has no
    exemplar version — a fan-out with nothing to apply must stop, not improvise.
    """
    if run.exemplar_version_id is None:
        raise EvidenceUnavailable("this run has no exemplar version to take its instruction from")
    version = db.get(PdpVersion, run.exemplar_version_id)
    if version is None or version.store_id != run.store_id:
        raise EvidenceUnavailable("this run's exemplar version is not in this store")
    after = str(version_queries.rehydrate_fields(version, blobs).get(_BODY_FIELD, "") or "")
    predecessor = _predecessor_of(db, version)
    before = (
        str(version_queries.rehydrate_fields(predecessor, blobs).get(_BODY_FIELD, "") or "")
        if predecessor is not None
        else ""
    )
    pdp = db.get(Pdp, version.pdp_id)
    return Evidence(
        pdp_id=version.pdp_id,
        version_id=version.id,
        template_ref=pdp.template_ref if pdp is not None else None,
        before_body=before,
        after_body=after,
    )


def evidence_instruction(evidence: Evidence) -> str:
    """The turn prompt a bulk run runs on every page: *do to this page what was done to that one*.

    The exemplar is the run's only statement of intent — the merchant edited one page, published
    it, and verified it by hand, and the ruling is that agents take that approved page as the
    source of truth (summary 01 §7). So the instruction is assembled from the evidence page's own
    before and after rather than from a sentence pdpd made up about them: pdpd never characterizes
    the change ("shortened", "made friendlier"), it shows both bodies and asks for the same
    treatment. A page with no recorded "before" contributes only its after — the target shape —
    and the prompt says so instead of implying a change pdpd cannot see.
    """
    lines = [
        "Apply to this page the same treatment that was applied to the approved example page "
        "below. Keep this page's own facts, product details and structure; change only what the "
        "example shows was changed.",
    ]
    if evidence.before_body.strip():
        lines.append(f"\nEXAMPLE PAGE — BEFORE:\n{evidence.before_body}")
        lines.append(
            f"\nEXAMPLE PAGE — AFTER (approved and published live):\n{evidence.after_body}"
        )
    else:
        lines.append(
            "\npdpd has no earlier version of the example page, so it can only show you the "
            "approved result, not the change that produced it."
        )
        lines.append(f"\nEXAMPLE PAGE — APPROVED AND PUBLISHED LIVE:\n{evidence.after_body}")
    return "\n".join(lines)


def _defined_classes(db: DbSession, *, store_id: uuid.UUID, blobs: BlobStore) -> set[str]:
    """The store's loaded stylesheet's class names — the bound generated markup may use.

    Empty when the store has no stylesheet; the caller has already refused the page by then (the
    CSS-consistency check is unmeasurable without one), so this never quietly widens the bound.
    """
    template = db.scalar(
        select(CssTemplate)
        .where(CssTemplate.store_id == store_id)
        .order_by(CssTemplate.fetched_at.desc())
        .limit(1)
    )
    if template is None:
        return set()
    return extract_defined_classes(blobs.get(template.content_hash).decode("utf-8"))


def build_candidate(
    db: DbSession,
    *,
    run: BulkRun,
    evidence: Evidence,
    live_body: str,
    gateway: ModelGateway,
    blobs: BlobStore,
    user_id: uuid.UUID,
):
    """Produce this page's candidate body by running **the editor's turn** over its live body.

    Bulk deliberately owns no generation path of its own: the same fence-and-mask, the same
    verified re-injection, and the same class-emission bound that protect a hand edit protect a
    page nobody is watching. A failed turn is a :class:`~pdpd.ai.editing.TurnResult` with its
    reason — the caller records ``error`` and the page is untouched, exactly as a failed turn
    leaves the WIP unchanged in the editor (spec 01 §4 failure mode).
    """
    assembled = assemble_session_prompt(
        db,
        store_id=run.store_id,
        user_id=user_id,
        turn_prompt=evidence_instruction(evidence),
    )
    return run_turn(
        body=live_body,
        assembled=assembled,
        gateway=gateway,
        defined_classes=_defined_classes(db, store_id=run.store_id, blobs=blobs),
    )


# --- the per-page record -----------------------------------------------------------------------
def settled_pages(db: DbSession, *, bulk_run_id: uuid.UUID) -> dict[uuid.UUID, str]:
    """Every page this run has already recorded an outcome for → its outcome.

    **The thing a resumed run reads before it touches anything.** Cheap (one indexed read per
    claim, not per page) and authoritative: the unique ``(bulk_run_id, pdp_id)`` means a page in
    here cannot be given a second outcome even if this map were somehow stale.
    """
    rows = db.execute(
        select(BulkPageOutcome.pdp_id, BulkPageOutcome.outcome).where(
            BulkPageOutcome.bulk_run_id == bulk_run_id
        )
    ).all()
    return {row[0]: row[1] for row in rows}


def record_outcome(
    db: DbSession,
    *,
    run: BulkRun,
    bucket: BulkBucket | None,
    result: PageResult,
) -> BulkPageOutcome:
    """Write the page's outcome row and advance its bucket's counters. Does not commit.

    Not committing is the point: the caller commits this **together with** whatever the page
    produced (a version, its judge report, its meter event), so the anchor and the work it anchors
    are one durable fact. A crash between them is impossible rather than unlikely.
    """
    row = BulkPageOutcome(
        bulk_run_id=run.id,
        bucket_id=bucket.id if bucket is not None else None,
        pdp_id=result.pdp_id,
        outcome=result.outcome,
        version_id=result.version_id,
        judge_tier=result.judge_tier,
        diff_magnitude=result.diff_magnitude,
        sampled=result.sampled,
        sample_stratum=result.sample_stratum,
        detail=result.detail,
    )
    db.add(row)
    if bucket is not None:
        if result.outcome == PUBLISHED:
            bucket.published_count = (bucket.published_count or 0) + 1
        elif result.outcome == ERROR:
            bucket.failed_count = (bucket.failed_count or 0) + 1
        else:
            bucket.skipped_count = (bucket.skipped_count or 0) + 1
    db.flush()
    return row


#: Publish-pipeline status → bulk outcome. The pipeline's seven statuses are richer than the
#: schema's five, and the mapping is a judgment about **who has to act**: a page pdpd refused to
#: touch and wants a human on goes to the review bucket; a page pdpd tried and could not finish is
#: an error the run reports. The precise pipeline status always survives in ``detail``, so nothing
#: is lost by the fold.
_PUBLISH_STATUS_OUTCOME = {
    publish_service.PUBLISHED: PUBLISHED,
    publish_service.JUDGE_BLOCKED: JUDGE_FAILED,
    publish_service.YOUR_PAGE_CHANGED: FLAGGED_SKIPPED,
    publish_service.REFUSED_BUILDER: FLAGGED_SKIPPED,
    publish_service.REFUSED_HEADLESS: FLAGGED_SKIPPED,
    publish_service.AUTO_REVERTED: ERROR,
    publish_service.PUSH_FAILED: ERROR,
}


def outcome_for_publish_status(status: str) -> str:
    """The bulk outcome a publish status folds to — unknown statuses are errors, never publishes."""
    return _PUBLISH_STATUS_OUTCOME.get(status, ERROR)


# --- one page, end to end ----------------------------------------------------------------------
def publish_page(
    db: DbSession,
    *,
    run: BulkRun,
    pdp: Pdp,
    evidence: Evidence,
    adapter: PlatformAdapter,
    blobs: BlobStore,
    gateway: ModelGateway,
    user_id: uuid.UUID,
    has_stylesheet: bool,
    bucket_id: uuid.UUID | None = None,
    sampler: sample_service.RunSampler | None = None,
    revenue: dict[uuid.UUID, float] | None = None,
) -> PageResult:
    """Run the whole per-page pipeline for one page and return what happened.

    Does not write the outcome row and does not commit — :func:`record_outcome` and the worker's
    single per-page transaction own that, so the anchor commits with the work.

    Raises nothing it can help: a :class:`~pdpd.adapters.errors.RateBudgetExceeded` propagates
    (the run must *slow*, and that is the worker's decision, not this page's), and every other
    adapter or publish failure becomes an ``error`` result the run reports and steps past.
    """
    from pdpd.adapters.errors import AdapterError, RateBudgetExceeded

    # 0. The evidence page is not work. The human already took this page through the editor,
    #    published it live and verified it by hand — that *is* the evidence — so applying the
    #    treatment again would apply it twice (the approved copy, edited a second time), and the
    #    committed version would supersede the exemplar the rest of the run is authorised by,
    #    leaving the run unable to continue without a re-verification it should never have needed.
    #    So it is recorded as what it is: published, as this run's approved version, by the person
    #    who approved it. No second write, and no credit event: the meter's unit is one PDP
    #    *published by a bulk run*, and this run published nothing here. The hand publish that put
    #    the copy there wrote no ledger row of its own either — hand publishing is paid for by the
    #    subscription (asserted in ``test_m4_versions.py``) — so this page carries no credit event
    #    at all, which is why the reconciliation identity counts it as its own term
    #    (``published = billed + sampled + evidence``) instead of expecting a debit behind it.
    if pdp.id == evidence.pdp_id:
        return PageResult(
            pdp_id=pdp.id,
            outcome=PUBLISHED,
            detail=(
                "this is the page you published and verified by hand — it already carries the "
                "approved copy, so the run left it exactly as it is"
            ),
            version_id=evidence.version_id,
        )

    # 1. Pre-flight read — the live page, now. This is the read the *bucketing* decisions are made
    #    against; the publish pipeline takes its own pre-read as the source-of-truth snapshot at
    #    write time, which is a different moment and a different purpose.
    try:
        product = adapter.read_product(pdp.platform_product_id)
    except RateBudgetExceeded:
        raise
    except (AdapterError, KeyError) as exc:
        return PageResult(
            pdp_id=pdp.id,
            outcome=ERROR,
            detail=f"pre-flight read failed: {type(exc).__name__}: {exc}",
        )

    live_body = product.description_html or ""

    # 2. CSS consistency — bucketed, never forced.
    css = check_css_consistency(
        has_stylesheet=has_stylesheet,
        loaded_template=evidence.template_ref,
        # Normalized the same way ingest stamped ``pdp.template_ref``, so "the platform reports no
        # template variant" is one label on both sides rather than a null that compares unequal to
        # itself.
        page_template=normalize_template_signal(product.template_signal),
    )
    if not css.checkable:
        return PageResult(pdp_id=pdp.id, outcome=ERROR, detail=css.message, css=css)
    if not css.consistent:
        return PageResult(pdp_id=pdp.id, outcome=CSS_MISMATCH, detail=css.message, css=css)

    # 3. Divergence — flag and skip into the review bucket.
    divergence = measure_divergence(evidence.before_body or evidence.after_body, live_body)
    if divergence.divergent:
        return PageResult(
            pdp_id=pdp.id,
            outcome=FLAGGED_SKIPPED,
            detail=divergence.message,
            css=css,
            divergence=divergence,
        )

    # 4. The candidate — the editor's own turn pipeline.
    turn = build_candidate(
        db,
        run=run,
        evidence=evidence,
        live_body=live_body,
        gateway=gateway,
        blobs=blobs,
        user_id=user_id,
    )
    if not turn.applied or not turn.new_body:
        return PageResult(
            pdp_id=pdp.id,
            outcome=ERROR,
            detail=f"the rewrite did not apply ({turn.status}): {turn.reason}",
            css=css,
            divergence=divergence,
        )

    # 5–7. Judge → field-scoped push → read-back → version commit + meter, one transaction shape.
    #
    # The confidence sample is decided **here**, inside that transaction, by the closure below:
    # the judge's verdict is in hand, so a page can be offered to the strata that need it
    # (near-miss) and to the ones measured earlier (diff, bucket, template, revenue) at the one
    # moment when saying "this page is a sample page" also means "do not write its debit". A
    # sampled page therefore has **zero** credit events — not a debit and a refund (spec 01
    # §12.7).
    diff_magnitude = measure_diff_magnitude(live_body, turn.new_body)
    decision: dict[str, str | None] = {"stratum": None}

    def _meter_decision(verdict) -> bool:
        if sampler is None:
            return True
        decision["stratum"] = sampler.offer(
            sample_service.PageSignals(
                pdp_id=pdp.id,
                bucket_id=bucket_id,
                template_ref=pdp.template_ref,
                diff_magnitude=diff_magnitude,
                judge_tier=verdict.tier_reached,
                judge_outcome=verdict.outcome,
                revenue=(revenue or {}).get(pdp.id),
            )
        )
        return decision["stratum"] is None

    try:
        outcome = publish_service.publish_pdp(
            db,
            store_id=run.store_id,
            pdp_id=pdp.id,
            user_id=user_id,
            adapter=adapter,
            blobs=blobs,
            gateway=gateway,
            candidate_fields={_BODY_FIELD: turn.new_body},
            intent=publish_service.PublishIntent(
                bulk_run_id=run.id, meter_decision=_meter_decision
            ),
        )
    except RateBudgetExceeded:
        raise
    except (AdapterError, publish_service.PublishError) as exc:
        return PageResult(
            pdp_id=pdp.id,
            outcome=ERROR,
            detail=f"publish failed: {type(exc).__name__}: {exc}",
            css=css,
            divergence=divergence,
        )

    tier = outcome.verdict.tier_reached if outcome.verdict is not None else None
    status = outcome_for_publish_status(outcome.status)
    return PageResult(
        pdp_id=pdp.id,
        outcome=status,
        detail=f"{outcome.status}: {outcome.message}",
        version_id=outcome.version.id if outcome.version is not None else None,
        judge_tier=tier,
        # Measured against the body that was live at the pre-flight read — the change the merchant
        # would see. Only for a page that actually published: on any other outcome there is no
        # new body, and an unmeasured diff is absent rather than zero.
        diff_magnitude=(diff_magnitude if status == PUBLISHED else None),
        # The sampler only ever runs at the commit, so a page that did not publish cannot be in
        # the sample — which is right: a confidence sample of pages pdpd refused to touch would
        # be the review bucket wearing another name.
        sample_stratum=(decision["stratum"] if status == PUBLISHED else None),
        css=css,
        divergence=divergence,
    )


# --- reporting helpers -------------------------------------------------------------------------
@dataclass(frozen=True)
class EscalationAccounting:
    """The run's tier-1 / tier-2 split, counted off ``bulk_page_outcome.judge_tier``.

    ``judged`` is the denominator and it is **pages the judge actually ran on** — a page bucketed
    before the judge never reached it and is not evidence either way. ``tier1_only_rate`` is
    ``None`` when nothing has been judged yet: a rate over zero pages is not 100%, it is not
    measured, and the D2 ceiling (≥95% tier-1-only) is not a claim pdpd may make from no data.
    """

    judged: int
    tier1: int
    tier2: int
    unjudged: int

    @property
    def tier1_only_rate(self) -> float | None:
        return (self.tier1 / self.judged) if self.judged else None


def escalation_accounting(db: DbSession, *, bulk_run_id: uuid.UUID) -> EscalationAccounting:
    """Count this run's per-page judge tiers — the D2 economic claim, from real run data."""
    rows = (
        db.execute(
            select(BulkPageOutcome.judge_tier).where(BulkPageOutcome.bulk_run_id == bulk_run_id)
        )
        .scalars()
        .all()
    )
    tier1 = sum(1 for t in rows if t == 1)
    tier2 = sum(1 for t in rows if t is not None and t >= 2)
    return EscalationAccounting(
        judged=tier1 + tier2,
        tier1=tier1,
        tier2=tier2,
        unjudged=sum(1 for t in rows if t is None),
    )


@dataclass(frozen=True)
class BucketReport:
    """One bucket's outcome counts — counted from ``bulk_page_outcome``, never from a tally."""

    bucket_id: uuid.UUID
    derivation: str
    value: str
    user_order: int
    state: str
    size: int
    counts: dict = field(default_factory=dict)

    @property
    def published(self) -> int:
        return self.counts.get(PUBLISHED, 0)

    @property
    def skipped(self) -> int:
        return sum(self.counts.get(k, 0) for k in (FLAGGED_SKIPPED, CSS_MISMATCH, JUDGE_FAILED))

    @property
    def failed(self) -> int:
        return self.counts.get(ERROR, 0)

    @property
    def settled(self) -> int:
        return sum(self.counts.values())

    @property
    def remaining(self) -> int:
        return self.size - self.settled


def bucket_reports(db: DbSession, *, bulk_run_id: uuid.UUID) -> list[BucketReport]:
    """Per-bucket published / skipped / failed for a run, in the user's own bucket order."""
    counted = db.execute(
        select(BulkPageOutcome.bucket_id, BulkPageOutcome.outcome).where(
            BulkPageOutcome.bulk_run_id == bulk_run_id
        )
    ).all()
    by_bucket: dict[uuid.UUID | None, Counter] = {}
    for bucket_id, outcome in counted:
        by_bucket.setdefault(bucket_id, Counter())[outcome] += 1

    buckets = (
        db.execute(
            select(BulkBucket)
            .where(BulkBucket.bulk_run_id == bulk_run_id)
            .order_by(BulkBucket.user_order)
        )
        .scalars()
        .all()
    )
    return [
        BucketReport(
            bucket_id=b.id,
            derivation=b.derivation,
            value=b.derivation_value,
            user_order=b.user_order,
            state=b.state,
            size=b.size,
            counts=dict(by_bucket.get(b.id, Counter())),
        )
        for b in buckets
    ]


def run_totals(reports: Sequence[BucketReport]) -> dict:
    """Fold the per-bucket counts into the run's totals — a sum of counted rows, nothing else."""
    totals: Counter = Counter()
    for report in reports:
        totals.update(report.counts)
    return {
        "pages": sum(totals.values()),
        "published": totals.get(PUBLISHED, 0),
        "flagged_skipped": totals.get(FLAGGED_SKIPPED, 0),
        "css_mismatch": totals.get(CSS_MISMATCH, 0),
        "judge_failed": totals.get(JUDGE_FAILED, 0),
        "error": totals.get(ERROR, 0),
    }
