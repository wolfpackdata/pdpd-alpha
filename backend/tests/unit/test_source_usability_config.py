"""The usability judge's threshold config seam (issue #97).

The judge is minimal by design, but the few numbers it turns on are Ry's to calibrate — they live
in :class:`UsabilityThresholds`, not as constants in the judge. These tests prove the seam is
*honored*:
the same borderline source flips verdict when the threshold moves, so a future change that stopped
threading the config through would be caught here.
"""

from __future__ import annotations

import pytest

from pdpd.seams.model_gateway import StubModelGateway
from pdpd.sources.config import DEFAULT_USABILITY_THRESHOLDS, UsabilityThresholds
from pdpd.sources.interface import Extractor, NormalizedSource, SourceKind
from pdpd.sources.usability import Verdict, judge_usability

pytestmark = pytest.mark.unit


def _prose_source(prose: str) -> NormalizedSource:
    """A named source with prose but no identifiers/rows — so only the prose floor decides it."""
    return NormalizedSource(
        kind=SourceKind.PDF,
        origin="brief.pdf",
        content_hash="h",
        extractor=Extractor.PDFPLUMBER,
        fields={"name": "Acme Widget 3000", "description": prose},
        text=prose,
    )


def _tabular_source(header: list[str]) -> NormalizedSource:
    """A row-only source (no name/prose/identifiers) — so only the named-column floor decides it."""
    row = {h: f"v-{h}" for h in header}
    return NormalizedSource(
        kind=SourceKind.SPREADSHEET,
        origin="sheet.csv",
        content_hash="h",
        extractor=Extractor.CSV,
        rows=(row,),
    )


def test_defaults_are_conservative_and_lenient() -> None:
    # The starting calibration is a *low* bar (lenient), so a real source is rarely fought.
    assert DEFAULT_USABILITY_THRESHOLDS.min_prose_chars == 40
    assert DEFAULT_USABILITY_THRESHOLDS.min_named_columns == 2


def test_prose_floor_is_honored() -> None:
    gateway = StubModelGateway()
    prose = "x" * 50  # clears the default 40 floor, below a raised 100 floor

    # Lenient default → usable purely on the prose length.
    assert judge_usability(_prose_source(prose), gateway).verdict is Verdict.USABLE

    # Raise the floor above this source's prose → it is no longer clearly usable, so the judge
    # escalates and (with the stub) flags for review. Counterfactual: a judge that ignored the
    # config would still return USABLE here.
    strict = UsabilityThresholds(min_prose_chars=100)
    assert judge_usability(_prose_source(prose), gateway, strict).verdict is Verdict.NEEDS_REVIEW


def test_named_column_floor_is_honored() -> None:
    gateway = StubModelGateway()
    source = _tabular_source(["Attribute", "Value"])  # two named columns

    assert judge_usability(source, gateway).verdict is Verdict.USABLE

    strict = UsabilityThresholds(min_named_columns=3)
    assert judge_usability(source, gateway, strict).verdict is Verdict.NEEDS_REVIEW


def test_thresholds_reject_a_non_positive_floor() -> None:
    # A zero/negative floor would make the judge call everything usable — never a valid calibration.
    with pytest.raises(ValueError):
        UsabilityThresholds(min_prose_chars=0)
    with pytest.raises(ValueError):
        UsabilityThresholds(min_named_columns=0)
