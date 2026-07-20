"""Tier-2 judge orchestration — the cache, the one call per fingerprint, the escalation meter.

The pure tier-2 logic (fingerprinting, the model I/O, the protection-only findings) lives in
:mod:`pdpd.judge.tier2`. This module is the *impure* seam that ties it to the store:

1. Find the protected-but-unnamed entities tier 1 lost
   (:func:`~pdpd.judge.tier2.lost_triage_targets`).
2. For each unique **fingerprint**, consult the triage cache. A hit reuses the classification and
   costs **no gateway call**. A miss makes exactly **one** call through the model gateway (the
   stub until go-live, D-003), caches the answer, records the call as a ``usage_event`` escalation.
3. Fold every classification into the tier-1 verdict through
   :func:`~pdpd.judge.tier1.apply_tier2` — which can only add protection, never a pass.

The escalation ``usage_event`` rows are the raw data behind the tier-2 **escalation rate** (spec
10) — the one metric that silently breaks the token economics. The whole point of the cache is
that this rate stays low: a widget seen before does not escalate again.

Nothing here is a gate. Tier 2 can protect more or explain; the deterministic veto is untouched.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy.orm import Session as DbSession

from pdpd.judge.report import Verdict
from pdpd.judge.tier1 import apply_tier2
from pdpd.judge.tier2 import (
    TRIAGE_MODEL_TIER,
    TRIAGE_SYSTEM,
    Tier2Classification,
    build_triage_prompt,
    classification_to_finding,
    lost_triage_targets,
    parse_classification,
)
from pdpd.seams.model_gateway import ModelGateway
from pdpd.stores.triage_cache import cache_classification, get_cached_classification
from pdpd.stores.usage import record_usage_event

__all__ = ["Tier2Outcome", "escalate_and_classify", "TRIAGE_OPERATION"]

#: The ``usage_event.operation`` grouping key for a tier-2 triage escalation — what the
#: escalation-rate metric counts (spec 10).
TRIAGE_OPERATION = "judge_tier2_triage"


@dataclass(frozen=True)
class Tier2Outcome:
    """The result of running tier 2 over a tier-1 verdict.

    ``verdict`` is the (possibly more-protected) merged verdict — ``tier_reached == 2`` whenever
    tier 2 examined anything. ``escalations`` is the number of *real* gateway calls made (cache
    misses); ``cache_hits`` the number avoided. ``classifications`` are the merchant-English
    annotations for the Preservation Report, one per lost fingerprint.
    """

    verdict: Verdict
    classifications: tuple[Tier2Classification, ...] = ()
    escalations: int = 0
    cache_hits: int = 0
    usage_event_ids: tuple[uuid.UUID, ...] = field(default_factory=tuple)

    @property
    def ran(self) -> bool:
        """Whether tier 2 had anything to classify at all."""
        return bool(self.classifications)


def escalate_and_classify(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    original_body: str,
    candidate_body: str,
    verdict: Verdict,
    gateway: ModelGateway,
    user_id: uuid.UUID | None = None,
    job_id: uuid.UUID | None = None,
) -> Tier2Outcome:
    """Run tier 2 over a tier-1 ``verdict`` for one original/candidate pair.

    One gateway call per *unseen* fingerprint; cache hits cost nothing. Every real call is metered
    as an escalation ``usage_event``. The returned verdict is folded through ``apply_tier2`` — a
    model can protect more or annotate, **never pass a page tier 1 failed and never unprotect an
    unknown**. The caller owns the transaction (the meter rows and cache writes commit with it).
    """
    targets = lost_triage_targets(original_body, candidate_body)

    classifications: list[Tier2Classification] = []
    usage_ids: list[uuid.UUID] = []
    escalations = 0
    cache_hits = 0
    # Dedupe within the page: the same widget shape appearing on several lost entities is one call.
    seen: dict[str, Tier2Classification] = {}

    for target in targets:
        if target.fingerprint in seen:
            classifications.append(seen[target.fingerprint])
            continue

        cached = get_cached_classification(db, store_id=store_id, fingerprint=target.fingerprint)
        if cached is not None:
            cache_hits += 1
            seen[target.fingerprint] = cached
            classifications.append(cached)
            continue

        # Cache miss → exactly one gateway call for this fingerprint.
        result = gateway.complete(build_triage_prompt(target.signature), system=TRIAGE_SYSTEM)
        classification = parse_classification(target.fingerprint, result)
        cache_classification(
            db, store_id=store_id, signature=target.signature, classification=classification
        )
        event = record_usage_event(
            db,
            store_id=store_id,
            kind="model_call",
            operation=TRIAGE_OPERATION,
            user_id=user_id,
            job_id=job_id,
            model=result.model,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            attributes={
                "model_tier": TRIAGE_MODEL_TIER,
                "cache": "miss",
                "fingerprint": target.fingerprint,
                "entity_kind": target.kind,
                "confident": classification.confident,
            },
        )
        usage_ids.append(event.id)
        escalations += 1
        seen[target.fingerprint] = classification
        classifications.append(classification)

    # Fold the protection-only annotations in — one finding per unique lost fingerprint.
    extra_findings = [
        classification_to_finding(c) for c in {c.fingerprint: c for c in classifications}.values()
    ]
    merged = apply_tier2(verdict, extra_findings) if classifications else verdict

    return Tier2Outcome(
        verdict=merged,
        classifications=tuple(classifications),
        escalations=escalations,
        cache_hits=cache_hits,
        usage_event_ids=tuple(usage_ids),
    )
