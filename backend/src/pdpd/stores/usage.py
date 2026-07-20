"""Recording ``usage_event`` rows — the metering write path (spec 03 §5, spec 10).

One thin function every metered action calls. It is deliberately generic: the judge's tier-2
escalation is the first caller, but ``usage_event`` is the substrate the Usage dashboard, the cap
forecast, and the D2/D3 NFR watch-metrics all read (spec 10). A row is a *record*, never a gate.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.usage import UsageEvent

__all__ = ["record_usage_event"]


def record_usage_event(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    kind: str,
    operation: str,
    user_id: uuid.UUID | None = None,
    job_id: uuid.UUID | None = None,
    model: str | None = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
    attributes: dict | None = None,
) -> UsageEvent:
    """Append one metered action to the ``usage_event`` stream (store-scoped).

    ``kind`` is the coarse class (``model_call`` / ``platform_call`` / ``publish`` / ``judge``);
    ``operation`` is the finer grouping key the per-operation views slice on (e.g.
    ``judge_tier2_triage``). Token counts default to 0 for non-model events. Flushed, not
    committed — the caller owns the transaction so a meter row and the work it accounts for commit
    together (spec 03 §5's one-transaction invariant).
    """
    event = UsageEvent(
        store_id=store_id,
        user_id=user_id,
        job_id=job_id,
        kind=kind,
        operation=operation,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        attributes=attributes or {},
    )
    db.add(event)
    db.flush()
    return event
