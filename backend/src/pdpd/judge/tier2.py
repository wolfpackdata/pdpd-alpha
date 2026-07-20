"""Tier 2 — the preservation judge's model tier (spec 01 §6; spec 05 §1-2/§6; research §5).

Tier 1 (:mod:`pdpd.judge.tier1`) is the deterministic veto and runs on 100% of pages at ~zero
token cost. Tier 2 is a **model call only for what tier 1 cannot classify** — and it is *never a
gate*. Its three jobs (research §5):

* **Unknown-entity triage.** When the extractor protects an entity it could only classify
  *structurally* (an opaque payload, a bare custom element, an empty JS mount point) but could not
  name in merchant terms, tier 2 asks a model *what it is* — and the answer is **cached by entity
  fingerprint** so the same widget across 40,000 SKUs costs exactly one call (spec 05 §6).
* **Explanation.** Turn the protected entity into merchant-readable English for the Preservation
  Report ("this looks like a customer-reviews widget").
* **Repair.** Propose a fix the merchant can act on.

Two invariants this module exists to hold, both **structural, not conventional**:

* **The model can never unprotect.** :func:`classification_to_finding` always emits a *hard*,
  protection-only finding, and tier-2 output reaches a verdict only through
  :func:`~pdpd.judge.tier1.apply_tier2`, which can only *add* findings. There is no value a model
  can return — not even a confident "this is harmless" — that removes a protection or upgrades an
  outcome to pass. *Unknown → protected, always.*
* **Fail-closed on garbage.** :func:`parse_classification` trusts a model response only if it is a
  well-formed, complete classification; **any** deviation (the stub's non-JSON digest, a truncated
  object, a wrong-typed field) falls to the protective default. A model that returns nonsense
  leaves the entity protected, exactly as if tier 2 had never run.

The module is **pure** — no DB, no gateway ownership, no network. The store layer
(:mod:`pdpd.stores.judge_tier2`) owns the cache, the one gateway call per fingerprint, and the
escalation accounting into ``usage_event``.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

from pdpd.ai.fence_mask import fence_and_mask
from pdpd.judge.manifest import _WRAP, HARD, _classify_atomic_token, extract_manifest
from pdpd.judge.report import Finding
from pdpd.seams.model_gateway import ModelResult

__all__ = [
    "TRIAGE_KINDS",
    "TRIAGE_MODEL_TIER",
    "TRIAGE_SYSTEM",
    "TriageTarget",
    "Tier2Classification",
    "normalized_signature",
    "entity_fingerprint",
    "collect_triage_targets",
    "lost_triage_targets",
    "build_triage_prompt",
    "parse_classification",
    "classification_to_finding",
]

#: The taxonomy classes tier 1 protects but cannot *name* in merchant terms — the triage remit.
#: A ``vendor_hook`` already carries a recognised brand (Judge.me, Yotpo…), so it is deliberately
#: excluded; these three are "protected, but we don't yet know what app it is."
TRIAGE_KINDS = frozenset({"unknown", "custom_element", "mount_point"})

#: The configured model tier for unknown-entity triage — **recorded, never chosen at call time**
#: (spec 05 §2: small / Haiku-class for high-volume, narrow-answer triage; the mid / Sonnet-class
#: tier the same table assigns to explanation/repair drafting folds into the same call under the
#: stub). Written onto every escalation's ``usage_event`` so the ops metric knows what ran.
TRIAGE_MODEL_TIER = "small"

TRIAGE_SYSTEM = (
    "You are pdpd's preservation safety model. You are shown the normalized structural signature "
    "of a single element that pdpd found on a merchant's product page and could not identify "
    "deterministically. It has already been PROTECTED — your job is only to say what it most "
    "likely is, in plain merchant English, and how to keep it. You never decide whether to keep "
    "it; pdpd always keeps a protected element regardless of your answer. Respond with a single "
    "JSON object and nothing else, with keys: category (a short slug), label (a merchant-facing "
    "name), load_bearing (boolean — is losing it likely to break something), explanation (one "
    "merchant-English sentence), repair (one merchant-English sentence), confidence (0..1)."
)

# Runs of two or more digits are SKU/product-id noise — collapse them so one widget across many
# SKUs fingerprints identically. A lone digit (``h2``, ``col-3``) is structural and kept.
_DIGIT_RUN = re.compile(r"\d{2,}")
_WS_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class TriageTarget:
    """One protected-but-unnamed entity to triage, plus its SKU-invariant fingerprint.

    ``key`` is the manifest identity (so "was it lost?" is a set membership test); ``fingerprint``
    is the structural signature's hash — **stable across SKUs**, so it is the cache key that makes
    triage one-call-per-widget; ``signature`` is the normalized skeleton the model actually sees
    (never the raw, per-SKU markup, never full HTML — research §5).
    """

    key: str
    kind: str
    fingerprint: str
    signature: str


@dataclass(frozen=True)
class Tier2Classification:
    """A model's triage answer for one fingerprint — an *annotation*, never a verdict.

    ``load_bearing`` is the model's opinion and is used **only to protect more, never less**:
    a protected entity stays protected whatever this says. ``confident`` is ``False`` for the
    fail-closed default (an untrusted / unparseable model response), which every non-JSON stub
    completion produces.
    """

    fingerprint: str
    category: str
    label: str
    merchant_explanation: str
    repair_proposal: str
    load_bearing: bool
    confident: bool
    model: str

    def to_payload(self) -> dict:
        """The JSONB-serialisable body persisted in the triage cache (fingerprint is the key)."""
        return {
            "category": self.category,
            "label": self.label,
            "merchant_explanation": self.merchant_explanation,
            "repair_proposal": self.repair_proposal,
            "load_bearing": self.load_bearing,
            "confident": self.confident,
            "model": self.model,
        }

    @classmethod
    def from_payload(cls, fingerprint: str, payload: dict) -> Tier2Classification:
        """Reconstruct a cached classification from its stored payload."""
        return cls(
            fingerprint=fingerprint,
            category=str(payload.get("category", "unidentified")),
            label=str(payload.get("label", "an unrecognized element")),
            merchant_explanation=str(payload.get("merchant_explanation", "")),
            repair_proposal=str(payload.get("repair_proposal", "")),
            load_bearing=bool(payload.get("load_bearing", True)),
            confident=bool(payload.get("confident", False)),
            model=str(payload.get("model", "")),
        )


# --- fingerprinting -----------------------------------------------------------------------


def _mask_digits(text: str) -> str:
    return _DIGIT_RUN.sub("#", text)


def _skeleton(tag: Tag) -> str:
    """A canonical structural skeleton of an element — tag/class/attr *names* only, no values,
    no text. SKU-specific ids and numbers are digit-masked so the shape is stable across products.
    """
    parts = [_mask_digits(tag.name)]

    class_tokens = tag.get("class") or []
    if isinstance(class_tokens, str):  # defensive — bs4 returns a list, but be safe
        class_tokens = class_tokens.split()
    if class_tokens:
        toks = sorted({_mask_digits(c) for c in class_tokens if c})
        parts.append("class=" + "|".join(toks))

    attr_names = sorted({_mask_digits(a) for a in tag.attrs if a != "class"})
    if attr_names:
        parts.append("@" + ",".join(attr_names))

    head = "".join(parts)
    children = [c for c in tag.children if isinstance(c, Tag)]
    if children:
        return f"{head}({';'.join(_skeleton(c) for c in children)})"
    return head


def normalized_signature(markup: str) -> str:
    """The SKU-invariant structural signature of an entity's markup.

    A markup that parses to an element becomes a tag/class/attr skeleton (values and text dropped,
    digit-runs masked); a non-element payload (an opaque comment-free blob) becomes its normalized,
    digit-masked text, capped. This is both the cache fingerprint's basis and the *only* thing the
    triage model is shown — never the raw per-SKU markup, never the document.
    """
    stripped = (markup or "").strip()
    soup = BeautifulSoup(f"<{_WRAP}>{stripped}</{_WRAP}>", "html5lib")
    root = soup.find(_WRAP)
    first = root.find(True) if root is not None else None
    if first is None:
        collapsed = _WS_RE.sub(" ", stripped).strip().casefold()
        return "text:" + _mask_digits(collapsed)[:240]
    return _skeleton(first)


def entity_fingerprint(markup: str) -> str:
    """A stable hash of an entity's structural signature — identical for the same widget shape."""
    return hashlib.sha256(normalized_signature(markup).encode("utf-8")).hexdigest()


# --- collecting the triage targets --------------------------------------------------------


def collect_triage_targets(body: str) -> dict[str, TriageTarget]:
    """Every protected-but-unnamed entity in ``body``, keyed by manifest identity (deduped).

    Re-runs the shared fence-and-mask extractor (so tier 2 and tier 1 can never disagree about
    what is load-bearing), keeps the entities whose ``kind`` is in :data:`TRIAGE_KINDS`, and
    fingerprints each by structural signature. Returns a ``{key: TriageTarget}`` map.
    """
    targets: dict[str, TriageTarget] = {}
    try:
        mask = fence_and_mask(body)
    except Exception:
        # If the body cannot even be masked, tier 1 already fails it closed; nothing to triage.
        return targets
    for markup in mask.tokens.values():
        entity = _classify_atomic_token(markup)
        if entity is None or entity.kind not in TRIAGE_KINDS:
            continue
        if entity.key in targets:
            continue
        targets[entity.key] = TriageTarget(
            key=entity.key,
            kind=entity.kind,
            fingerprint=entity_fingerprint(markup),
            signature=normalized_signature(markup),
        )
    return targets


def lost_triage_targets(original_body: str, candidate_body: str) -> list[TriageTarget]:
    """The triage targets present in ``original_body`` but **lost** in ``candidate_body``.

    These are exactly the protected-but-unnamed entities tier 1 flagged as a loss — the ones the
    Preservation Report needs explained. Order is stable (by manifest key) for deterministic runs.
    """
    original = collect_triage_targets(original_body)
    if not original:
        return []
    surviving = set(extract_manifest(candidate_body).entities.keys())
    lost = [t for key, t in original.items() if key not in surviving]
    return sorted(lost, key=lambda t: t.key)


# --- the model call I/O (pure) ------------------------------------------------------------


def build_triage_prompt(signature: str) -> str:
    """The user message for one triage call — the normalized signature only (research §5)."""
    return (
        "Classify this single protected page element. It is shown as a normalized structural "
        "signature (tag/class/attribute names only — no text, no values):\n\n"
        f"SIGNATURE: {signature}\n\n"
        "Respond with the JSON object described in the system message and nothing else."
    )


def _fail_closed(fingerprint: str, model: str) -> Tier2Classification:
    """The protective default when a model response cannot be trusted — the entity stays protected.

    This is the whole fail-closed posture: an unparseable or untrusted classification is treated
    as "we could not identify it", which is a *reason to protect*, never a reason to release.
    """
    return Tier2Classification(
        fingerprint=fingerprint,
        category="unidentified",
        label="an unrecognized element",
        merchant_explanation=(
            "pdpd found an element on your original page that its safety check could not identify, "
            "and the new description is missing it. It has been protected — publishing is blocked "
            "until the element is restored or you explicitly override this per product."
        ),
        repair_proposal=(
            "Restore the element from your original description (or paste your edits so it is "
            "kept). If you are certain it is no longer needed, you can override the block for "
            "this product."
        ),
        load_bearing=True,
        confident=False,
        model=model,
    )


def _coerce_sentence(value: object, fallback: str) -> str:
    text = str(value or "").strip()
    return text if text else fallback


def parse_classification(fingerprint: str, result: ModelResult) -> Tier2Classification:
    """Parse a gateway completion into a classification — **fail-closed on anything untrusted**.

    A response is trusted only if it is a single JSON object carrying the expected keys with
    sane types. The deterministic **stub** returns a digest string, not JSON, so it always lands
    here on the protective default — which is the correct behaviour, not a bug: with no real
    model wired (D-003), every unknown stays protected and merchant-English is the safe generic.
    A test may inject a gateway that returns real JSON to exercise the confident path.
    """
    text = (result.text or "").strip()
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        return _fail_closed(fingerprint, result.model)

    if not isinstance(parsed, dict):
        return _fail_closed(fingerprint, result.model)
    # A trusted classification must at least name what it is and say something about it.
    if not str(parsed.get("category", "")).strip() or not str(parsed.get("label", "")).strip():
        return _fail_closed(fingerprint, result.model)

    fallback = _fail_closed(fingerprint, result.model)
    return Tier2Classification(
        fingerprint=fingerprint,
        category=str(parsed["category"]).strip(),
        label=str(parsed["label"]).strip(),
        merchant_explanation=_coerce_sentence(
            parsed.get("explanation"), fallback.merchant_explanation
        ),
        repair_proposal=_coerce_sentence(parsed.get("repair"), fallback.repair_proposal),
        # Only ever pushes toward protection; a missing/False value still leaves the entity
        # protected because :func:`classification_to_finding` is unconditionally hard.
        load_bearing=bool(parsed.get("load_bearing", True)),
        confident=True,
        model=result.model,
    )


def classification_to_finding(classification: Tier2Classification) -> Finding:
    """A protection-only, always-*hard* annotation finding for one triaged entity.

    **This is where the veto invariant is made unrepresentable for tier 2:** the severity is a
    constant :data:`~pdpd.judge.report.HARD`, regardless of what the model said — a triaged entity
    is a protected entity. The finding carries the merchant-English explanation as its consequence
    and the repair proposal as its detail, grouped under a per-fingerprint cause so the same widget
    collapses to one row across a bulk run. Folded into a verdict only via ``apply_tier2`` (which
    can only add), it can protect more or annotate — never pass, never unprotect.
    """
    return Finding(
        kind="unknown",
        severity=HARD,
        detail=classification.repair_proposal,
        cause=f"triage:{classification.fingerprint[:8]}",
        consequence=classification.merchant_explanation,
        direction="lost",
    )
