"""The source-usability judge — heuristics-first, model tier only for the ambiguous middle.

ADR 0004: *"we can't give the judge too many rules to start."* So this is deliberately minimal and
mirrors the core product's heuristics-first preservation judge (ADR 0003's cascade shape):

* **Heuristics decide the clear cases** for free — a source with a normalized identifier, or a name
  plus real prose, or tabular rows with a recognizable header, is **usable**; a source with no
  signal at all is **unusable**. (The parsers already reject the genuinely *unparseable* file up
  front; this judge grades the readable-but-maybe-thin content that survived parsing.)
* **The model tier runs only for the ambiguous middle** — some content, but weak signal — and it
  goes through the **stub ModelGateway** (D-003). The stub returns a non-JSON digest, so an
  ambiguous source **flags to needs-review** rather than being silently accepted or rejected
  (ADR 0003's "uncertain → flag, never silently skip", applied to usability). A real model — or a
  test-injected JSON gateway — resolves the middle confidently.

Honesty (D-023 / the honesty rule): the judge returns a **verdict + a machine code**, never a
merchant sentence, and it never claims the *stub* measured anything — an unresolved middle is
reported as ``needs_review`` with tier ``model_stub``, which is exactly what happened.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum

from pdpd.seams.model_gateway import ModelGateway, ModelResult
from pdpd.sources.config import DEFAULT_USABILITY_THRESHOLDS, UsabilityThresholds
from pdpd.sources.interface import IngestOutcome, NormalizedSource, ReasonCode

#: The model tier this judge would call at go-live — recorded as provenance on a flagged source.
USABILITY_MODEL_TIER = "source-usability-judge"

USABILITY_SYSTEM = (
    "You judge whether an ingested manufacturer source is usable for enriching a product page. "
    'Reply with a single JSON object: {"usable": true|false, "reason": "<short code>"}.'
)


class Verdict(StrEnum):
    USABLE = "usable"
    UNUSABLE = "unusable"
    NEEDS_REVIEW = "needs_review"


class Tier(StrEnum):
    HEURISTIC = "heuristic"
    MODEL_STUB = "model_stub"  # the model tier ran but the stub could not resolve → flagged
    MODEL = "model"  # a real (or test-injected) model resolved the middle


@dataclass(frozen=True)
class UsabilityVerdict:
    """A usability judgment — verdict, which tier decided it, and a code when not usable."""

    verdict: Verdict
    tier: Tier
    reason: ReasonCode | None = None
    escalated: bool = False

    def to_outcome(self) -> IngestOutcome:
        if self.verdict is Verdict.USABLE:
            return IngestOutcome.INGESTED
        if self.verdict is Verdict.NEEDS_REVIEW:
            return IngestOutcome.NEEDS_REVIEW
        return IngestOutcome.REJECTED


def _heuristic(source: NormalizedSource, thresholds: UsabilityThresholds) -> Verdict:
    """The free, deterministic first pass. USABLE / UNUSABLE for clear cases, else NEEDS_REVIEW.

    ``thresholds`` is the calibration seam (issue #97): the prose floor and the named-column floor
    are Ry's to retune, not constants baked into this function.
    """
    if source.is_empty:
        return Verdict.UNUSABLE
    # Strong signal: any normalized identifier resolves the source as usable outright.
    if source.identifiers:
        return Verdict.USABLE
    # A named product with real prose is usable.
    name = source.fields.get("name", "").strip()
    prose = (source.fields.get("description", "") or source.text).strip()
    if name and len(prose) >= thresholds.min_prose_chars:
        return Verdict.USABLE
    # Tabular data with a recognizable, multi-column header is usable.
    if source.rows:
        header = list(source.rows[0].keys())
        named_cols = [h for h in header if not h.startswith("column_")]
        if len(named_cols) >= thresholds.min_named_columns and len(source.rows) >= 1:
            return Verdict.USABLE
    # Some content, but weak signal — the ambiguous middle. Escalate.
    return Verdict.NEEDS_REVIEW


def build_usability_prompt(source: NormalizedSource) -> str:
    """A compact, deterministic description of the source for the model tier (no raw dump)."""
    return json.dumps(
        {
            "kind": source.kind.value,
            "extractor": source.extractor.value,
            "field_keys": sorted(source.fields.keys()),
            "identifier_keys": sorted(source.identifiers.keys()),
            "row_count": len(source.rows),
            "text_length": len(source.text),
        },
        sort_keys=True,
    )


def _parse_model_verdict(result: ModelResult) -> Verdict:
    """Interpret a model completion — trusted only as strict JSON, else flag (fail to review).

    The deterministic **stub** returns a digest string, not JSON, so it always lands on
    NEEDS_REVIEW — the correct behavior with no real model wired (D-003): an uncertain source is
    flagged, never silently passed or failed. A test may inject a gateway returning real JSON to
    exercise the confident path.
    """
    text = (result.text or "").strip()
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        return Verdict.NEEDS_REVIEW
    if not isinstance(parsed, dict) or "usable" not in parsed:
        return Verdict.NEEDS_REVIEW
    return Verdict.USABLE if bool(parsed["usable"]) else Verdict.UNUSABLE


def judge_usability(
    source: NormalizedSource,
    gateway: ModelGateway,
    thresholds: UsabilityThresholds = DEFAULT_USABILITY_THRESHOLDS,
) -> UsabilityVerdict:
    """Grade a normalized source's usability (ADR 0004). Heuristics first, model only if ambiguous.

    Returns a :class:`UsabilityVerdict`. Only the ambiguous middle makes a gateway call, so the
    common case costs nothing. An unusable verdict carries :attr:`ReasonCode.SOURCE_UNUSABLE`.
    ``thresholds`` is the config seam (issue #97) — the conservative default until Ry calibrates.
    """
    heuristic = _heuristic(source, thresholds)
    if heuristic is Verdict.USABLE:
        return UsabilityVerdict(Verdict.USABLE, Tier.HEURISTIC)
    if heuristic is Verdict.UNUSABLE:
        return UsabilityVerdict(Verdict.UNUSABLE, Tier.HEURISTIC, reason=ReasonCode.SOURCE_UNUSABLE)

    # The ambiguous middle → exactly one model-tier call (the stub until go-live).
    result = gateway.complete(build_usability_prompt(source), system=USABILITY_SYSTEM)
    verdict = _parse_model_verdict(result)
    tier = Tier.MODEL_STUB if verdict is Verdict.NEEDS_REVIEW else Tier.MODEL
    reason = ReasonCode.SOURCE_UNUSABLE if verdict is Verdict.UNUSABLE else None
    return UsabilityVerdict(verdict, tier, reason=reason, escalated=True)


__all__ = [
    "USABILITY_MODEL_TIER",
    "USABILITY_SYSTEM",
    "Verdict",
    "Tier",
    "UsabilityVerdict",
    "build_usability_prompt",
    "judge_usability",
]
