"""Persisting a preservation-judge verdict as a ``judge_report`` row (spec 03 §3).

Thin service over the :class:`~pdpd.db.models.judge.JudgeReport` table: write the deterministic
verdict for a judged version, and append a typed, logged "publish anyway" override. The verdict
itself is computed by the pure judge (:mod:`pdpd.judge.tier1`) — this module only records it.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.judge import JudgeReport
from pdpd.judge.report import Verdict

__all__ = ["persist_verdict", "record_override"]


def persist_verdict(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    version_id: uuid.UUID,
    verdict: Verdict,
    report_id: uuid.UUID | None = None,
) -> JudgeReport:
    """Write ``verdict`` as the version's ``judge_report`` row (outcome + manifest delta).

    ``report_id`` may be pre-supplied so a caller can set the version's ``judge_report_ref`` at
    the version's INSERT — the publish path needs that because ``pdp_version`` is append-only
    (its only permitted UPDATE is closing ``live_until``), so the forward link cannot be patched
    on after the fact.
    """
    report = JudgeReport(
        id=report_id if report_id is not None else uuid.uuid4(),
        store_id=store_id,
        version_id=version_id,
        tier_reached=verdict.tier_reached,
        outcome=verdict.outcome,
        manifest_delta=verdict.manifest_delta(),
        overrides=[],
    )
    db.add(report)
    db.flush()
    return report


def record_override(
    db: DbSession,
    *,
    report_id: uuid.UUID,
    user_id: uuid.UUID,
    reason: str,
    typed_confirmation: str,
) -> JudgeReport:
    """Append a typed, per-product, logged "publish anyway" override to a report.

    Deliberately hostile by policy (research §7): per-product, behind a typed confirmation,
    attributed and logged — **never bulk, never a default**. This records one such override; the
    "never bulk" rule lives in the caller (there is no batch entry point here).
    """
    report = db.get(JudgeReport, report_id)
    if report is None:
        raise ValueError(f"no judge_report {report_id}")
    overrides = list(report.overrides or [])
    overrides.append(
        {
            "by": str(user_id),
            "at": dt.datetime.now(dt.UTC).isoformat(),
            "reason": reason,
            "typed_confirmation": typed_confirmation,
        }
    )
    report.overrides = overrides
    db.flush()
    return report
