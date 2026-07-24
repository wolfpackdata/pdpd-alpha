"""Bulk setup, evidence, and bucket endpoints (spec 06 §1 *bulk*; spec 01 §12.1–12.3, §12.5).

The surface for building a bulk action, getting past the evidence gate, and looking at the buckets
pdpd derived. Everything that could move a run toward pages goes through
:func:`pdpd.stores.bulk_evidence.assert_fan_out_allowed` — the gate is a chokepoint, not a habit,
and the database's ``ck_bulk_run_evidence_gate`` backs it up if a future route forgets.

* ``GET/PUT  /stores/{id}/bulk/autosave`` — the always-present last setup (spec 01 §12.2).
* ``POST     /stores/{id}/bulk/saved-actions`` — promote the autosave to a named saved action.
* ``GET      /stores/{id}/bulk/saved-actions`` · ``DELETE …/{action_id}``.
* ``POST     /stores/{id}/bulk-runs`` — open a run; it starts in ``pending_evidence``, always.
* ``GET      /stores/{id}/bulk-runs/{run_id}`` — state, evidence status, and the **re-resolved**
  target set beside **the scope the run was approved over** (the rule re-resolves at run time; the
  run's copy of what was approved is what the diff is measured against).
* ``POST     /stores/{id}/bulk-runs/{run_id}/scope`` — re-confirm a scope that has since grown, the
  satisfiable half of ``start``'s refusal.
* ``GET      /stores/{id}/bulk-runs/{run_id}/evidence-candidates`` — the pages the gate would
  accept, so the *"which page did you check?"* question has answers to offer.
* ``POST     /stores/{id}/bulk-runs/{run_id}/evidence`` — the exemplar + approval + verified-at, and
  the **re-verification** path for a run whose evidence has since gone stale.
* ``POST/GET /stores/{id}/bulk-runs/{run_id}/buckets`` — derive / read the buckets.
* ``GET      /stores/{id}/bulk-runs/{run_id}/review`` — the review bucket, listed with reasons.
* ``POST     /stores/{id}/bulk-runs/{run_id}/buckets/order`` — the user's reorder, before the run
  starts; once it is in flight the order is the work queue and the route refuses with 409.
* ``POST     /stores/{id}/bulk-runs/{run_id}/start`` — the gate chokepoint into ``running``, and
  the queued first bucket. A run with **no** bucket plan is refused here with the reason and the
  door (issue #81): a run that started without one could never be planned again.
* ``POST     /stores/{id}/bulk-runs/{run_id}/continue`` · ``…/stop`` — the two things a human does
  at the between-buckets pause. Both are state transitions over a plan and a per-page ledger that
  never move.
* ``GET      /stores/{id}/bulk-runs/{run_id}/report`` — published / skipped / failed **by bucket**,
  the route to the review bucket, and the per-page judge-tier split (spec 01 §12.9).
* ``GET      /stores/{id}/bulk-runs/{run_id}/forecast`` — the pre-run cost forecast against the
  store's caps and, when a breach is predicted, the three doors (spec 01 §12.4).
* ``GET      /stores/{id}/bulk-runs/{run_id}/reconciliation`` — forecast vs. what the **credit
  ledger** actually holds, compared against the run's own per-page record.
* ``GET      /stores/{id}/bulk-runs/{run_id}/sample`` — the confidence sample and why each page is
  in it (spec 01 §12.8).

Publishing at catalog scale is a desktop action, so the mutating routes are ``desktop_only`` in the
same spirit as publish (spec 01 §18) — reads are not, so the mobile activity view can watch a run.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.budgets import interactive_budget
from pdpd.adapters.errors import AdapterError, RateBudgetExceeded
from pdpd.adapters.registry import UnsupportedPlatformError, build_adapter
from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    desktop_only,
    get_db,
    require_capability,
    require_csrf,
    require_fair_use,
    require_membership,
)
from pdpd.billing.money import format_usd
from pdpd.db.models.bulk import BulkRun, SavedBulkAction
from pdpd.db.models.identity import Store, StoreUser
from pdpd.entitlements import catalog as entitlements
from pdpd.guardrails.config import BULK_RUN_OPEN
from pdpd.stores import bulk_buckets as buckets_service
from pdpd.stores import bulk_evidence as evidence_service
from pdpd.stores import bulk_forecast as forecast_service
from pdpd.stores import bulk_progress as progress_service
from pdpd.stores import bulk_sample as sample_service
from pdpd.stores import bulk_setup as setup_service

router = APIRouter(prefix="/stores", tags=["bulk"])


# --- schemas -----------------------------------------------------------------------------------
class SelectionRuleIn(BaseModel):
    kind: str = Field(description="catalog | collection | url_pattern | title_pattern")
    value: str | None = None


class AutosaveIn(BaseModel):
    rule: SelectionRuleIn
    exemplar_version_id: uuid.UUID | None = None


class SavedActionOut(BaseModel):
    id: str
    status: str
    label: str | None
    #: The exemplar as a **reference** — the version id, never its content.
    exemplar_version_id: str | None
    rule: SelectionRuleIn
    snapshot_size: int
    #: When ``snapshot_size`` was counted. It is a measurement, not a live figure — the rule is
    #: re-resolved when the run starts, not on this read — so the surface has to be able to say
    #: *when* pdpd counted rather than implying it counted just now.
    snapshot_resolved_at: str | None
    saved_at: str
    cost_estimate_at_save: dict | None = None


class PromoteIn(BaseModel):
    label: str


class RunCreateIn(BaseModel):
    saved_bulk_action_id: uuid.UUID


class EvidenceIn(BaseModel):
    exemplar_version_id: uuid.UUID
    approved: bool = Field(
        default=False,
        description="Must be true — you are attesting you looked at the live page yourself.",
    )


class EvidenceOut(BaseModel):
    complete: bool
    stale: bool
    exemplar_version_id: str | None
    exemplar_pdp_id: str | None
    verified_at: str | None
    approved_by: str | None
    live_version_id: str | None
    reason: str | None
    #: Which refusal ``reason`` is, as a stable name. ``reason`` is pdpd's own words and is for a
    #: log; this is what a merchant-facing surface writes its own sentence from.
    reason_code: str | None = None


class ExemplarCandidateOut(BaseModel):
    """One page the merchant could offer as the page they checked."""

    version_id: str
    pdp_id: str
    title: str | None
    url: str | None
    published_at: str


class ResolutionOut(BaseModel):
    """The rule re-resolved now, beside **the scope this run was approved over**.

    ``snapshot_size`` is the size of the run's own approved set, not of the saved action's row —
    editing the saved action cannot move it, so ``added``/``removed`` are a truthful statement
    about this run. Counts, never estimates.
    """

    size: int
    snapshot_size: int
    added: int
    removed: int
    changed: bool
    resolved_at: str


class RunOut(BaseModel):
    id: str
    state: str
    saved_bulk_action_id: str
    evidence: EvidenceOut
    resolution: ResolutionOut | None = None
    can_fan_out: bool = False
    #: The **first** refusal, kept as the one-line summary a compact surface shows.
    blocked_reason: str | None = None
    #: **Every** gate currently refusing this run, in the order they are checked (issue #82,
    #: NB-2). The gates are independent — evidence, scope, plan-in-scope, plan-exists,
    #: exemplar-in-scope — so satisfying one need not unblock the run, and a user who is shown
    #: only the first fixes it and immediately hits the next. ``blocked_reason`` is
    #: ``blocked_reasons[0]``; that is a rule this response keeps, not a coincidence.
    blocked_reasons: list[str] = []
    #: The same refusals as :attr:`blocked_reasons`, **position for position**, as stable names.
    #:
    #: The reasons are pdpd's own sentences: they say *exemplar*, *fan out*, *derive its buckets* —
    #: words for a log, and objects a merchant's screen does not have. A surface that renders them
    #: verbatim is writing its copy in pdpd's machinery vocabulary, which is what happened before
    #: this field existed. The codes are the contract; the sentences are not, and a client that
    #: renders anything to a person renders from these.
    blocked_codes: list[str] = []
    #: True when the re-resolved set contains pages this run's approval never covered — fan-out is
    #: refused until the user confirms the new scope.
    scope_confirmation_required: bool = False
    #: True when the run has no bucket plan and therefore cannot start (issue #81). The way out is
    #: ``POST …/buckets`` — the refusal names a door the user can walk through.
    bucket_derivation_required: bool = False
    scope_confirmed_at: str | None = None
    #: **A human pressed Stop on this run.** Read from ``bulk_run.totals["stopped_by_user"]``, which
    #: :func:`pdpd.stores.bulk_progress.stop_run` is the sole author of.
    #:
    #: It is here because a surface that does not have it *infers* it, and the inference is wrong.
    #: The one a client reaches for is "finished, with pages left over" — and a Stop pressed on the
    #: last page of the last bucket settles every bucket, so a run the merchant stopped reports
    #: itself as a clean finish and the sentence they most need ("everything published before you
    #: stopped is live and charged for") never appears. Whether the human stopped this run is the
    #: human's own fact, measured at the transition; a client reads it rather than guessing at it.
    stopped_by_user: bool = False
    #: The queued job driving the fan-out, when one exists. Present from Start; a run paused
    #: between buckets has none until the user continues.
    job_id: str | None = None


class ScopeConfirmIn(BaseModel):
    confirmed: bool = Field(
        default=False,
        description="Must be true — you are approving the selection as it resolves now.",
    )
    expected_size: int | None = Field(
        default=None,
        description="The page count you were shown. Supplied, it is checked before confirming.",
    )


class BucketOut(BaseModel):
    id: str
    derivation: str
    value: str
    user_order: int
    size: int
    uncertainty: float | None
    state: str


class BucketPlanOut(BaseModel):
    derivation: str
    #: True when these are size-based tranches — the UI must say so (spec 01 §12.5).
    size_fallback: bool
    announcement: str
    notes: list[str] = []
    #: The dimensions pdpd had measured values for here — the only ones the announcement may state
    #: a finding about. **Holding data for a dimension is not the same as weighing it**, which is
    #: why the two lists below exist (issue #82, NB-4).
    dimensions_with_data: list[str] = []
    #: The dimensions pdpd holds no data for on these pages — named as unavailable, never as a
    #: break that failed. Collection membership is here only when the platform surfaces none, or
    #: the selection's pages are in no collection (issue #80).
    dimensions_without_data: list[str] = []
    #: The dimensions pdpd actually weighed as a split for this plan.
    dimensions_considered: list[str] = []
    #: Dimensions pdpd holds data for and never weighed — the search stopped first. These are the
    #: ones ``announcement`` means by *"pdpd stopped before …"*, named here so a surface can render
    #: both without appearing to contradict itself.
    dimensions_not_considered: list[str] = []
    #: dimension → how many pages of this selection carried a value for it, over
    #: ``coverage_of`` pages. How strong every statement in ``announcement`` actually is: a
    #: dimension "examined" on one page in ten thousand says so here in numbers.
    coverage: dict[str, int] = {}
    coverage_of: int = 0
    total_pages: int
    buckets: list[BucketOut]


class BucketOrderIn(BaseModel):
    bucket_ids: list[uuid.UUID]


class BucketProgressOut(BaseModel):
    """One bucket's outcome counts — counted from ``bulk_page_outcome``, never tallied."""

    bucket_id: str
    derivation: str
    value: str
    user_order: int
    state: str
    size: int
    published: int
    #: Pages pdpd deliberately did not publish to: flagged as wildly different, CSS-mismatched, or
    #: judge-blocked. These are the review bucket.
    skipped: int
    #: Pages pdpd tried and could not finish. Their live pages are untouched.
    failed: int
    #: Planned pages with no outcome yet — not yet reached, never "assumed fine".
    remaining: int


class JudgeAccountingOut(BaseModel):
    """The run's tier-1/tier-2 split, per page (spec 10, NFR D2).

    ``tier1_only_rate`` is ``null`` until at least one page has been judged: a rate over zero
    pages is not 100%, it is unmeasured, and the D2 ceiling is not a claim to make from no data.
    """

    judged: int
    tier1: int
    tier2: int
    unjudged: int
    tier1_only_rate: float | None


class RunReportOut(BaseModel):
    """The per-bucket run report (spec 01 §12.9) — and the route to the review bucket."""

    run_id: str
    state: str
    planned_pages: int
    review_bucket_pages: int
    totals: dict
    buckets: list[BucketProgressOut]
    judge: JudgeAccountingOut


class ReviewPageOut(BaseModel):
    """One page in the review bucket, with the reason pdpd did not write to it.

    Two fields carry that reason, and only one of them is a contract:

    * :attr:`outcome` is the **machine-readable code** — one of
      :data:`pdpd.stores.bulk_progress.REVIEW_OUTCOMES` (``flagged_skipped``, ``css_mismatch``,
      ``judge_failed``). A merchant-facing surface writes its own sentence from this, exactly as it
      does from ``blocked_codes``.
    * :attr:`detail` is pdpd's own sentence for the decision, written by
      :mod:`pdpd.stores.bulk_pipeline` (and, for a judge-blocked page, by
      :mod:`pdpd.stores.publish`, whose strings this module does not own). It is for logs and for
      API clients that are not a storefront. **It says "pdpd bucketed it", "element profile",
      "judge_blocked"** — words a merchant does not have — and a surface that renders it verbatim
      is writing its copy in pdpd's machinery vocabulary. That is what happened, so the rule is
      the same one the refusals got: the code crosses the wire as the contract, the sentence does
      not.
    """

    pdp_id: str
    bucket_id: str | None
    bucket_value: str | None
    title: str | None
    #: Where the page lives on the merchant's store — the review list is a to-do list, and a page
    #: they cannot go and open is not one they can do anything about.
    url: str | None
    #: The reason, as a stable name. This is what a UI renders from.
    outcome: str
    #: pdpd's own words for the reason. For a log — never rendered to a person (see above).
    detail: str | None


class ReviewBucketOut(BaseModel):
    run_id: str
    size: int
    pages: list[ReviewPageOut]


class DoorOut(BaseModel):
    """One of the three doors out of a predicted cap breach (spec 01 §12.4)."""

    kind: str
    available: bool
    headline: str
    pages_now: int | None
    pages_remaining: int | None
    credit_needed_micros: int | None
    price_micros: int | None


class ForecastOut(BaseModel):
    """The pre-run forecast: what this run costs at most, against the store's caps.

    The page count is broken out (``plan_pages`` minus ``already_settled_pages`` minus the
    evidence page) so a merchant can audit the number rather than take it — pdpd states no number
    it cannot show the arithmetic for.
    """

    run_id: str
    tier: str | None
    billable_pages: int
    plan_pages: int
    already_settled_pages: int
    evidence_page_excluded: bool
    unit_price_micros: int
    unit_price_display: str
    forecast_micros: int
    forecast_display: str
    #: Pages the confidence sample is budgeted to hand over free, and the forecast if it does.
    sample_budget_pages: int
    forecast_after_sample_micros: int
    balance_micros: int
    caps_removed: bool
    daily_cap_micros: int
    daily_spent_micros: int
    monthly_cap_micros: int
    monthly_spent_micros: int
    #: Credit pre-bought inside each window. It raises that window's ceiling by what was bought
    #: (:class:`pdpd.stores.credits.CapStatus`), so a surface that shows a cap and a spend must
    #: show this too — otherwise ``cap − spent`` would not be the headroom the run obeys.
    daily_funded_micros: int
    monthly_funded_micros: int
    breach_predicted: bool
    binding_cap: str | None
    pages_before_cap: int | None
    doors: list[DoorOut]


class ReconciliationOut(BaseModel):
    """Forecast against what the credit ledger actually holds for this run."""

    run_id: str
    state: str
    forecast_micros: int
    forecast_display: str
    forecast_after_sample_micros: int
    billed_pages: int
    billed_micros: int
    billed_display: str
    sampled_pages: int
    #: What the sampled pages would have cost — the free look, stated rather than invisible.
    sampled_value_micros: int
    published_pages: int
    unbilled_published_pages: int
    evidence_page_carried: bool
    agrees: bool
    stored_published: int | None


class SampledPageOut(BaseModel):
    pdp_id: str
    bucket_id: str | None
    version_id: str | None
    #: **Why** this page is in front of you — the stratum that selected it.
    stratum: str
    diff_magnitude: float | None
    judge_tier: int | None


class SampleOut(BaseModel):
    """The confidence sample (spec 01 §12.8) — presented as a sample, never as the safety net."""

    run_id: str
    size: int
    target: int
    cap: int
    plan_pages: int
    published_pages: int
    #: Zero, always — no debit is ever written for a sampled page.
    billed_micros: int
    #: The strata that actually put a page in this sample.
    strata_represented: list[str]
    #: The strata that contributed no page — stated rather than silently empty. **Not** a claim
    #: that pdpd had no data for them: a stratum is absent when nothing qualified, when its quota
    #: was spent, or when the sample's ``target`` filled first, and pdpd does not record which.
    strata_absent: list[str]
    pages: list[SampledPageOut]


# --- helpers -----------------------------------------------------------------------------------
def _forecast_out(f: forecast_service.RunForecast) -> ForecastOut:
    return ForecastOut(
        run_id=str(f.run_id),
        tier=f.tier,
        billable_pages=f.billable_pages,
        plan_pages=f.plan_pages,
        already_settled_pages=f.already_settled_pages,
        evidence_page_excluded=f.evidence_page_excluded,
        unit_price_micros=f.unit_price_micros,
        unit_price_display=format_usd(f.unit_price_micros),
        forecast_micros=f.forecast_micros,
        forecast_display=f.forecast_display,
        sample_budget_pages=f.sample_budget_pages,
        forecast_after_sample_micros=f.forecast_after_sample_micros,
        balance_micros=f.spend.balance_micros,
        caps_removed=f.spend.caps_removed,
        daily_cap_micros=f.spend.daily.cap_micros,
        daily_spent_micros=f.spend.daily.spent_micros,
        monthly_cap_micros=f.spend.monthly.cap_micros,
        monthly_spent_micros=f.spend.monthly.spent_micros,
        daily_funded_micros=f.spend.daily.funded_micros,
        monthly_funded_micros=f.spend.monthly.funded_micros,
        breach_predicted=f.breach_predicted,
        binding_cap=f.binding_cap,
        pages_before_cap=f.pages_before_cap,
        doors=[
            DoorOut(
                kind=d.kind,
                available=d.available,
                headline=d.headline,
                pages_now=d.pages_now,
                pages_remaining=d.pages_remaining,
                credit_needed_micros=d.credit_needed_micros,
                price_micros=d.price_micros,
            )
            for d in f.doors
        ],
    )


def _rule(payload: SelectionRuleIn) -> setup_service.SelectionRule:
    try:
        return setup_service.SelectionRule(kind=payload.kind, value=payload.value)
    except setup_service.SelectionRuleInvalid as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


def _action_out(row: SavedBulkAction) -> SavedActionOut:
    rule = setup_service.SelectionRule.from_row(row)
    return SavedActionOut(
        id=str(row.id),
        status=row.status,
        label=row.label,
        exemplar_version_id=(str(row.exemplar_version_id) if row.exemplar_version_id else None),
        rule=SelectionRuleIn(kind=rule.kind, value=rule.value),
        snapshot_size=int((row.resolved_snapshot or {}).get("size", 0)),
        snapshot_resolved_at=(row.resolved_snapshot or {}).get("resolved_at"),
        saved_at=row.saved_at.isoformat(),
        cost_estimate_at_save=row.cost_estimate_at_save,
    )


def _evidence_out(status_: evidence_service.EvidenceStatus) -> EvidenceOut:
    return EvidenceOut(
        complete=status_.complete,
        stale=status_.stale,
        exemplar_version_id=(
            str(status_.exemplar_version_id) if status_.exemplar_version_id else None
        ),
        exemplar_pdp_id=str(status_.exemplar_pdp_id) if status_.exemplar_pdp_id else None,
        verified_at=status_.verified_at.isoformat() if status_.verified_at else None,
        approved_by=str(status_.approved_by) if status_.approved_by else None,
        live_version_id=str(status_.live_version_id) if status_.live_version_id else None,
        reason=status_.reason,
        reason_code=status_.reason_code,
    )


#: The header every refusal this router raises carries: **which** gate refused, as a stable name.
#: A merchant-facing surface renders its own sentence from it — see the note on
#: :data:`pdpd.stores.bulk_setup.SELECTION_UNRESOLVABLE`. The ``detail`` string stays what it always
#: was, for logs and for API clients that are not a storefront UI.
REFUSAL_CODE_HEADER = "X-PDPD-Refusal"


def _refusal(exc: Exception, *, status_code: int = status.HTTP_409_CONFLICT) -> HTTPException:
    """A refusal with its code in a header, so a UI never has to parse pdpd's own words."""
    code = getattr(exc, "code", None)
    return HTTPException(
        status_code=status_code,
        detail=str(exc),
        headers={REFUSAL_CODE_HEADER: code} if code else None,
    )


def _load_run(db: DbSession, store_id: uuid.UUID, run_id: uuid.UUID) -> BulkRun:
    run = db.get(BulkRun, run_id)
    if run is None or run.store_id != store_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="bulk run not found")
    return run


def _load_action(db: DbSession, store_id: uuid.UUID, action_id: uuid.UUID) -> SavedBulkAction:
    row = db.get(SavedBulkAction, action_id)
    if row is None or row.store_id != store_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="saved bulk action not found"
        )
    return row


def _adapter_for_store(db: DbSession, store_id: uuid.UUID):
    """The store's platform adapter **behind a per-store rate budget**, or ``None`` if unsupported.

    Spec 04 §1 puts every adapter call behind a per-store budget; an adapter built without one is a
    hole in that rule, and bucket derivation is not a small caller — it reads one product per
    distinct product in the selection. So this one is built with
    :func:`pdpd.adapters.budgets.interactive_budget`, and the route above turns an exhausted budget
    into an honest "try again in a moment" (503) rather than an unhandled 500.

    Bucket derivation degrades honestly without an adapter: the index-only facts (URL, template)
    still partition many catalogs, and a dimension pdpd could not measure is simply not usable.
    """
    store = db.get(Store, store_id)
    if store is None:
        return None
    try:
        return build_adapter(store.platform, budget=interactive_budget())
    except UnsupportedPlatformError:
        return None


def _resolution_out(res: setup_service.ResolutionSummary) -> ResolutionOut:
    return ResolutionOut(
        size=res.size,
        snapshot_size=res.snapshot_size,
        added=res.added,
        removed=res.removed,
        changed=res.changed,
        resolved_at=res.resolved_at.isoformat(),
    )


def _run_out(db: DbSession, run: BulkRun) -> RunOut:
    """The run report — resolved against **the run's own** approved scope, never the saved row.

    **Every** gate that is currently refusing is reported, not the first one found (issue #82,
    NB-2). The gates are independent of each other: an evidence page that has gone stale and a
    selection that has grown are two separate things to fix, and a user shown only the first
    satisfies it, presses Start, and is refused again by the second. So the refusals accumulate
    into ``blocked_reasons``, and ``blocked_reason`` is that list's first entry — the compact
    summary, derived from the full account rather than standing in for it.
    """
    try:
        resolution = _resolution_out(setup_service.summarize_run_scope(db, run=run))
    except setup_service.SelectionRuleUnresolvable:
        resolution = None
    reasons: list[str] = []
    # Kept strictly in step with `reasons` — same refusal, same index, one in pdpd's words and one
    # in a name a surface can render its own sentence from.
    codes: list[str] = []

    def refused(exc: Exception) -> None:
        reasons.append(str(exc))
        codes.append(getattr(exc, "code", "blocked"))

    try:
        evidence_service.assert_fan_out_allowed(db, run=run)
    except evidence_service.EvidenceGateError as exc:
        refused(exc)
    # The scope gate is reported whether or not the evidence gate is already refusing.
    scope_required = False
    resolved: setup_service.Resolution | None = None
    try:
        resolved = setup_service.assert_scope_confirmed(db, run=run)
    except setup_service.ScopeChanged as exc:
        scope_required = True
        refused(exc)
    except setup_service.SelectionRuleUnresolvable as exc:
        refused(exc)
    # The plan gate is its own reason: it is satisfied by re-deriving the buckets, not by
    # confirming a scope, so it never sets `scope_confirmation_required`.
    try:
        setup_service.assert_plan_within_scope(db, run=run, resolution=resolved)
    except (setup_service.PlanOutOfScope, setup_service.SelectionRuleUnresolvable) as exc:
        refused(exc)
    # "This run has no buckets yet" is its own reason, and it is the one the user most needs
    # (issue #81): before it existed, the report answered `can_fan_out: true` for a run that would
    # start and then be unable to publish anything. Only asked of a run that has not started —
    # past that the plan is what is being walked, and it is there by construction.
    plan_required = False
    if run.state in setup_service.SCOPE_CONFIRMABLE_STATES:
        try:
            setup_service.assert_plan_exists(db, run=run)
        except setup_service.PlanMissing as exc:
            plan_required = True
            refused(exc)
    try:
        setup_service.assert_exemplar_in_scope(db, run=run)
    except setup_service.ExemplarOutOfScope as exc:
        refused(exc)
    return RunOut(
        id=str(run.id),
        state=run.state,
        saved_bulk_action_id=str(run.saved_bulk_action_id),
        evidence=_evidence_out(evidence_service.evidence_status(db, run=run)),
        resolution=resolution,
        can_fan_out=not reasons,
        blocked_reason=reasons[0] if reasons else None,
        blocked_reasons=reasons,
        blocked_codes=codes,
        scope_confirmation_required=scope_required,
        bucket_derivation_required=plan_required,
        scope_confirmed_at=(
            run.scope_confirmed_at.isoformat() if run.scope_confirmed_at is not None else None
        ),
        # The stored fact, not a reading of the counts. `bool(...)` only because the column is
        # free-form JSON; the value written there is `True` and nothing else writes it.
        stopped_by_user=bool(run.totals.get("stopped_by_user", False)),
    )


# --- the autosave ------------------------------------------------------------------------------
@router.get("/{store_id}/bulk/autosave", response_model=SavedActionOut | None)
def read_autosave(
    store_id: uuid.UUID,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
):
    """The always-present last bulk setup for this user, or ``null`` before one exists."""
    row = setup_service.get_autosave(db, store_id=store_id, user_id=ctx.user.id)
    return _action_out(row) if row is not None else None


@router.put("/{store_id}/bulk/autosave", response_model=SavedActionOut)
def write_autosave(
    store_id: uuid.UUID,
    payload: AutosaveIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """Save the setup as it is being built — upserts *the* one autosave row for this store/user."""
    try:
        row = setup_service.autosave_setup(
            db,
            store_id=store_id,
            user_id=ctx.user.id,
            rule=_rule(payload.rule),
            exemplar_version_id=payload.exemplar_version_id,
        )
    except setup_service.SelectionRuleUnresolvable as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except setup_service.SavedActionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    db.commit()
    return _action_out(row)


# --- named saved actions -----------------------------------------------------------------------
@router.get("/{store_id}/bulk/saved-actions", response_model=list[SavedActionOut])
def list_saved_actions(
    store_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
):
    return [_action_out(r) for r in setup_service.list_saved_actions(db, store_id=store_id)]


@router.post(
    "/{store_id}/bulk/saved-actions",
    response_model=SavedActionOut,
    status_code=status.HTTP_201_CREATED,
)
def promote_autosave(
    store_id: uuid.UUID,
    payload: PromoteIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """Save the current setup under a name. The autosave stays — there is always a last setup."""
    try:
        row = setup_service.promote_to_named(
            db, store_id=store_id, user_id=ctx.user.id, label=payload.label
        )
    except setup_service.SavedActionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    db.commit()
    return _action_out(row)


@router.delete("/{store_id}/bulk/saved-actions/{action_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_saved_action(
    store_id: uuid.UUID,
    action_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    try:
        setup_service.delete_saved_action(db, store_id=store_id, action_id=action_id)
    except setup_service.SavedActionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    db.commit()


# --- runs --------------------------------------------------------------------------------------
@router.post(
    "/{store_id}/bulk-runs",
    response_model=RunOut,
    status_code=status.HTTP_201_CREATED,
    # The parallel-jobs guardrail (spec 06 §5), per store: opening runs at abuse-level volume is
    # paused. It is a backstop, not a budget — the merchant's own brake is the spend cap, and the
    # entitlement gate below is what decides whether this store may run bulk at all.
    dependencies=[Depends(require_fair_use(BULK_RUN_OPEN))],
)
def open_run(
    store_id: uuid.UUID,
    payload: RunCreateIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _entitled: str = Depends(require_capability(entitlements.BULK_RUN)),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """Open a run for a saved action — it starts, and only starts, in ``pending_evidence``.

    The run takes **its own copy** of the selection rule and of the set it resolves to right now.
    Opening a run off the autosave freezes that autosave into its own record first, so the setup
    can keep auto-saving (spec 01 §12.2) without moving the scope of a run already open.
    """
    action = _load_action(db, store_id, payload.saved_bulk_action_id)
    if action.status == setup_service.RUN_SNAPSHOT:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="saved bulk action not found"
        )
    try:
        run = setup_service.create_run(db, store_id=store_id, action=action, user_id=ctx.user.id)
    except setup_service.SelectionRuleUnresolvable as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    db.commit()
    return _run_out(db, run)


@router.post("/{store_id}/bulk-runs/{run_id}/scope", response_model=RunOut)
def confirm_run_scope(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    payload: ScopeConfirmIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """Re-approve this run's target set after the selection has grown — the satisfiable half.

    ``start`` refuses a run whose re-resolved selection contains pages the approval never covered.
    This is how the user takes the fresh look: the set as it resolves **now** becomes the run's
    approved scope, and any bucket plan derived over the old set is discarded so nothing describes
    the run with a page list that no longer applies.
    """
    run = _load_run(db, store_id, run_id)
    if not payload.confirmed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "confirming a changed scope is an approval: say so explicitly, the way you did "
                "when you opened the run"
            ),
        )
    try:
        setup_service.confirm_run_scope(
            db, run=run, user_id=ctx.user.id, expected_size=payload.expected_size
        )
    except setup_service.ScopeChanged as exc:
        db.rollback()
        raise _refusal(exc) from exc
    except setup_service.SavedActionError as exc:
        db.rollback()
        raise _refusal(exc) from exc
    except setup_service.SelectionRuleUnresolvable as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    db.commit()
    return _run_out(db, run)


@router.get("/{store_id}/bulk-runs/{run_id}", response_model=RunOut)
def read_run(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
):
    """The run's state, its evidence status, and the rule **re-resolved now** vs. its snapshot."""
    return _run_out(db, _load_run(db, store_id, run_id))


@router.get(
    "/{store_id}/bulk-runs/{run_id}/evidence-candidates",
    response_model=list[ExemplarCandidateOut],
)
def read_evidence_candidates(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    limit: int = 50,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
):
    """The pages this run's evidence gate would accept — the surface's *pick a page* list.

    Without this the gate is a question with no answers: the screen asks which page the merchant
    checked and has nothing to offer them. The list is the gate's own four conditions read back
    (published, live, this store, inside the run's approved scope), so a page offered here is a
    page ``POST …/evidence`` will take.

    An empty list is a measured state of the store — pdpd has published nothing still live inside
    this selection — and the surface says so rather than showing an empty control.
    """
    run = _load_run(db, store_id, run_id)
    return [
        ExemplarCandidateOut(
            version_id=str(c.version_id),
            pdp_id=str(c.pdp_id),
            title=c.title,
            url=c.url,
            published_at=c.published_at.isoformat(),
        )
        for c in evidence_service.exemplar_candidates(db, run=run, limit=limit)
    ]


@router.post("/{store_id}/bulk-runs/{run_id}/evidence", response_model=RunOut)
def submit_evidence(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    payload: EvidenceIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """Supply the exemplar and approve it — the only way out of ``pending_evidence``.

    The same route is how a run whose evidence has gone **stale** is re-verified: post the version
    that is live on the exemplar page now. The run keeps whatever state it was in and fans out
    again. A run whose evidence is still current has nothing to re-verify and gets a 409.
    """
    run = _load_run(db, store_id, run_id)
    if not payload.approved:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "the evidence gate needs your explicit approval: confirm you looked at the live "
                "page yourself"
            ),
        )
    try:
        evidence_service.approve_evidence(
            db,
            run=run,
            exemplar_version_id=payload.exemplar_version_id,
            approved_by=ctx.user.id,
        )
    except evidence_service.EvidenceGateError as exc:
        db.rollback()
        raise _refusal(exc) from exc
    db.commit()
    return _run_out(db, run)


@router.post("/{store_id}/bulk-runs/{run_id}/start", response_model=RunOut)
def start_run(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _entitled: str = Depends(require_capability(entitlements.BULK_RUN)),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """Move a run into ``running`` and queue its first bucket — through the gates, the only door.

    Four approvals are checked, all 409 when they refuse: the **evidence** (a hand-verified
    exemplar that still describes the live page, and is one of the pages this run covers), the
    **scope** (the selection has not grown past the set this run was approved over —
    ``POST …/scope`` is how that one is satisfied), **that there is a plan at all** (issue #81 —
    ``POST …/buckets`` derives it), and that the **plan** covers only approved pages the rule
    still selects (``POST …/buckets`` re-derives).

    A started run is a **queued job**, not a synchronous publish: the worker takes the first
    bucket, stops at the end of it, and the user continues.
    """
    run = _load_run(db, store_id, run_id)
    try:
        job = progress_service.start_fan_out(db, run=run, user_id=ctx.user.id)
    except (evidence_service.EvidenceGateError, setup_service.ScopeChanged) as exc:
        db.rollback()
        raise _refusal(exc) from exc
    except setup_service.SelectionRuleUnresolvable as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    job_id = str(job.id)
    db.commit()
    out = _run_out(db, run)
    out.job_id = job_id
    return out


@router.post("/{store_id}/bulk-runs/{run_id}/continue", response_model=RunOut)
def continue_run(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _entitled: str = Depends(require_capability(entitlements.BULK_RUN)),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """*"I looked at that bucket; carry on."* — resume a run paused between buckets.

    Re-enters through the same gates as ``start``: the pause is a look, not a standing permission,
    and evidence can go stale while the user is looking. Idempotent — continuing a run that is
    already running returns the job it already has rather than queueing a second.
    """
    run = _load_run(db, store_id, run_id)
    try:
        job = progress_service.continue_run(db, run=run, user_id=ctx.user.id)
    except (
        progress_service.RunControlError,
        evidence_service.EvidenceGateError,
        setup_service.ScopeChanged,
    ) as exc:
        db.rollback()
        raise _refusal(exc) from exc
    job_id = str(job.id)
    db.commit()
    out = _run_out(db, run)
    out.job_id = job_id
    return out


@router.post("/{store_id}/bulk-runs/{run_id}/stop", response_model=RunOut)
def stop_run(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """End a run in flight. It keeps its plan, its bucket order and every outcome it recorded."""
    run = _load_run(db, store_id, run_id)
    try:
        progress_service.stop_run(db, run=run)
    except progress_service.RunControlError as exc:
        db.rollback()
        raise _refusal(exc) from exc
    db.commit()
    return _run_out(db, run)


@router.get("/{store_id}/bulk-runs/{run_id}/report", response_model=RunReportOut)
def read_run_report(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
):
    """Published / skipped / failed **by bucket**, plus where the review bucket is (spec 01 §12.9).

    Every count is read from ``bulk_page_outcome`` — the same rows the fan-out writes as its
    idempotency anchor — so the report cannot drift from what actually happened to the pages. The
    judge block is the tier-1/tier-2 split measured per page; ``tier1_only_rate`` is ``null`` until
    something has been judged, because a rate over no pages is not a rate.
    """
    run = _load_run(db, store_id, run_id)
    progress = progress_service.run_progress(db, run=run)
    return RunReportOut(
        run_id=str(run.id),
        state=run.state,
        planned_pages=progress.planned_pages,
        review_bucket_pages=progress.review_bucket_pages,
        totals=progress.totals,
        buckets=[
            BucketProgressOut(
                bucket_id=str(b.bucket_id),
                derivation=b.derivation,
                value=b.value,
                user_order=b.user_order,
                state=b.state,
                size=b.size,
                published=b.published,
                skipped=b.skipped,
                failed=b.failed,
                remaining=b.remaining,
            )
            for b in progress.buckets
        ],
        judge=JudgeAccountingOut(
            judged=progress.escalation.judged,
            tier1=progress.escalation.tier1,
            tier2=progress.escalation.tier2,
            unjudged=progress.escalation.unjudged,
            tier1_only_rate=progress.escalation.tier1_only_rate,
        ),
    )


@router.get("/{store_id}/bulk-runs/{run_id}/review", response_model=ReviewBucketOut)
def read_review_bucket(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
):
    """The review bucket: the pages pdpd left alone, and **why** it left each one (spec 01 §12.9).

    The same ``bulk_page_outcome`` rows the report counts, listed. A page is here because pdpd
    decided not to write to it — the live page is exactly as the merchant left it — so the list is
    a to-do, not a failure report. Pages pdpd *tried* and could not finish are counted as failures
    on the report and are deliberately not folded in here.
    """
    run = _load_run(db, store_id, run_id)
    pages = progress_service.review_bucket(db, run=run)
    return ReviewBucketOut(
        run_id=str(run.id),
        size=len(pages),
        pages=[
            ReviewPageOut(
                pdp_id=str(p.pdp_id),
                bucket_id=str(p.bucket_id) if p.bucket_id else None,
                bucket_value=p.bucket_value,
                title=p.title,
                url=p.url,
                outcome=p.outcome,
                detail=p.detail,
            )
            for p in pages
        ],
    )


# --- money: the forecast, the reconciliation, the confidence sample ---------------------------
@router.get("/{store_id}/bulk-runs/{run_id}/forecast", response_model=ForecastOut)
def read_run_forecast(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
):
    """The pre-run cost forecast against the store's caps, and the three doors (spec 01 §12.4).

    The number is :func:`pdpd.billing.pricing.charge_micros` over the run's **billable plan** —
    the same function the meter calls once per published page, which is why *"the pre-flight
    estimate and the cap forecast are the same numbers"* (§15) is a property rather than a
    coincidence. The doors appear only when a breach is actually predicted: three choices offered
    against a cap that is not going to break would be an invented problem.
    """
    run = _load_run(db, store_id, run_id)
    forecast = forecast_service.forecast_run(db, run=run)
    out = _forecast_out(forecast)
    db.commit()  # the caps row is created on first read
    return out


@router.get("/{store_id}/bulk-runs/{run_id}/reconciliation", response_model=ReconciliationOut)
def read_run_reconciliation(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
):
    """What was forecast against what the **ledger** actually holds (spec 01 §12.4/§12.9).

    The actual side is summed from ``credit_ledger`` and the page side counted from
    ``bulk_page_outcome`` — two independent records, compared. ``agrees`` is that comparison, and
    it holds for a run a human stopped as well as one that ran to the end.
    """
    run = _load_run(db, store_id, run_id)
    rec = forecast_service.reconcile_run(db, run=run)
    return ReconciliationOut(
        run_id=str(rec.run_id),
        state=rec.run_state,
        forecast_micros=rec.forecast_micros,
        forecast_display=rec.forecast_display,
        forecast_after_sample_micros=rec.forecast_after_sample_micros,
        billed_pages=rec.billed_pages,
        billed_micros=rec.billed_micros,
        billed_display=rec.billed_display,
        sampled_pages=rec.sampled_pages,
        sampled_value_micros=rec.sampled_value_micros,
        published_pages=rec.published_pages,
        unbilled_published_pages=rec.unbilled_published_pages,
        evidence_page_carried=rec.evidence_page_carried,
        agrees=rec.agrees,
        stored_published=rec.stored_published,
    )


@router.get("/{store_id}/bulk-runs/{run_id}/sample", response_model=SampleOut)
def read_run_sample(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
):
    """The run's confidence sample — the pages it published for your look, free (spec 01 §12.8).

    Presented as a confidence sample and labelled as one: every page carries the **stratum that
    selected it**, and ``strata_absent`` names the strata that contributed no page — stated
    plainly, and *only* as absence: pdpd does not record whether a stratum found nothing, spent
    its quota, or was never reached because the sample filled first, so this response does not
    say. Read only — membership was decided page by page as the run published, inside each
    page's own transaction, which is what makes ``billed_micros`` zero rather than refunded.
    """
    run = _load_run(db, store_id, run_id)
    sample = sample_service.read_sample(db, run=run)
    return SampleOut(
        run_id=str(sample.run_id),
        size=sample.size,
        target=sample.target,
        cap=sample.cap,
        plan_pages=sample.plan_pages,
        published_pages=sample.published_pages,
        billed_micros=sample.billed_micros,
        strata_represented=list(sample.strata_represented),
        strata_absent=list(sample.strata_absent),
        pages=[
            SampledPageOut(
                pdp_id=str(p.pdp_id),
                bucket_id=str(p.bucket_id) if p.bucket_id else None,
                version_id=str(p.version_id) if p.version_id else None,
                stratum=p.stratum,
                diff_magnitude=p.diff_magnitude,
                judge_tier=p.judge_tier,
            )
            for p in sample.pages
        ],
    )


# --- buckets -----------------------------------------------------------------------------------
def _plan_out(plan: buckets_service.BucketPlan, rows) -> BucketPlanOut:
    return BucketPlanOut(
        derivation=plan.derivation,
        size_fallback=plan.announced,
        announcement=plan.announcement,
        notes=list(plan.notes),
        dimensions_with_data=list(plan.dimensions_with_data),
        dimensions_without_data=list(plan.dimensions_without_data),
        dimensions_considered=list(plan.dimensions_considered),
        dimensions_not_considered=list(plan.dimensions_not_considered),
        coverage=dict(plan.coverage),
        coverage_of=plan.coverage_of,
        total_pages=sum(r.size for r in rows),
        buckets=[
            BucketOut(
                id=str(r.id),
                derivation=r.derivation,
                value=r.derivation_value,
                user_order=r.user_order,
                size=r.size,
                uncertainty=r.uncertainty,
                state=r.state,
            )
            for r in rows
        ],
    )


@router.post("/{store_id}/bulk-runs/{run_id}/buckets", response_model=BucketPlanOut)
def derive_run_buckets(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """Derive buckets over the approved scope as it resolves now — pdpd defines them, you order.

    The rule re-resolved is the **run's own copy** of it, so a plan is always a plan for the run
    that asked, not for whatever the saved action has since been edited into. The plan is then
    derived over ``approved_scope(run) ∩ re-resolution``
    (:func:`pdpd.stores.bulk_setup.scope_for_planning`): the plan is the durable list of pages a
    fan-out walks, so a page the human never approved must not be able to enter it even while it
    is transiently in the selection.
    """
    run = _load_run(db, store_id, run_id)
    try:
        resolution = setup_service.resolve_run_scope(db, run=run)
    except setup_service.SelectionRuleUnresolvable as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    try:
        facts = buckets_service.collect_page_facts(
            db,
            store_id=store_id,
            # Collection membership rides the same per-product adapter read `collect_page_facts`
            # already makes for tags/vendor/type (issue #80): when the platform surfaces it, the
            # collection dimension is measured and may be named; when it does not, the plan reports
            # collections as unavailable rather than as a break that failed.
            pdp_ids=setup_service.scope_for_planning(run, resolution),
            adapter=_adapter_for_store(db, store_id),
        )
    except RateBudgetExceeded as exc:
        # Derivation talks to the platform, so it can be throttled. That is a *wait*, not a
        # server fault: say so, and say it is retryable, rather than answering 500.
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "pdpd has used up this store's platform call allowance while reading the "
                "selection, so it stopped rather than pushing your store past its limit. Try "
                f"deriving the buckets again in a moment. ({exc})"
            ),
        ) from exc
    except AdapterError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "pdpd could not read this selection from your store, so it has not made up any "
                f"buckets for it. Try again once the platform is answering. ({exc})"
            ),
        ) from exc
    plan = buckets_service.derive_buckets(facts, exemplar_pdp_id=run.exemplar_pdp_id)
    try:
        rows = buckets_service.persist_plan(db, bulk_run_id=run.id, plan=plan)
    except buckets_service.BucketPlanLocked as exc:
        db.rollback()
        raise _refusal(exc) from exc
    db.commit()
    return _plan_out(plan, rows)


@router.get("/{store_id}/bulk-runs/{run_id}/buckets", response_model=list[BucketOut])
def read_run_buckets(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
):
    run = _load_run(db, store_id, run_id)
    return [
        BucketOut(
            id=str(r.id),
            derivation=r.derivation,
            value=r.derivation_value,
            user_order=r.user_order,
            size=r.size,
            uncertainty=r.uncertainty,
            state=r.state,
        )
        for r in buckets_service.list_buckets(db, bulk_run_id=run.id)
    ]


@router.post("/{store_id}/bulk-runs/{run_id}/buckets/order", response_model=list[BucketOut])
def reorder_run_buckets(
    store_id: uuid.UUID,
    run_id: uuid.UUID,
    payload: BucketOrderIn,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
):
    """Reorder the buckets — the one thing the user may change about them, before the run starts."""
    run = _load_run(db, store_id, run_id)
    try:
        rows = buckets_service.reorder_buckets(db, bulk_run_id=run.id, ordering=payload.bucket_ids)
    except buckets_service.BucketPlanLocked as exc:
        db.rollback()
        raise _refusal(exc) from exc
    except buckets_service.BucketOrderError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    db.commit()
    return [
        BucketOut(
            id=str(r.id),
            derivation=r.derivation,
            value=r.derivation_value,
            user_order=r.user_order,
            size=r.size,
            uncertainty=r.uncertainty,
            state=r.state,
        )
        for r in rows
    ]
