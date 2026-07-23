"""The source-usability judge — heuristics-first, model tier only for the ambiguous middle (#96).

Postgres-free coverage of :mod:`pdpd.sources.usability`:

* Clear cases are decided by heuristics for free (no gateway call): an identifier, or a name plus
  real prose, or a multi-column table → usable; nothing at all → unusable.
* The ambiguous middle escalates to the model tier — exactly one gateway call. Through the **stub**
  it flags to needs-review (uncertain → flag, never silently pass/fail). A test-injected JSON
  gateway resolves it confidently.
"""

from __future__ import annotations

import pytest

from pdpd.seams.model_gateway import ModelResult, StubModelGateway
from pdpd.sources.interface import Extractor, NormalizedSource, ReasonCode, SourceKind
from pdpd.sources.usability import Tier, Verdict, judge_usability

pytestmark = pytest.mark.unit


class _SpyGateway:
    """Counts calls and returns a canned completion — proves the model tier is (not) invoked."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.calls = 0

    def complete(self, prompt: str, *, system: str | None = None) -> ModelResult:
        self.calls += 1
        return ModelResult(
            text=self.text, input_tokens=1, output_tokens=1, model="test", metadata={}
        )


def _source(**kw) -> NormalizedSource:
    base = dict(
        kind=SourceKind.URL,
        origin="x",
        content_hash="h",
        extractor=Extractor.DOM,
        fields={},
        rows=(),
        identifiers={},
        text="",
    )
    base.update(kw)
    return NormalizedSource(**base)


def test_identifier_is_usable_without_a_gateway_call():
    spy = _SpyGateway("{}")
    verdict = judge_usability(_source(identifiers={"mpn": "AW-3000"}), spy)
    assert verdict.verdict is Verdict.USABLE
    assert verdict.tier is Tier.HEURISTIC
    assert spy.calls == 0  # heuristics decided it for free


def test_name_plus_prose_is_usable():
    src = _source(fields={"name": "Acme Widget 3000", "description": "x" * 60})
    verdict = judge_usability(src, StubModelGateway())
    assert verdict.verdict is Verdict.USABLE
    assert verdict.tier is Tier.HEURISTIC


def test_multi_column_table_is_usable():
    src = _source(rows=({"Name": "Acme", "MPN": "AW-3000"},))
    verdict = judge_usability(src, StubModelGateway())
    assert verdict.verdict is Verdict.USABLE


def test_empty_source_is_unusable():
    verdict = judge_usability(_source(), StubModelGateway())
    assert verdict.verdict is Verdict.UNUSABLE
    assert verdict.reason is ReasonCode.SOURCE_UNUSABLE


def test_ambiguous_middle_flags_through_the_stub():
    # A named product with too-thin prose and no identifier: the ambiguous middle.
    src = _source(fields={"name": "Widget"}, text="short")
    spy = _SpyGateway("[stub:deadbeef] not json")
    verdict = judge_usability(src, spy)
    assert spy.calls == 1  # the model tier ran, exactly once
    assert verdict.verdict is Verdict.NEEDS_REVIEW
    assert verdict.tier is Tier.MODEL_STUB
    assert verdict.escalated is True


def test_injected_json_gateway_resolves_the_middle():
    src = _source(fields={"name": "Widget"}, text="short")
    usable = judge_usability(src, _SpyGateway('{"usable": true, "reason": "ok"}'))
    assert usable.verdict is Verdict.USABLE
    assert usable.tier is Tier.MODEL
    unusable = judge_usability(src, _SpyGateway('{"usable": false, "reason": "thin"}'))
    assert unusable.verdict is Verdict.UNUSABLE
    assert unusable.reason is ReasonCode.SOURCE_UNUSABLE
