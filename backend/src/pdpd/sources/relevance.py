"""The heuristics-first relevance cascade with a cached verdict (ADR 0003 decision 3, issue #99).

Spec 01 §16.7. "Is this source relevant to this product?" asked at group scale **without a model
call on every page**. The cascade, in order, and the cost of each:

* **Stage 0 — identifier match.** A normalized MPN/UPC/GTIN/SKU that appears on both the source and
  the product short-circuits to **accept**. Zero model calls; the overwhelming majority of a real
  catalog resolves here.
* **Stage 1 — lexical overlap.** Cheap token overlap (high-specificity model tokens, brand+model,
  attribute/fitment intersection). A strong overlap accepts, a clearly-weak one rejects — both zero
  model calls. Only the **ambiguous middle** falls through.
* **Stage 2 — the model tier (stub).** Consulted **only** for the ambiguous middle, and fed the
  *already-computed features* (never the raw source text — the same discipline the usability judge
  and the field binder keep). A reply is trusted only as strict JSON naming a verdict; the stub's
  non-JSON digest therefore reads as **uncertain**, and an uncertain verdict **flags to a
  needs-review queue** — it is never silently skipped (Q7).

**The verdict is cached on ``(source content_hash, product content_hash)``.** A growing catalog
never re-judges an unchanged pair: the content addresses are stable while the content is, so the
second pass over the same pair is a cache hit and **zero** model calls. This mirrors the core
product's heuristics-first preservation judge and the binding ask cache.

Honesty / D-023: a verdict carries machine codes (``decided_by`` / ``outcome`` / a ``reason_code``
on a review), never a server-authored merchant sentence, and the features it rode on are recorded
so a review shows *why* without pdpd claiming a measurement it did not make.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.normalized import NormalizedProduct
from pdpd.db.models.group_rules import RelevanceReview, RelevanceVerdict
from pdpd.db.version_store import content_hash
from pdpd.seams.model_gateway import ModelGateway, ModelResult
from pdpd.sources.binding import payload_facts
from pdpd.sources.identifiers import normalize_id_value

__all__ = [
    "ACCEPT_COVERAGE",
    "REJECT_COVERAGE",
    "RELEVANCE_MODEL_TIER",
    "RELEVANCE_SYSTEM",
    "REASON_MODEL_UNCERTAIN",
    "Outcome",
    "DecidedBy",
    "RelevanceFeatures",
    "RelevanceAssessment",
    "product_content_hash",
    "product_tokens",
    "product_identifier_values",
    "source_tokens",
    "source_identifier_values",
    "compute_features",
    "assess_relevance",
    "judge_pair",
    "list_reviews",
    "resolve_review",
    "ReviewNotFound",
]

#: Coverage at/above which lexical overlap alone accepts (stage 1). Coverage is the fraction of the
#: **product's** high-specificity tokens the source also carries — how much of the product's
#: identity the source covers.
ACCEPT_COVERAGE = 0.6
#: Coverage at/below which lexical overlap alone rejects (stage 1). Between the two floors is the
#: **ambiguous middle** — the only band that reaches the model tier.
REJECT_COVERAGE = 0.2

#: The model tier the ambiguous middle would call at go-live (recorded / metered as this).
RELEVANCE_MODEL_TIER = "source-relevance-judge"

#: The reason code a model-uncertain verdict carries into the needs-review queue.
REASON_MODEL_UNCERTAIN = "model_uncertain"

RELEVANCE_SYSTEM = (
    "You decide whether a manufacturer source describes a given product. Reply with a single JSON "
    'object {"relevant": true} or {"relevant": false}. Decide only from the features provided.'
)

#: Tokens too generic to carry specificity — dropped before overlap is measured.
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "your",
        "our",
        "this",
        "that",
        "from",
        "kit",
        "set",
        "new",
        "oem",
        "part",
        "parts",
        "product",
        "products",
        "premium",
        "quality",
        "genuine",
    }
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class Outcome(StrEnum):
    """A relevance verdict's outcome (matches the ``relevance_outcome`` DB enum)."""

    ACCEPT = "accept"
    REJECT = "reject"
    UNCERTAIN = "uncertain"


class DecidedBy(StrEnum):
    """Which cascade stage decided a verdict (matches the ``relevance_decided_by`` DB enum)."""

    IDENTIFIER = "identifier"  # stage 0
    LEXICAL = "lexical"  # stage 1
    MODEL = "model"  # stage 2


def _tokens(*texts: str) -> frozenset[str]:
    """High-specificity tokens: lowercase alphanumerics, stopwords and 1–2 char tokens dropped."""
    out: set[str] = set()
    for text in texts:
        for tok in _TOKEN_RE.findall((text or "").lower()):
            if len(tok) >= 3 and tok not in _STOPWORDS:
                out.add(tok)
    return frozenset(out)


def product_tokens(product: NormalizedProduct) -> frozenset[str]:
    """The product's identity tokens: title, product type, and vendor/brand."""
    return _tokens(
        product.identifiers.title or "",
        product.product_type or "",
        product.vendor or "",
    )


def product_identifier_values(product: NormalizedProduct) -> frozenset[str]:
    """The product's normalized identifier values (SKU as alphanumeric, barcode as digits)."""
    values: set[str] = set()
    sku = product.identifiers.sku
    if sku:
        values.add(normalize_id_value("sku", sku))
    upc = product.identifiers.upc
    if upc:
        values.add(normalize_id_value("upc", upc))
    return frozenset(v for v in values if v)


def source_tokens(payload: Mapping[str, object] | None) -> frozenset[str]:
    """The source's specificity tokens: its fields' values, its row columns' values, and its text.

    Read through :func:`pdpd.sources.binding.payload_facts` so the tokens come from exactly the
    facts a binding would — a multi-row spreadsheet's columns included — plus the raw ``text``.
    """
    data = payload or {}
    fact_values = " ".join(str(f.value) for f in payload_facts(data))
    text = str(data.get("text") or "")
    return _tokens(fact_values, text)


def source_identifier_values(payload: Mapping[str, object] | None) -> frozenset[str]:
    """The source's already-normalized identifier values (from the stored extract)."""
    data = payload or {}
    identifiers = data.get("identifiers") or {}
    if not isinstance(identifiers, dict):
        return frozenset()
    return frozenset(str(v) for v in identifiers.values() if str(v).strip())


def product_content_hash(product: NormalizedProduct) -> str:
    """A stable content address of a product's relevance-bearing fields — the key's right half.

    Content-addressed (ADR 0002 discipline) off the exact fields relevance reads, so a product whose
    identity is unchanged hashes identically and its pair with a source is a cache hit. A field the
    merchant edits (a retitle) changes the hash, so the pair is re-judged — which is correct: the
    thing relevance was measured against actually moved.
    """
    return content_hash(
        {
            "title": product.identifiers.title or "",
            "product_type": product.product_type or "",
            "vendor": product.vendor or "",
            "sku": product.identifiers.sku or "",
            "upc": product.identifiers.upc or "",
        }
    )


@dataclass(frozen=True)
class RelevanceFeatures:
    """The computed features the cascade rides on — recorded on the verdict (machine data)."""

    identifier_match: bool
    shared_identifiers: tuple[str, ...]
    lexical_coverage: float  # fraction of the product's tokens the source also carries
    shared_token_count: int
    product_token_count: int

    def as_payload(self) -> dict:
        return {
            "identifier_match": self.identifier_match,
            "shared_identifiers": list(self.shared_identifiers),
            "lexical_coverage": round(self.lexical_coverage, 4),
            "shared_token_count": self.shared_token_count,
            "product_token_count": self.product_token_count,
        }


@dataclass(frozen=True)
class RelevanceAssessment:
    """One pair's verdict: outcome, the stage that decided it, and the features it rode on."""

    outcome: Outcome
    stage: int
    decided_by: DecidedBy
    features: RelevanceFeatures
    #: How many model calls this assessment made — 0 for stages 0/1, 1 for the ambiguous middle.
    model_calls: int = 0


def compute_features(
    source_payload: Mapping[str, object] | None, product: NormalizedProduct
) -> RelevanceFeatures:
    """The pure feature computation — identifier overlap and lexical coverage, no model, no DB."""
    src_ids = source_identifier_values(source_payload)
    prod_ids = product_identifier_values(product)
    shared_ids = tuple(sorted(src_ids & prod_ids))

    src_toks = source_tokens(source_payload)
    prod_toks = product_tokens(product)
    shared = src_toks & prod_toks
    coverage = (len(shared) / len(prod_toks)) if prod_toks else 0.0

    return RelevanceFeatures(
        identifier_match=bool(shared_ids),
        shared_identifiers=shared_ids,
        lexical_coverage=coverage,
        shared_token_count=len(shared),
        product_token_count=len(prod_toks),
    )


def _build_prompt(features: RelevanceFeatures) -> str:
    """A compact, deterministic question for the model tier — features only, never raw text."""
    return json.dumps({"features": features.as_payload()}, sort_keys=True)


def _parse_model_verdict(reply: str) -> Outcome:
    """Interpret a model reply — trusted only as strict JSON naming ``relevant``.

    ``{"relevant": true}`` accepts, ``{"relevant": false}`` rejects; anything else — the stub's
    digest, a malformed object, a missing key — is **uncertain**, which is the honest reading of a
    reply pdpd cannot parse and is what routes the pair to human review rather than a silent skip.
    """
    try:
        parsed = json.loads((reply or "").strip())
    except (ValueError, TypeError):
        return Outcome.UNCERTAIN
    if not isinstance(parsed, dict) or "relevant" not in parsed:
        return Outcome.UNCERTAIN
    value = parsed["relevant"]
    if value is True:
        return Outcome.ACCEPT
    if value is False:
        return Outcome.REJECT
    return Outcome.UNCERTAIN


def assess_relevance(
    source_payload: Mapping[str, object] | None,
    product: NormalizedProduct,
    gateway: ModelGateway,
    *,
    on_model_call: Callable[[ModelResult], None] | None = None,
) -> RelevanceAssessment:
    """Run the cascade over one (source, product) pair — pure of the DB, no cache.

    Stage 0 (identifier) and stage 1 (lexical) never call the gateway; only the ambiguous middle
    does, exactly once, and its reply decides accept/reject/uncertain. ``on_model_call`` meters a
    real call (parity with the binder); the stub always reads as uncertain, so the ambiguous middle
    always lands in review here — which is the deterministic, honest behaviour until go-live.
    """
    features = compute_features(source_payload, product)

    # Stage 0 — identifier match short-circuits to accept, for free.
    if features.identifier_match:
        return RelevanceAssessment(
            outcome=Outcome.ACCEPT,
            stage=0,
            decided_by=DecidedBy.IDENTIFIER,
            features=features,
        )

    # Stage 1 — lexical overlap. Strong accepts, weak rejects — both for free.
    if features.lexical_coverage >= ACCEPT_COVERAGE:
        return RelevanceAssessment(
            outcome=Outcome.ACCEPT,
            stage=1,
            decided_by=DecidedBy.LEXICAL,
            features=features,
        )
    if features.lexical_coverage <= REJECT_COVERAGE:
        return RelevanceAssessment(
            outcome=Outcome.REJECT,
            stage=1,
            decided_by=DecidedBy.LEXICAL,
            features=features,
        )

    # Stage 2 — the ambiguous middle, and only it, reaches the model tier: one call, features only.
    result = gateway.complete(_build_prompt(features), system=RELEVANCE_SYSTEM)
    if on_model_call is not None:
        on_model_call(result)
    outcome = _parse_model_verdict(result.text)
    return RelevanceAssessment(
        outcome=outcome,
        stage=2,
        decided_by=DecidedBy.MODEL,
        features=features,
        model_calls=1,
    )


def judge_pair(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    pdp_id: uuid.UUID,
    source_content_hash: str,
    source_payload: Mapping[str, object] | None,
    product: NormalizedProduct,
    gateway: ModelGateway,
    on_model_call: Callable[[ModelResult], None] | None = None,
) -> RelevanceAssessment:
    """Judge one pair with the cache — a hit re-judges nothing; a miss persists and may flag review.

    The cache key is ``(store, source content_hash, product content_hash)``. On a **hit** the stored
    verdict is returned and the gateway is never touched, so a second pass over an unchanged pair
    costs zero model calls (the whole point of the cache). On a **miss** the cascade runs, the
    verdict row is written, and an **uncertain** outcome opens a needs-review item — one per
    ``(source, pdp)``, updated in place if it already exists so the queue never accumulates
    duplicates for the same pair.
    """
    prod_hash = product_content_hash(product)
    cached = db.scalar(
        select(RelevanceVerdict).where(
            RelevanceVerdict.store_id == store_id,
            RelevanceVerdict.source_content_hash == source_content_hash,
            RelevanceVerdict.product_content_hash == prod_hash,
        )
    )
    if cached is not None:
        features = _features_from_payload(cached.features)
        return RelevanceAssessment(
            outcome=Outcome(cached.outcome),
            stage=cached.stage,
            decided_by=DecidedBy(cached.decided_by),
            features=features,
            model_calls=0,  # a cache hit calls the gateway zero times, by construction
        )

    assessment = assess_relevance(source_payload, product, gateway, on_model_call=on_model_call)
    db.add(
        RelevanceVerdict(
            store_id=store_id,
            source_content_hash=source_content_hash,
            product_content_hash=prod_hash,
            stage=assessment.stage,
            decided_by=assessment.decided_by.value,
            outcome=assessment.outcome.value,
            features=assessment.features.as_payload(),
        )
    )
    if assessment.outcome is Outcome.UNCERTAIN:
        _flag_for_review(
            db,
            store_id=store_id,
            source_id=source_id,
            pdp_id=pdp_id,
            source_content_hash=source_content_hash,
            product_content_hash=prod_hash,
            features=assessment.features,
        )
    db.flush()
    return assessment


def _flag_for_review(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    source_id: uuid.UUID,
    pdp_id: uuid.UUID,
    source_content_hash: str,
    product_content_hash: str,
    features: RelevanceFeatures,
) -> RelevanceReview:
    """Open (or refresh) the needs-review item for an uncertain pair — never a silent skip."""
    row = db.scalar(
        select(RelevanceReview).where(
            RelevanceReview.store_id == store_id,
            RelevanceReview.source_id == source_id,
            RelevanceReview.pdp_id == pdp_id,
        )
    )
    if row is None:
        row = RelevanceReview(
            store_id=store_id,
            source_id=source_id,
            pdp_id=pdp_id,
            source_content_hash=source_content_hash,
            product_content_hash=product_content_hash,
            status="open",
            reason_code=REASON_MODEL_UNCERTAIN,
            features=features.as_payload(),
        )
        db.add(row)
    else:
        row.status = "open"
        row.reason_code = REASON_MODEL_UNCERTAIN
        row.source_content_hash = source_content_hash
        row.product_content_hash = product_content_hash
        row.features = features.as_payload()
        row.resolved_by = None
        row.resolved_at = None
        row.resolution = None
    db.flush()
    return row


class ReviewNotFound(Exception):
    """The needs-review item does not exist in this store (no prose — a code at the edge)."""


def list_reviews(
    db: DbSession, *, store_id: uuid.UUID, open_only: bool = True
) -> tuple[RelevanceReview, ...]:
    """The store's needs-review queue, newest first — open items only unless ``open_only`` off."""
    stmt = select(RelevanceReview).where(RelevanceReview.store_id == store_id)
    if open_only:
        stmt = stmt.where(RelevanceReview.status == "open")
    stmt = stmt.order_by(RelevanceReview.created_at.desc(), RelevanceReview.id)
    return tuple(db.scalars(stmt).all())


def resolve_review(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    review_id: uuid.UUID,
    resolution: Outcome,
    user_id: uuid.UUID,
) -> RelevanceReview:
    """Resolve one needs-review item with a human's ``accept`` / ``reject`` verdict.

    The human's call is the authority the uncertain model could not supply; recording it (who, when,
    which way) is what makes "flag, never silently skip" a closed loop rather than a growing pile.
    An ``uncertain`` resolution is refused — resolving means deciding.
    """
    if resolution is Outcome.UNCERTAIN:
        raise ValueError("a review is resolved with accept or reject, not uncertain")
    row = db.scalar(
        select(RelevanceReview).where(
            RelevanceReview.id == review_id, RelevanceReview.store_id == store_id
        )
    )
    if row is None:
        raise ReviewNotFound(str(review_id))
    row.status = "resolved"
    row.resolution = resolution.value
    row.resolved_by = user_id
    row.resolved_at = _review_now()
    db.flush()
    return row


def _review_now():
    import datetime as _dt

    return _dt.datetime.now(_dt.UTC)


def _features_from_payload(payload: Mapping[str, object] | None) -> RelevanceFeatures:
    data = payload or {}
    return RelevanceFeatures(
        identifier_match=bool(data.get("identifier_match")),
        shared_identifiers=tuple(data.get("shared_identifiers") or ()),
        lexical_coverage=float(data.get("lexical_coverage") or 0.0),
        shared_token_count=int(data.get("shared_token_count") or 0),
        product_token_count=int(data.get("product_token_count") or 0),
    )
