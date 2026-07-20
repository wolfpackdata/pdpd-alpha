"""Tier 1 — the deterministic preservation judge (spec 01 §6; spec 05 §1/§4; research §1-6).

The publish veto, in code. Given the pre-read ``original`` body and the proposed ``candidate``,
tier 1 extracts an identity-keyed manifest from each (:mod:`pdpd.judge.manifest`) and asserts
``manifest(original) ⊆ manifest(candidate)`` — plus the intra-document reference/selector
obligations still resolve, the tree still parses, nothing executable was *gained*, and the three
heuristics (blank destination, 2× length, link count). It runs on **100% of pages at ~zero token
cost**, and it **can fail a page outright**.

Two invariants this module exists to hold:

* **The veto is deterministic.** :func:`outcome_for` reads only findings; a hard finding is a hard
  fail, full stop. There is no argument, no prompt, no confidence score.
* **A model can never upgrade an outcome.** Tier 2 (a model, not built here) folds in through
  :func:`apply_tier2`, which can only **add** findings — protect more, annotate — never remove
  one. The type of that seam makes "the model said it's fine, so we published" unrepresentable.

Fail-closed throughout: an entity the extractor cannot classify is protected; a body that cannot
even be analysed is a hard fail, not a pass.
"""

from __future__ import annotations

from collections.abc import Iterable

from pdpd.judge.manifest import (
    Entity,
    JudgeManifest,
    ManifestError,
    candidate_tree_error,
    extract_manifest,
    introduced_executable,
)
from pdpd.judge.report import (
    HARD_FAIL,
    Finding,
    Verdict,
    business_consequence,
    outcome_for,
)

__all__ = [
    "judge_tier1",
    "apply_tier2",
    "judge",
]

# A body whose visible prose falls at/under this many characters is treated as blank (the rewrite
# emptied the description) when the original had real prose.
_BLANK_FLOOR = 8
# The candidate may grow, but growth past this multiple of the original's visible-text length is a
# soft warning (a signal of invented content — a named market failure mode; spec 05 §7).
_LENGTH_MULTIPLE = 2.0


def _cause(kind: str, detail: str) -> str:
    """The Preservation Report's grouping key — the same cause across products shares one fix."""
    if kind == "vendor_hook":
        return f"widget:{detail}"
    if kind == "custom_element":
        return f"element:{detail}"
    if kind in ("mount_point", "selector_obligation"):
        return f"mount:{detail}"
    if kind == "nested_element":
        # Grouped on the outermost element of the lost path — "every product lost the same piece of
        # the same widget" is one fix, whatever depth it sat at.
        return f"widget-internals:{detail.split('>', 1)[0]}"
    if kind in ("attr_value", "hooked_wrapper"):
        # Grouped on the attribute name — "every product lost its data-config" is one fix.
        return f"attribute:{detail.split('=', 1)[0]}"
    if kind in ("tracker_pixel", "noscript"):
        return f"pixel:{detail}"
    if kind in ("iframe", "video", "audio", "object", "embed", "source"):
        return f"embed:{kind}"
    if kind == "jsonld_type":
        return "structured-data"
    if kind in ("affiliate_link", "hyperlink", "link_count"):
        return "links"
    if kind == "reference_obligation":
        return "on-page-links"
    return {
        "script": "script",
        "style": "style",
        "shortcode": "shortcode",
        "template_token": "dynamic-field",
        "comment": "builder-delimiter",
        "media_link": "media",
        "blank_destination": "blank",
        "length_2x": "length",
        "heading_outline": "headings",
        "table": "tables",
        "malformed_tree": "malformed",
        "executable_gained": "injection",
        "unknown": "unclassified",
    }.get(kind, kind)


def _loss_finding(entity: Entity) -> Finding:
    return Finding(
        kind=entity.kind,
        severity=entity.severity,
        detail=entity.detail,
        cause=_cause(entity.kind, entity.detail),
        consequence=business_consequence(entity.kind, entity.detail),
        direction="lost",
    )


def _finding(kind: str, severity: str, detail: str, *, direction: str = "lost") -> Finding:
    return Finding(
        kind=kind,
        severity=severity,
        detail=detail,
        cause=_cause(kind, detail),
        consequence=business_consequence(kind, detail),
        direction=direction,
    )


def _resolve_selector(
    selector: str, targets: set[str], classes: frozenset[str], ids: frozenset[str]
) -> bool:
    """Whether an inline-script selector still matches something in the candidate tree."""
    selector = selector.strip()
    if selector.startswith("."):
        return selector[1:] in classes
    if selector.startswith("#"):
        return selector[1:] in ids
    # A bare getElementById('…') literal — an id.
    return selector in ids


def _obligation_findings(original: JudgeManifest, candidate: JudgeManifest) -> list[Finding]:
    """Assert every intra-document reference and inline-script selector still resolves.

    Research §2's sharpest check: an id matters because *something points at it*, so the question
    is not "does id X still exist" but "do all the original's references still resolve" — the app's
    JavaScript can still find its mount point. An unresolved obligation is a hard fail.
    """
    findings: list[Finding] = []
    for ref in sorted(original.reference_obligations):
        if ref not in candidate.ids:
            findings.append(_finding("reference_obligation", "hard", ref))
    for sel in sorted(original.selector_obligations):
        if not _resolve_selector(
            sel, candidate.resolvable_targets(), candidate.classes, candidate.ids
        ):
            findings.append(_finding("selector_obligation", "hard", sel))
    return findings


def _heuristic_findings(original: JudgeManifest, candidate: JudgeManifest) -> list[Finding]:
    findings: list[Finding] = []

    # Blank destination — the rewrite emptied a page that had real prose (hard).
    if original.visible_text_len > _BLANK_FLOOR and candidate.visible_text_len <= _BLANK_FLOOR:
        findings.append(_finding("blank_destination", "hard", "description is empty"))

    # 2× length — suspicious expansion, review for invented content (soft).
    elif (
        original.visible_text_len > 0
        and candidate.visible_text_len > _LENGTH_MULTIPLE * original.visible_text_len
    ):
        findings.append(
            _finding(
                "length_2x",
                "soft",
                f"{original.visible_text_len} → {candidate.visible_text_len} chars",
            )
        )

    # Link count — a coarse guard beside the per-link subset (soft).
    if len(candidate.hyperlinks) < len(original.hyperlinks):
        dropped = len(original.hyperlinks) - len(candidate.hyperlinks)
        findings.append(_finding("link_count", "soft", f"{dropped} link(s) fewer"))

    # Heading outline — the tabs-app schema (Shopify); a changed/removed heading is soft.
    orig_headings = {h.split(":", 1)[1] for h in original.heading_outline if ":" in h}
    cand_headings = {h.split(":", 1)[1] for h in candidate.heading_outline if ":" in h}
    if not orig_headings <= cand_headings:
        findings.append(_finding("heading_outline", "soft", "heading/tab structure changed"))

    # Spec tables (soft).
    if candidate.table_count < original.table_count:
        findings.append(_finding("table", "soft", "a table was removed"))

    return findings


def _injection_findings(
    original: JudgeManifest, candidate: JudgeManifest, candidate_body: str
) -> list[Finding]:
    """Nothing executable *gained* — the both-directions check (BigCommerce; research §3, §4)."""
    findings: list[Finding] = []
    for key, entity in candidate.entities.items():
        if entity.executable and key not in original.entities:
            findings.append(
                _finding("executable_gained", "hard", entity.detail, direction="gained")
            )
    if introduced_executable(candidate_body):
        findings.append(
            _finding(
                "executable_gained", "hard", "javascript: url or on* handler", direction="gained"
            )
        )
    return findings


def judge_tier1(original: str, candidate: str) -> Verdict:
    """Run the deterministic tier-1 judge over an original/candidate pair.

    Returns a :class:`Verdict` whose outcome is a pure function of the findings. Fail-closed: if
    either body cannot be analysed, or the candidate is a malformed tree, the outcome is a hard
    fail — the judge never passes a page it could not prove safe.
    """
    findings: list[Finding] = []

    # A candidate that does not parse to a valid tree is a site-breaker (unbalanced/misnested tags,
    # duplicate ids). Hard, and the manifest below may be unreliable — but we still try the subset.
    tree_error = candidate_tree_error(candidate)
    if tree_error is not None:
        findings.append(_finding("malformed_tree", "hard", tree_error))

    try:
        original_manifest = extract_manifest(original)
    except ManifestError as exc:
        # Cannot inventory the original → cannot prove preservation → fail closed.
        findings.append(_finding("unknown", "hard", f"original unanalysable: {exc}"))
        return Verdict(outcome=HARD_FAIL, findings=tuple(findings), tier_reached=1)

    try:
        candidate_manifest = extract_manifest(candidate)
    except ManifestError as exc:
        findings.append(_finding("unknown", "hard", f"candidate unanalysable: {exc}"))
        return Verdict(outcome=HARD_FAIL, findings=tuple(findings), tier_reached=1)

    # The subset assertion — every load-bearing entity in the original must survive in the output,
    # **as many times as it occurred**. A plain set subset collapsed identical keys, so a page with
    # two mounts sharing one ``data-app`` value passed when one of them was emptied (issue #51):
    # the surviving twin kept the key alive. Comparing counts makes each occurrence its own
    # obligation, while an *added* occurrence still satisfies the check.
    for key, entity in original_manifest.entities.items():
        if candidate_manifest.counts.get(key, 0) < original_manifest.counts.get(key, 1):
            findings.append(_loss_finding(entity))

    findings.extend(_obligation_findings(original_manifest, candidate_manifest))
    findings.extend(_heuristic_findings(original_manifest, candidate_manifest))
    findings.extend(_injection_findings(original_manifest, candidate_manifest, candidate))

    return Verdict(outcome=outcome_for(findings), findings=tuple(findings), tier_reached=1)


def apply_tier2(verdict: Verdict, extra_findings: Iterable[Finding]) -> Verdict:
    """Fold a tier-2 (model) classification into a tier-1 verdict — protection only.

    **This is the deterministic veto expressed as a type.** Tier 2 can hand back *more* findings
    (an unknown entity it classified as protected, an advisory drift warning) — never a pass, never
    a removal. The outcome is recomputed over the union, so it can only stay the same or get worse.
    A model verdict has no channel through which to upgrade an outcome to pass.
    """
    merged = list(verdict.findings) + list(extra_findings)
    return Verdict(outcome=outcome_for(merged), findings=tuple(merged), tier_reached=2)


def judge(original: str, candidate: str, *, tier2_findings: Iterable[Finding] = ()) -> Verdict:
    """Convenience: run tier 1, then fold in any tier-2 findings (which can only protect more)."""
    verdict = judge_tier1(original, candidate)
    extra = list(tier2_findings)
    if extra:
        return apply_tier2(verdict, extra)
    return verdict
