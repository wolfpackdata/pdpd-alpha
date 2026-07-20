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
* :func:`~pdpd.judge.containment.assess_publish_containment` — the containment primitive (spec 01
  §7): does the mapped text appear on the rendered public page? — with the distinct page-builder
  and headless refusals (:mod:`pdpd.judge.builders`).
"""

from __future__ import annotations

from pdpd.judge.builders import (
    UNRECOGNIZED_BUILDER,
    BuilderDetection,
    BuilderSignature,
    detect_builder,
)
from pdpd.judge.containment import (
    DEFAULT_CONFIG,
    ContainmentAssessment,
    ContainmentConfig,
    ContainmentResult,
    DeltaResult,
    Determination,
    Phase,
    assess_publish_containment,
    delta_containment,
    is_headless,
    normalize_text,
    tail_containment,
    text_containment,
    visible_text,
)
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
from pdpd.judge.tier2 import (
    TRIAGE_KINDS,
    TRIAGE_MODEL_TIER,
    Tier2Classification,
    TriageTarget,
    build_triage_prompt,
    classification_to_finding,
    collect_triage_targets,
    entity_fingerprint,
    lost_triage_targets,
    normalized_signature,
    parse_classification,
)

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
    # tier 2 — the model tier (spec 05 §1-2/§6)
    "TRIAGE_KINDS",
    "TRIAGE_MODEL_TIER",
    "Tier2Classification",
    "TriageTarget",
    "normalized_signature",
    "entity_fingerprint",
    "collect_triage_targets",
    "lost_triage_targets",
    "build_triage_prompt",
    "parse_classification",
    "classification_to_finding",
    # containment primitive (spec 01 §7)
    "ContainmentConfig",
    "DEFAULT_CONFIG",
    "Phase",
    "Determination",
    "ContainmentResult",
    "ContainmentAssessment",
    "DeltaResult",
    "assess_publish_containment",
    "text_containment",
    "tail_containment",
    "delta_containment",
    "is_headless",
    "normalize_text",
    "visible_text",
    # page-builder signatures
    "BuilderSignature",
    "BuilderDetection",
    "UNRECOGNIZED_BUILDER",
    "detect_builder",
]
