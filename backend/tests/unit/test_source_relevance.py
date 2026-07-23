"""The heuristics-first relevance cascade — the pure half, Postgres-free (ADR 0003, issue #99).

:func:`assess_relevance` is the cascade without the DB or the cache: stage 0 (identifier) and
stage 1 (lexical) never touch the gateway, and only the ambiguous middle does — exactly once, fed
features, never raw text. Every test here is **non-vacuous**: it names the counterfactual that would
break if the stage boundary moved, and the spy gateway proves the model-call count is real, not
asserted.

The DB-backed cache and the needs-review persistence are exercised over a real Postgres in
``tests/component/test_relevance_cache.py``; this file proves the arithmetic they ride on.
"""

from __future__ import annotations

import pytest

from pdpd.adapters.normalized import CatalogItem, NormalizedProduct
from pdpd.seams.model_gateway import ModelResult, StubModelGateway
from pdpd.sources import relevance as rel

pytestmark = pytest.mark.unit


class _SpyGateway:
    """Counts model calls and returns a fixed reply — the way the cascade's cost is *measured*."""

    def __init__(self, reply: str = "[spy digest, not json]") -> None:
        self.calls = 0
        self.prompts: list[str] = []
        self._reply = reply

    def complete(self, prompt: str, *, system: str | None = None) -> ModelResult:
        self.calls += 1
        self.prompts.append(prompt)
        return ModelResult(text=self._reply, input_tokens=1, output_tokens=1, model="spy")


def _product(
    *,
    title: str = "Brembo Ceramic Brake Pad X99",
    product_type: str = "Brake Pads",
    vendor: str = "Brembo",
    sku: str | None = None,
    upc: str | None = None,
    gid: str = "gid://shopify/Product/1",
) -> NormalizedProduct:
    return NormalizedProduct(
        platform_product_id=gid,
        identifiers=CatalogItem(
            platform_product_id=gid,
            platform_variant_id=None,
            sku=sku,
            upc=upc,
            parent_id=None,
            title=title,
            url=None,
        ),
        description_html="",
        seo_title=None,
        seo_description=None,
        tags=(),
        product_type=product_type,
        vendor=vendor,
        template_signal=None,
        media=(),
        discovered_metafields=(),
    )


def _source(*, identifiers=None, text: str = "", fields=None) -> dict:
    return {
        "identifiers": identifiers or {},
        "fields": fields or {},
        "rows": [],
        "text": text,
    }


# --- stage 0: identifier match short-circuits to accept, for free -----------------------------
def test_identifier_match_accepts_at_stage_zero_with_zero_model_calls() -> None:
    spy = _SpyGateway()
    product = _product(sku="FP-000-0")
    source = _source(identifiers={"sku": "FP-000-0"}, text="unrelated windshield wiper rubber")
    result = rel.assess_relevance(source, product, spy)
    assert result.outcome is rel.Outcome.ACCEPT
    assert result.stage == 0 and result.decided_by is rel.DecidedBy.IDENTIFIER
    # Non-vacuous: the identifier is the *only* thing accepting here — the source text is unrelated,
    # so without stage 0 this pair would fall through to lexical (a reject) or the model. It does
    # not, and the gateway is never touched.
    assert spy.calls == 0
    assert result.model_calls == 0


def test_without_identifier_match_the_same_unrelated_pair_does_not_accept_at_stage_zero() -> None:
    # The counterfactual for the test above: drop the shared identifier and stage 0 no longer fires.
    spy = _SpyGateway()
    product = _product(sku="FP-000-0")
    source = _source(identifiers={"sku": "DIFFERENT-9"}, text="unrelated windshield wiper rubber")
    result = rel.assess_relevance(source, product, spy)
    assert result.decided_by is not rel.DecidedBy.IDENTIFIER


# --- stage 1: lexical overlap, both ways, for free --------------------------------------------
def test_strong_lexical_overlap_accepts_at_stage_one_with_zero_model_calls() -> None:
    spy = _SpyGateway()
    product = _product()  # tokens: brembo, ceramic, brake, pad, x99 (+ "pads" from type)
    source = _source(text="Brembo ceramic brake pad X99 pads")  # covers all → coverage 1.0
    result = rel.assess_relevance(source, product, spy)
    assert result.outcome is rel.Outcome.ACCEPT
    assert result.stage == 1 and result.decided_by is rel.DecidedBy.LEXICAL
    assert spy.calls == 0  # a lexical match never pays for the model
    assert result.features.lexical_coverage >= rel.ACCEPT_COVERAGE


def test_weak_lexical_overlap_rejects_at_stage_one_with_zero_model_calls() -> None:
    spy = _SpyGateway()
    product = _product()
    source = _source(text="Rain-X windshield wiper silicone refill blade")  # shares nothing
    result = rel.assess_relevance(source, product, spy)
    assert result.outcome is rel.Outcome.REJECT
    assert result.stage == 1 and result.decided_by is rel.DecidedBy.LEXICAL
    assert spy.calls == 0
    assert result.features.lexical_coverage <= rel.REJECT_COVERAGE


# --- stage 2: only the ambiguous middle reaches the model -------------------------------------
def test_ambiguous_middle_reaches_the_model_exactly_once_and_the_stub_is_uncertain() -> None:
    spy = _SpyGateway()  # a digest, not JSON → the honest reading is "uncertain"
    product = _product()  # 6 product tokens
    source = _source(text="Brembo brake")  # shares brembo+brake = 2/6 = 0.33 → the middle band
    result = rel.assess_relevance(source, product, spy)
    assert result.stage == 2 and result.decided_by is rel.DecidedBy.MODEL
    assert result.outcome is rel.Outcome.UNCERTAIN
    # The one call the whole cascade ever makes — and it is made here, for this band only.
    assert spy.calls == 1 and result.model_calls == 1
    assert rel.REJECT_COVERAGE < result.features.lexical_coverage < rel.ACCEPT_COVERAGE


def test_the_model_call_carries_features_not_the_raw_source_text() -> None:
    spy = _SpyGateway()
    secret = "supercalifragilisticexpialidocious"
    product = _product()
    source = _source(text=f"Brembo brake {secret}")
    rel.assess_relevance(source, product, spy)
    # Same discipline as the binder / usability judge: the raw source prose never reaches the model;
    # only the computed features do.
    assert spy.calls == 1
    assert secret not in spy.prompts[0]


def test_the_stub_gateway_is_deterministically_uncertain_in_the_middle() -> None:
    product = _product()
    source = _source(text="Brembo brake")
    result = rel.assess_relevance(source, product, StubModelGateway())
    assert result.outcome is rel.Outcome.UNCERTAIN  # the real stub, not the spy


def test_a_model_that_answers_json_accepts_or_rejects_the_middle() -> None:
    product = _product()
    source = _source(text="Brembo brake")
    accept_gw = _SpyGateway(reply='{"relevant": true}')
    reject_gw = _SpyGateway(reply='{"relevant": false}')
    assert rel.assess_relevance(source, product, accept_gw).outcome is rel.Outcome.ACCEPT
    assert rel.assess_relevance(source, product, reject_gw).outcome is rel.Outcome.REJECT


# --- the parser and the content hash ----------------------------------------------------------
def test_parse_model_verdict_trusts_only_strict_json() -> None:
    assert rel._parse_model_verdict('{"relevant": true}') is rel.Outcome.ACCEPT
    assert rel._parse_model_verdict('{"relevant": false}') is rel.Outcome.REJECT
    assert rel._parse_model_verdict("[stub digest]") is rel.Outcome.UNCERTAIN
    assert rel._parse_model_verdict('{"other": 1}') is rel.Outcome.UNCERTAIN
    assert rel._parse_model_verdict('{"relevant": "maybe"}') is rel.Outcome.UNCERTAIN


def test_product_content_hash_is_stable_and_moves_with_content() -> None:
    a = _product(title="Brembo Ceramic Brake Pad X99")
    same = _product(title="Brembo Ceramic Brake Pad X99")
    retitled = _product(title="Brembo Ceramic Brake Pad X100")
    assert rel.product_content_hash(a) == rel.product_content_hash(same)
    # The hash is the cache key's right half: a page the merchant retitled must re-judge, so the
    # hash has to move when the content it measured moves.
    assert rel.product_content_hash(a) != rel.product_content_hash(retitled)
