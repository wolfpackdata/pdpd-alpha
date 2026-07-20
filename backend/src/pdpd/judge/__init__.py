"""The preservation judge (M3; spec 01 §6, spec 05 §1/§4, research §1-7).

pdpd's provable guarantee that a rewrite did not break the merchant's store. The judge is an
**inventory**, not a diff, and its publish veto is **deterministic code** — a model can protect
more but can never pass a page (:mod:`pdpd.judge.tier1`).

* :func:`~pdpd.judge.tier1.judge_tier1` / :func:`~pdpd.judge.tier1.judge` — the deterministic tier
  over an original/candidate pair.
* :func:`~pdpd.judge.tier1.apply_tier2` — the protection-only seam a model verdict folds through.
* :func:`~pdpd.judge.report.build_report` — the merchant-facing Preservation Report (grouped by
  cause, business consequence named).
* :func:`~pdpd.judge.manifest.extract_manifest` — the identity-keyed inventory, reusing the M2
  fence-and-mask extractors.
"""

from __future__ import annotations

from pdpd.judge.manifest import Entity, JudgeManifest, extract_manifest
from pdpd.judge.report import (
    HARD_FAIL,
    PASS,
    SOFT_FAIL,
    Finding,
    PreservationReport,
    ReportGroup,
    Verdict,
    build_report,
    outcome_for,
)
from pdpd.judge.tier1 import apply_tier2, judge, judge_tier1

__all__ = [
    "PASS",
    "SOFT_FAIL",
    "HARD_FAIL",
    "Entity",
    "JudgeManifest",
    "Finding",
    "Verdict",
    "ReportGroup",
    "PreservationReport",
    "extract_manifest",
    "outcome_for",
    "build_report",
    "judge_tier1",
    "apply_tier2",
    "judge",
]
