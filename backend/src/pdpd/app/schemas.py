"""Response shapes shared by more than one router.

Currently the **Preservation Report** (spec 01 §6; judge research §7) — the merchant-facing view
of a safety-check verdict. Both publish paths surface the identical report: the paid path shows
it as the thing that blocked (or warned about) a push, the free path shows it as a warning before
the clipboard hand-off. Sharing the shape is what makes those two surfaces read the same to the
merchant, which is the point — the finding does not change because the tier did.

Copy note (design 01 §4): nothing in these fields says "judge", "agent", "commit", or "deploy".
The report's own strings come from :mod:`pdpd.judge.report`, which speaks business consequence.
"""

from __future__ import annotations

from pydantic import BaseModel

from pdpd.judge.report import PreservationReport

__all__ = ["ReportGroupOut", "ReportOut", "report_out"]


class ReportGroupOut(BaseModel):
    """One cause — the grouping that lets one fix answer a whole cluster in a bulk run."""

    cause: str
    severity: str
    consequence: str
    count: int
    details: list[str]


class ReportOut(BaseModel):
    """A safety-check verdict as the merchant sees it: consequence first, grouped by cause."""

    outcome: str
    headline: str
    groups: list[ReportGroupOut]
    actions: list[str]
    #: The deliberately-hostile per-product override — hard fails only, typed, logged, never bulk.
    allow_publish_anyway: bool


def report_out(report: PreservationReport) -> ReportOut:
    return ReportOut(
        outcome=report.outcome,
        headline=report.headline,
        groups=[
            ReportGroupOut(
                cause=g.cause,
                severity=g.severity,
                consequence=g.consequence,
                count=g.count,
                details=[f.detail for f in g.findings],
            )
            for g in report.groups
        ],
        actions=list(report.actions),
        allow_publish_anyway=report.allow_publish_anyway,
    )
