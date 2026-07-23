"""Binding proposals — the AI asks what to relate, one or two at a time (issue #97).

:func:`propose_bindings` is the pure proposal step, Postgres-free. It proves the "never bulk
auto-bind" posture structurally: the batch is capped ("one or two at a time"), it proposes only for
mapped targets, it skips already-bound facts, and it routes each fact to a sensible writable field —
never the title. The confirm/persist guards are exercised over a real DB in the component suite.

Two properties this file carries beyond the pairing itself:

* **A spreadsheet's facts are its columns.** A multi-row manufacturer export has no ``fields`` at
  all — everything it knows lives in ``rows``. If the binder only read ``fields``/``identifiers``,
  the *preferred* source kind (ADR 0004) would propose nothing at all.
* **The model tier follows the cascade.** It is consulted only for a fact the heuristic did not
  recognize, at most once per batch, and its answer is *used* — a JSON reply changes the target and
  the recorded provenance. A source of recognized facts, or one with nothing to propose, costs zero
  model calls.
"""

from __future__ import annotations

import json

import pytest

from pdpd.seams.model_gateway import ModelResult, StubModelGateway
from pdpd.sources.binding import (
    BINDING_MODEL_TIER,
    HEURISTIC_TIER,
    MAX_PROPOSAL_BATCH,
    RationaleCode,
    propose_bindings,
    source_facts,
)

pytestmark = pytest.mark.unit

_ALL_WRITABLE = frozenset({"description", "bullets", "seo_description", "tags", "media"})


class _SpyGateway:
    """Records that the binder consulted the model (the go-live "ask"), returns a fixed reply."""

    def __init__(self, reply: str = "[spy]") -> None:
        self.calls = 0
        self.prompts: list[str] = []
        self._reply = reply

    def complete(self, prompt: str, *, system: str | None = None) -> ModelResult:
        self.calls += 1
        self.prompts.append(prompt)
        return ModelResult(text=self._reply, input_tokens=1, output_tokens=1, model="spy")


class _DictCache:
    """An in-memory stand-in for the Postgres binding-ask cache."""

    def __init__(self) -> None:
        self.entries: dict[str, str] = {}

    def get(self, fingerprint: str) -> str | None:
        return self.entries.get(fingerprint)

    def put(self, fingerprint: str, *, prompt: str, answer: str, model: str) -> None:
        self.entries[fingerprint] = answer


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


def test_the_cap_is_a_ceiling_not_a_default() -> None:
    # A caller asking for the whole source gets the cap, not the source. "One or two at a time" is
    # a hard ceiling here; the HTTP boundary refuses an over-limit request outright (422).
    fields = {f"attr_{i}": str(i) for i in range(50)}
    flood = propose_bindings(
        fields, {"mpn": "AW-3000"}, StubModelGateway(), mapped_fields=_ALL_WRITABLE, limit=999
    )
    assert len(flood) == MAX_PROPOSAL_BATCH


def test_identifier_is_proposed_first_and_routes_to_description() -> None:
    proposals = propose_bindings(
        {"weight": "2kg"}, {"mpn": "AW-3000"}, StubModelGateway(), mapped_fields=_ALL_WRITABLE
    )
    first = proposals[0]
    assert first.source_key == "mpn"
    assert first.pdp_field == "description"
    assert first.rationale_code is RationaleCode.IDENTIFIER_FILLS_GAP
    assert first.value_preview == "AW-3000"
    assert first.decided_by == HEURISTIC_TIER


def test_inclusions_route_to_bullets_and_seo_to_seo_description() -> None:
    proposals = propose_bindings(
        {"in_the_box": "cable, manual", "meta_description": "Buy the widget"},
        {},
        StubModelGateway(),
        mapped_fields=_ALL_WRITABLE,
        limit=2,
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


def test_zero_limit_yields_nothing() -> None:
    out = propose_bindings({"a": "1"}, {}, StubModelGateway(), mapped_fields=_ALL_WRITABLE, limit=0)
    assert out == ()


# --- a spreadsheet's facts are its columns (the preferred source kind) ------------------------
_SHEET_ROWS = (
    {"Name": "Widget 3000", "MPN": "AW-3000", "Material": "6061 aluminium", "Fitment": "2015-2020"},
    {"Name": "Widget 4000", "MPN": "AW-4000", "Material": "steel", "Fitment": "2021+"},
)


def test_source_facts_reads_the_columns_of_a_multi_row_sheet() -> None:
    facts = source_facts({}, {}, _SHEET_ROWS)
    keys = [f.key for f in facts]
    # Every column is a fact; the identifier-shaped column sorts first.
    assert keys[0] == "MPN"
    assert set(keys) == {"MPN", "Name", "Material", "Fitment"}
    by_key = {f.key: f for f in facts}
    assert by_key["Material"].value == "6061 aluminium"  # the first non-empty cell, verbatim
    assert by_key["MPN"].is_identifier is True
    assert by_key["Material"].is_identifier is False


def test_a_multi_row_sheet_proposes_its_columns() -> None:
    # The regression this exists for: a real manufacturer export (many rows, no `fields`, no
    # source-level identifiers) proposed *nothing* when the binder read only fields/identifiers.
    first = propose_bindings(
        {}, {}, StubModelGateway(), mapped_fields=_ALL_WRITABLE, rows=_SHEET_ROWS
    )
    assert [p.source_key for p in first] == ["MPN", "Name"]
    assert first[0].pdp_field == "description"
    assert first[0].rationale_code is RationaleCode.IDENTIFIER_FILLS_GAP

    # ...and the next batch reaches the fit/inclusions and spec-metadata columns issue #97 names.
    second = propose_bindings(
        {},
        {},
        StubModelGateway(),
        mapped_fields=_ALL_WRITABLE,
        rows=_SHEET_ROWS,
        already_bound=frozenset({"MPN", "Name"}),
    )
    by_key = {p.source_key: p for p in second}
    assert set(by_key) == {"Material", "Fitment"}
    assert by_key["Fitment"].pdp_field == "bullets"  # fit → the inclusions bullet list
    assert by_key["Fitment"].value_preview == "2015-2020"
    assert by_key["Material"].value_preview == "6061 aluminium"


def test_a_column_already_carried_as_a_source_identifier_is_not_offered_twice() -> None:
    # A single-row sheet detects `mpn` at the source level *and* has an `MPN` column — one fact.
    facts = source_facts({}, {"mpn": "AW3000"}, ({"Name": "Widget", "MPN": "AW-3000"},))
    assert [f.key for f in facts] == ["mpn", "Name"]


def test_an_empty_column_carries_no_fact() -> None:
    rows = ({"Name": "Widget", "Notes": ""}, {"Name": "Other", "Notes": "  "})
    facts = source_facts({}, {}, rows)
    assert [f.key for f in facts] == ["Name"]


# --- the model tier: cascade discipline ------------------------------------------------------
def test_the_model_is_consulted_for_the_ambiguous_middle() -> None:
    spy = _SpyGateway()
    propose_bindings({"weight": "2kg"}, {"mpn": "AW-3000"}, spy, mapped_fields=_ALL_WRITABLE)
    # `mpn` the heuristic recognizes for free; `weight` it does not — one call for the batch.
    assert spy.calls == 1
    # The source's own values never reach the model — keys and allowed targets only.
    assert "2kg" not in spy.prompts[0]
    assert "weight" in spy.prompts[0]


def test_recognized_facts_cost_no_model_call() -> None:
    spy = _SpyGateway()
    proposals = propose_bindings(
        {"in_the_box": "cable", "meta_description": "buy it"},
        {"mpn": "AW-3000"},
        spy,
        mapped_fields=_ALL_WRITABLE,
        limit=2,
    )
    assert len(proposals) == 2
    assert spy.calls == 0  # every proposed fact was recognized by the free heuristic


def test_nothing_to_propose_costs_no_model_call() -> None:
    # The regression: the ask fired on every request, including one that proposed nothing at all.
    spy = _SpyGateway()
    assert propose_bindings({"weight": "2kg"}, {}, spy, mapped_fields=frozenset()) == ()
    assert spy.calls == 0


def test_a_json_reply_changes_the_target_and_the_recorded_provenance() -> None:
    # The model tier is load-bearing, not decorative: a strict-JSON answer re-routes an ambiguous
    # fact and the proposal records *which tier decided it*.
    spy = _SpyGateway(reply=json.dumps({"care_notes": "bullets"}))
    proposals = propose_bindings(
        {"care_notes": "wash cold"}, {}, spy, mapped_fields=_ALL_WRITABLE, limit=1
    )
    assert spy.calls == 1
    assert proposals[0].pdp_field == "bullets"
    assert proposals[0].rationale_code is RationaleCode.MODEL_PAIRED
    assert proposals[0].decided_by == BINDING_MODEL_TIER


def test_the_stubs_non_json_reply_leaves_the_heuristic_standing() -> None:
    proposals = propose_bindings(
        {"care_notes": "wash cold"}, {}, StubModelGateway(), mapped_fields=_ALL_WRITABLE, limit=1
    )
    assert proposals[0].pdp_field == "description"
    assert proposals[0].rationale_code is RationaleCode.SPEC_METADATA
    assert proposals[0].decided_by == HEURISTIC_TIER


def test_the_model_can_never_name_an_unmapped_or_readonly_field() -> None:
    # A reply naming a field the user did not map, or the read-only title, is discarded — a model
    # can never widen what pdpd may write.
    spy = _SpyGateway(reply=json.dumps({"care_notes": "tags", "other": "title_readonly"}))
    proposals = propose_bindings(
        {"care_notes": "wash cold"},
        {},
        spy,
        mapped_fields=frozenset({"description"}),
        limit=1,
    )
    assert proposals[0].pdp_field == "description"
    assert proposals[0].decided_by == HEURISTIC_TIER


def test_the_ask_is_cached_so_a_repeat_costs_nothing() -> None:
    # The economics guard, mirroring the tier-2 triage cache: asking the same question about the
    # same source twice makes exactly one call.
    cache = _DictCache()
    spy = _SpyGateway(reply=json.dumps({"care_notes": "bullets"}))
    kwargs = {
        "mapped_fields": _ALL_WRITABLE,
        "limit": 1,
        "source_hash": "sha-of-the-source",
        "cache": cache,
    }
    first = propose_bindings({"care_notes": "wash cold"}, {}, spy, **kwargs)
    second = propose_bindings({"care_notes": "wash cold"}, {}, spy, **kwargs)
    assert spy.calls == 1
    assert len(cache.entries) == 1
    # And the cached answer is re-applied, not merely swallowed.
    assert second[0].pdp_field == first[0].pdp_field == "bullets"
    assert second[0].decided_by == BINDING_MODEL_TIER


def test_a_real_call_is_reported_to_the_caller_for_metering() -> None:
    # The router records this on the `usage_event` stream; without the hook a model call would
    # leave no trace at all (the stream is a record, not a cap gate — see BINDING_OPERATION).
    seen: list[str] = []
    spy = _SpyGateway()
    propose_bindings(
        {"care_notes": "wash cold"},
        {},
        spy,
        mapped_fields=_ALL_WRITABLE,
        limit=1,
        on_model_call=lambda result: seen.append(result.model),
    )
    assert seen == ["spy"]
