"""Apply a source across its group — gated, relevance-filtered, metered like any bulk action (#99).

Spec 01 §16.6. The pay-off of the group rule and the relevance cascade: take a source that a
merchant bound to a *group*, and apply it across the group's members. This module is where the
three guarantees the issue names all land on one path:

* **The add-on gate.** The whole external-source feature is a per-store add-on
  (:func:`pdpd.entitlements.addons.assert_addon`) — a store that does not hold it is refused here,
  before any product is read.

* **The M6 evidence gate.** A group apply is a bulk action, so it fans out only after one
  representative page has been published to the live site and verified by hand
  (:func:`pdpd.stores.bulk_evidence.assert_fan_out_allowed`) — the *same* primitive the M6 bulk
  pipeline gates on, not a second copy. The run this takes carries the human sign-off; without it,
  nothing publishes.

* **The approved-snapshot boundary.** Membership is re-resolved so the *current* group is
  discovered (auto-inherit), but the run only ever publishes to pages the human actually signed off
  on: a member outside ``run.approved_snapshot`` is a page nobody approved — the evidence exemplar
  says nothing about it — so it is **reported and skipped, never published and never billed**
  (:class:`MemberOutcome.OUTSIDE_APPROVED_SCOPE`). This is the standing invariant *(d)*: nothing
  publishes outside a run's approved snapshot, and the re-resolution never widens a running run. A
  newly-inherited member is surfaced so the merchant can open a fresh run over it; it does not ride
  into this one.

* **Relevance decides membership per page, and billing never doubles.** Each member *inside the
  approved snapshot* is judged by the heuristics-first cascade (:mod:`pdpd.sources.relevance`) — an
  identifier or lexical match resolves for free, only the ambiguous middle costs a stub call, and an
  uncertain verdict lands in the needs-review queue rather than being published blind. An
  **accepted** member is published through the ordinary paid pipeline
  (:func:`pdpd.stores.publish.publish_pdp`) with the run's ``bulk_run_id`` set, so it writes
  **exactly one** ``meter_debit`` — the M6 invariant, reused, not re-implemented. The membership
  resolution and the relevance judging that precede it write **no** debit at all: a detection is not
  a publish, so a single page is never billed twice.

The candidate a member is published with is the source's confirmed **bound facts** rendered onto the
live body (:mod:`pdpd.sources.fleshout`) — pdpd writes only fields the user mapped and bound, never
the title, exactly as everywhere else. A member with no bound facts (nothing to add) is skipped, not
published with an empty change.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import StrEnum

from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.interface import PlatformAdapter
from pdpd.db.models.bulk import BulkRun
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.group_rules import SourceGroupRule
from pdpd.db.models.sources import ExternalSource
from pdpd.entitlements.addons import assert_addon
from pdpd.seams.blobstore import BlobStore
from pdpd.seams.model_gateway import ModelGateway
from pdpd.sources import fleshout as fleshout_service
from pdpd.sources import group_rule as group_rule_service
from pdpd.sources import relevance as relevance_service
from pdpd.stores import publish as publish_service
from pdpd.stores.bulk_evidence import assert_fan_out_allowed
from pdpd.stores.bulk_setup import approved_scope
from pdpd.stores.publish import PublishIntent

__all__ = [
    "MemberOutcome",
    "MemberResult",
    "GroupApplyResult",
    "apply_source_to_group",
]

_BODY_FIELD = "description"


class MemberOutcome(StrEnum):
    """What became of one group member during an apply."""

    PUBLISHED = "published"  # relevant, and published (one meter debit)
    FLAGGED_FOR_REVIEW = "flagged_for_review"  # an uncertain relevance verdict — never published
    NOT_RELEVANT = "not_relevant"  # the cascade rejected the pair — skipped, no publish
    NOTHING_TO_APPLY = "nothing_to_apply"  # relevant, but the source added no bound facts
    NOT_PUBLISHED = "not_published"  # relevant, but the publish pipeline refused/re-presented
    OUTSIDE_APPROVED_SCOPE = "outside_approved_scope"  # a member the run's snapshot never approved


@dataclass(frozen=True)
class MemberResult:
    """One member's outcome — ids and codes only (D-023).

    ``relevance_outcome``/``relevance_stage`` default to *not judged* (``""`` / ``-1``): a member
    skipped **before** the cascade — one outside the run's approved snapshot — was never judged, and
    the result must not fabricate a verdict for it.
    """

    pdp_id: uuid.UUID
    outcome: MemberOutcome
    relevance_outcome: str = ""
    relevance_stage: int = -1
    published_version_id: uuid.UUID | None = None
    publish_status: str | None = None


@dataclass
class GroupApplyResult:
    """What one group apply did: the run it published under, and each member's outcome."""

    rule_id: uuid.UUID
    bulk_run_id: uuid.UUID
    members: list[MemberResult] = field(default_factory=list)

    @property
    def published_version_ids(self) -> tuple[uuid.UUID, ...]:
        return tuple(
            m.published_version_id for m in self.members if m.published_version_id is not None
        )

    @property
    def model_calls(self) -> int:
        return self._model_calls

    _model_calls: int = 0


def apply_source_to_group(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    rule: SourceGroupRule,
    run: BulkRun,
    adapter: PlatformAdapter,
    blobs: BlobStore,
    gateway: ModelGateway,
    user_id: uuid.UUID,
) -> GroupApplyResult:
    """Apply a source across its group's relevant members — gated, judged, and metered once each.

    Order is load-bearing: the **add-on** gate and the **evidence** gate are asserted *first*, so a
    store that may not use the feature, or a run no human signed off on, never reads a product or
    writes a row. Then membership is re-resolved to discover the *current* group (auto-inherit), but
    the run publishes only to pages inside its own ``approved_snapshot`` — a member the human never
    signed off on is reported and skipped (``OUTSIDE_APPROVED_SCOPE``), never published and never
    billed, which is the standing invariant *(d)*: the re-resolution surfaces a new member, it does
    not widen this run onto it. Each in-scope member is judged by the relevance cascade, and an
    accepted one is published through the paid pipeline under this run — one meter debit apiece,
    never both a detection and a publish debit on one page.
    """
    # 1. The add-on gate — the whole feature is a per-store subscription.
    assert_addon(db, store_id=store_id)
    # 2. The M6 evidence gate — a group apply is a bulk action; a human signed off on a page.
    assert_fan_out_allowed(db, run=run)

    source = db.get(ExternalSource, rule.source_id)
    if source is None or source.store_id != store_id:  # pragma: no cover - FK makes this rare
        raise group_rule_service.GroupRuleError(
            group_rule_service.GroupRuleReason.SOURCE_NOT_FOUND, detail=str(rule.source_id)
        )

    # 3. Re-resolve membership (auto-inherit) — the current group, not a stale snapshot.
    membership = group_rule_service.resolve_group_membership(
        db, store_id=store_id, rule=rule, adapter=adapter
    )
    # The human signed off on a *set* (the run's approved snapshot), not on "whatever the group
    # grows into". Publishing is bounded by that set: an auto-inherited member outside it is a page
    # nobody approved, so it is surfaced and skipped — never published, never billed (invariant d).
    approved = set(approved_scope(run))

    bound = fleshout_service.bound_facts(db, store_id=store_id, source_id=rule.source_id)

    calls = 0

    def _count(_result) -> None:
        nonlocal calls
        calls += 1

    members: list[MemberResult] = []
    for pdp_id in membership.member_pdp_ids:
        pdp = db.get(Pdp, pdp_id)
        if pdp is None or pdp.store_id != store_id:  # pragma: no cover
            continue

        # 4. The approved-snapshot boundary — before any judging or publishing. A member the run's
        # human sign-off never covered is reported and skipped, not judged and not published.
        if pdp_id not in approved:
            members.append(
                MemberResult(pdp_id=pdp_id, outcome=MemberOutcome.OUTSIDE_APPROVED_SCOPE)
            )
            continue

        product = adapter.read_product(pdp.platform_product_id)

        # 5. Relevance — cached, heuristics-first. Only the ambiguous middle costs a call.
        assessment = relevance_service.judge_pair(
            db,
            store_id=store_id,
            source_id=rule.source_id,
            pdp_id=pdp_id,
            source_content_hash=source.content_hash,
            source_payload=source.payload,
            product=product,
            gateway=gateway,
            on_model_call=_count,
        )
        if assessment.outcome is relevance_service.Outcome.UNCERTAIN:
            members.append(
                MemberResult(
                    pdp_id=pdp_id,
                    outcome=MemberOutcome.FLAGGED_FOR_REVIEW,
                    relevance_outcome=assessment.outcome.value,
                    relevance_stage=assessment.stage,
                )
            )
            continue
        if assessment.outcome is relevance_service.Outcome.REJECT:
            members.append(
                MemberResult(
                    pdp_id=pdp_id,
                    outcome=MemberOutcome.NOT_RELEVANT,
                    relevance_outcome=assessment.outcome.value,
                    relevance_stage=assessment.stage,
                )
            )
            continue

        # 6. Accepted → apply the bound facts and publish, metered under this run.
        candidate = _candidate_body(db, blobs, store_id=store_id, pdp=pdp, bound=bound)
        if candidate is None:
            members.append(
                MemberResult(
                    pdp_id=pdp_id,
                    outcome=MemberOutcome.NOTHING_TO_APPLY,
                    relevance_outcome=assessment.outcome.value,
                    relevance_stage=assessment.stage,
                )
            )
            continue

        outcome = publish_service.publish_pdp(
            db,
            store_id=store_id,
            pdp_id=pdp_id,
            user_id=user_id,
            adapter=adapter,
            blobs=blobs,
            gateway=gateway,
            candidate_fields={_BODY_FIELD: candidate},
            intent=PublishIntent(bulk_run_id=run.id),
        )
        members.append(
            MemberResult(
                pdp_id=pdp_id,
                outcome=(
                    MemberOutcome.PUBLISHED if outcome.committed else MemberOutcome.NOT_PUBLISHED
                ),
                relevance_outcome=assessment.outcome.value,
                relevance_stage=assessment.stage,
                published_version_id=outcome.version.id if outcome.version else None,
                publish_status=outcome.status,
            )
        )

    result = GroupApplyResult(rule_id=rule.id, bulk_run_id=run.id, members=members)
    result._model_calls = calls
    return result


def _candidate_body(
    db: DbSession,
    blobs: BlobStore,
    *,
    store_id: uuid.UUID,
    pdp: Pdp,
    bound: tuple[fleshout_service.BoundFact, ...],
) -> str | None:
    """The published candidate for one member: the live body with the source's bound facts appended.

    ``None`` when there is nothing to apply — no bound facts, so no change to publish. The fact
    block is the source's own values, escaped and class-free (``fleshout.render_fact_block``), the
    same fragment the single-page flesh-out produces, so the judge and read-back treat it
    identically. pdpd writes only what the user bound — never the title.
    """
    from pdpd.stores import editing as editing_service
    from pdpd.stores import versions as version_queries

    if not bound:
        return None
    base = editing_service.loadable_version(db, pdp.id, store_id=store_id)
    if base is None:
        return None
    base_fields = version_queries.rehydrate_fields(base, blobs)
    live_body = str(base_fields.get(_BODY_FIELD, ""))
    block = fleshout_service.render_fact_block(bound)
    if not block:
        return None
    return f"{live_body}{block}"
