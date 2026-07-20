"""The judge's outcomes and the Preservation Report data shape (spec 01 §6; research §7).

A judge run produces a :class:`Verdict`: an outcome (:data:`PASS` / :data:`SOFT_FAIL` /
:data:`HARD_FAIL`) and the list of :class:`Finding` s that produced it. The outcome is a pure
function of the findings — ``hard_fail`` if any finding is hard, else ``soft_fail`` if any is
soft, else ``pass``. That is the whole veto: **the outcome is deterministic code, and no model
result can upgrade it** (a model contributes findings, never removes them — see
:mod:`pdpd.judge.tier1`).

The merchant never sees a raw verdict. They see a :class:`PreservationReport` that names the
**business consequence** ("your Judge.me reviews widget would disappear"), **grouped by cause**
so one fix applies to a whole cluster in a bulk run, with the three actions the research rules —
fix / edit / skip — and the deliberately-hostile per-product "publish anyway" only where the
policy allows it (never bulk, never on a hard fail by default).
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass

__all__ = [
    "PASS",
    "SOFT_FAIL",
    "HARD_FAIL",
    "Finding",
    "Verdict",
    "ReportGroup",
    "PreservationReport",
    "outcome_for",
    "business_consequence",
    "build_report",
]

# The three outcomes (spec 03 §3 judge_report.outcome enum).
PASS = "pass"
SOFT_FAIL = "soft_fail"
HARD_FAIL = "hard_fail"

# Ordering so ``max`` picks the most severe outcome present.
_OUTCOME_RANK = {PASS: 0, SOFT_FAIL: 1, HARD_FAIL: 2}


@dataclass(frozen=True)
class Finding:
    """One thing the judge found wrong: an entity lost, an obligation unresolved, a heuristic hit.

    ``severity`` is ``hard`` (blocks the publish) or ``soft`` (warns). ``kind`` is the taxonomy
    class (e.g. ``vendor_hook``, ``script``, ``shortcode``, ``blank_destination``) — the golden
    set asserts on it. ``cause`` is the report's grouping key (the same cause across many products
    collapses to one fix); ``consequence`` is the merchant-English business impact.
    """

    kind: str
    severity: str
    detail: str
    cause: str
    consequence: str
    direction: str = "lost"  # "lost" (subset) or "gained" (injection)

    @property
    def hard(self) -> bool:
        return self.severity == "hard"


def outcome_for(findings: list[Finding]) -> str:
    """The deterministic outcome: hard_fail if any hard finding, else soft_fail if any, else pass.

    This is the veto. It reads only the findings — there is no channel through which a model
    verdict can turn a hard finding into a pass.
    """
    if any(f.hard for f in findings):
        return HARD_FAIL
    if findings:
        return SOFT_FAIL
    return PASS


@dataclass(frozen=True)
class Verdict:
    """The judge's result for one page: the outcome, the findings, and the tier that decided it.

    ``manifest_delta`` is the serialisable summary persisted on ``judge_report`` (spec 03 §3): the
    lost/gained entity keys grouped by cause. ``tier_reached`` is 1 for the deterministic tier
    (2 once a model classification is folded in — which can only *add* findings).
    """

    outcome: str
    findings: tuple[Finding, ...]
    tier_reached: int = 1

    @property
    def passed(self) -> bool:
        return self.outcome == PASS

    @property
    def blocks_publish(self) -> bool:
        return self.outcome == HARD_FAIL

    @property
    def hard_findings(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.hard)

    def manifest_delta(self) -> dict:
        """The serialisable delta for the ``judge_report`` row (grouped by cause)."""
        delta: dict[str, list[dict]] = {"lost": [], "gained": []}
        for f in self.findings:
            delta[f.direction].append(
                {
                    "kind": f.kind,
                    "severity": f.severity,
                    "detail": f.detail,
                    "cause": f.cause,
                    "consequence": f.consequence,
                }
            )
        return delta


def business_consequence(kind: str, detail: str) -> str:
    """The merchant-English business consequence of losing an entity of ``kind`` (research §7)."""
    if kind == "vendor_hook":
        return f"the new description is missing your {detail} widget."
    if kind == "custom_element":
        return f"the new description is missing an app element (<{detail}>)."
    if kind == "mount_point":
        return f"an app on this page can no longer find where to load ({detail})."
    if kind == "script":
        return "the new description is missing a script this page needs to work."
    if kind in ("tracker_pixel", "noscript"):
        return f"the new description is missing your {detail}; conversions from this page "
    if kind == "iframe":
        return "the new description is missing an embedded frame/widget."
    if kind in ("video", "audio", "object", "embed", "source"):
        return f"the new description is missing embedded {kind} media."
    if kind == "style":
        return "the new description is missing a <style> block a widget depends on."
    if kind == "jsonld_type":
        return f"the new description drops your {detail} structured data (rich results / SEO)."
    if kind == "shortcode":
        return f"a shortcode would stop rendering: {detail}"
    if kind == "template_token":
        return f"a dynamic field would break: {detail}"
    if kind == "comment":
        return "a builder/theme delimiter would be lost (the page may stop being editable)."
    if kind == "affiliate_link":
        return f"an affiliate/tracking link would be dropped (lost revenue): {detail}"
    if kind == "hyperlink":
        return f"a link would be removed: {detail}"
    if kind == "media_link":
        return f"an image/media reference would be removed: {detail}"
    if kind == "attr_value":
        return f"a setting an app reads off this page would be lost or emptied ({detail})."
    if kind == "nested_element":
        return f"part of an app or widget's own markup would be missing (<{detail}>)."
    if kind == "hooked_wrapper":
        return f"an app would lose the hook it mounts onto in this section ({detail})."
    if kind == "selector_obligation":
        return f"an app's code can no longer find its element ({detail})."
    if kind == "reference_obligation":
        return f"an on-page link/reference would no longer resolve (#{detail})."
    if kind == "blank_destination":
        return "the rewrite left the description effectively blank."
    if kind == "length_2x":
        return "the rewrite more than doubled the description length (review for invented claims)."
    if kind == "link_count":
        return "the rewrite removed one or more links."
    if kind == "heading_outline":
        return "the heading structure changed (may reorder or drop product tabs)."
    if kind == "table":
        return "a specification table would be removed."
    if kind == "malformed_tree":
        return "the rewrite produced broken HTML that could corrupt the page."
    if kind == "executable_gained":
        return f"the rewrite introduced executable code that was not there before ({detail})."
    return f"the new description changed a protected element ({kind})."


@dataclass(frozen=True)
class ReportGroup:
    """One cause in the Preservation Report — the same cause across products shares one fix."""

    cause: str
    severity: str
    consequence: str
    findings: tuple[Finding, ...]

    @property
    def count(self) -> int:
        return len(self.findings)


@dataclass
class PreservationReport:
    """The merchant-facing report for one page's verdict — grouped by cause (research §7).

    The batch never stalls on this: passing pages publish, blocked pages hold. Actions are
    ``fix`` (automatic repair, re-judged), ``edit``, and ``skip`` (keeps the current description
    live). ``allow_publish_anyway`` is the deliberately-hostile per-product override — present
    only for hard fails, always behind a typed confirmation, **never** a bulk button.
    """

    outcome: str
    groups: tuple[ReportGroup, ...] = ()
    actions: tuple[str, ...] = ()
    allow_publish_anyway: bool = False

    @property
    def blocks_publish(self) -> bool:
        return self.outcome == HARD_FAIL

    @property
    def headline(self) -> str:
        if self.outcome == PASS:
            return "Preservation check passed — nothing load-bearing was lost."
        hard = sum(1 for g in self.groups if g.severity == "hard")
        if self.outcome == HARD_FAIL:
            return f"Publish blocked — pdpd could not prove {hard} thing(s) survived the rewrite."
        return "Publish allowed with warnings — review before you apply."


def build_report(verdict: Verdict) -> PreservationReport:
    """Group a verdict's findings by cause into the merchant-facing Preservation Report."""
    grouped: OrderedDict[str, list[Finding]] = OrderedDict()
    # Hard findings first, so the report leads with what blocks the publish.
    for f in sorted(verdict.findings, key=lambda x: (0 if x.hard else 1, x.cause)):
        grouped.setdefault(f.cause, []).append(f)

    groups = tuple(
        ReportGroup(
            cause=cause,
            severity="hard" if any(f.hard for f in fs) else "soft",
            consequence=fs[0].consequence,
            findings=tuple(fs),
        )
        for cause, fs in grouped.items()
    )

    if verdict.outcome == PASS:
        actions: tuple[str, ...] = ()
    elif verdict.outcome == SOFT_FAIL:
        actions = ("accept", "fix", "edit")
    else:  # hard fail
        actions = ("fix", "edit", "skip")

    return PreservationReport(
        outcome=verdict.outcome,
        groups=groups,
        actions=actions,
        # "Publish anyway" exists only on a hard fail, per-product, typed, logged — never bulk.
        allow_publish_anyway=(verdict.outcome == HARD_FAIL),
    )
