"""Binding proposals — the AI asks what to relate, one or two at a time (issue #97).

:func:`propose_bindings` is the pure proposal step, Postgres-free. It proves the "never bulk
auto-bind" posture structurally: the batch is capped ("one or two at a time"), it proposes only for
mapped targets, it skips already-bound facts, and it routes each fact to a sensible writable field —
never the title. The confirm/persist guards are exercised over a real DB in the component suite.
"""

from __future__ import annotations

import pytest

from pdpd.seams.model_gateway import ModelResult, StubModelGateway
from pdpd.sources.binding import RationaleCode, propose_bindings

pytestmark = pytest.mark.unit

_ALL_WRITABLE = frozenset({"description", "bullets", "seo_description", "tags", "media"})


class _SpyGateway:
    """Records that the binder consulted the model (the go-live "ask"), returns a fixed reply."""

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, prompt: str, *, system: str | None = None) -> ModelResult:
        self.calls += 1
        return ModelResult(text="[spy]", input_tokens=1, output_tokens=1, model="spy")


def test_batch_is_capped_at_one_or_two() -> None:
    fields = {"a": "1", "b": "2", "c": "3", "d": "4"}
    identifiers = {"mpn": "AW-3000"}
    # Five bindable facts, but the batch never floods — default cap is two.
    two = propose_bindings(fields, identifiers, StubModelGateway(), mapped_fields=_ALL_WRITABLE)
    assert len(two) == 2
    one = propose_bindings(
        fields, identifiers, StubModelGateway(), mapped_fields=_ALL_WRITABLE, limit=1
    )
    assert len(one) == 1


def test_identifier_is_proposed_first_and_routes_to_description() -> None:
    proposals = propose_bindings(
        {"weight": "2kg"}, {"mpn": "AW-3000"}, StubModelGateway(), mapped_fields=_ALL_WRITABLE
    )
    first = proposals[0]
    assert first.source_key == "mpn"
    assert first.pdp_field == "description"
    assert first.rationale_code is RationaleCode.IDENTIFIER_FILLS_GAP
    assert first.value_preview == "AW-3000"


def test_inclusions_route_to_bullets_and_seo_to_seo_description() -> None:
    proposals = propose_bindings(
        {"in_the_box": "cable, manual", "meta_description": "Buy the widget"},
        {},
        StubModelGateway(),
        mapped_fields=_ALL_WRITABLE,
        limit=5,
    )
    by_key = {p.source_key: p for p in proposals}
    assert by_key["in_the_box"].pdp_field == "bullets"
    assert by_key["in_the_box"].rationale_code is RationaleCode.INCLUSIONS_TO_BULLETS
    assert by_key["meta_description"].pdp_field == "seo_description"
    assert by_key["meta_description"].rationale_code is RationaleCode.SEO_METADATA


def test_only_mapped_targets_are_proposed() -> None:
    # description is not mapped → the mpn proposal (which targets description) is not actionable.
    proposals = propose_bindings(
        {}, {"mpn": "AW-3000"}, StubModelGateway(), mapped_fields=frozenset({"tags"})
    )
    assert proposals == ()


def test_already_bound_facts_are_skipped() -> None:
    proposals = propose_bindings(
        {"in_the_box": "cable"},
        {"mpn": "AW-3000"},
        StubModelGateway(),
        mapped_fields=_ALL_WRITABLE,
        already_bound=frozenset({"mpn"}),
    )
    keys = {p.source_key for p in proposals}
    assert "mpn" not in keys
    assert "in_the_box" in keys


def test_the_model_is_consulted_for_provenance() -> None:
    spy = _SpyGateway()
    propose_bindings({"weight": "2kg"}, {"mpn": "AW-3000"}, spy, mapped_fields=_ALL_WRITABLE)
    # The binder asks the model once (the go-live "ask"); the deterministic pairing does not depend
    # on the reply, so the stub's non-JSON output changes nothing.
    assert spy.calls == 1


def test_zero_limit_yields_nothing() -> None:
    out = propose_bindings({"a": "1"}, {}, StubModelGateway(), mapped_fields=_ALL_WRITABLE, limit=0)
    assert out == ()
