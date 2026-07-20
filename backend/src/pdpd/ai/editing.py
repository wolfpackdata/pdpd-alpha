"""The editing agent's NL turn — mask → gateway → verified re-injection → candidate body.

One turn of the core loop (spec 01 §4, spec 02 §3, spec 05 §3): the merchant's natural-language
prompt plus the loaded page become a candidate WIP body, **sandboxed** — nothing here reaches a
store, and the model only ever sees the fenced-and-masked fragment.

The turn is a pipeline, and **every stage can fail the turn safely** (leaving the WIP for the
service layer to keep unchanged, spec 01 §4 failure mode):

1. **Mask** the loaded body (:mod:`pdpd.ai.fence_mask`) — load-bearing entities become tokens.
2. **Compose** the model prompt: the fenced fragment + the loaded stylesheet's defined classes +
   the ruled context precedence (assembled upstream by :mod:`pdpd.ai.prompt_assembly`).
3. **Call the model gateway** (the deterministic **stub** until go-live, D-003). A gateway error
   or timeout fails the turn — *model failure → the WIP is unchanged* (spec 01 §4).
4. **Re-inject and verify** (:func:`~pdpd.ai.fence_mask.verify_reinjection`): every token back
   exactly once, a valid tree. A lost/dup token or malformed tree fails the turn.
5. **The class-emission bound** (:func:`~pdpd.ai.fence_mask.check_class_emission`): generated
   markup uses only stylesheet-defined classes or inline styles (hard constraint #3). A violation
   fails the turn.

The module is **pure** over strings — no DB, no I/O of its own — so the whole pipeline is
unit-testable. Persistence (overwrite + undo) is the service layer's job
(:mod:`pdpd.stores.editing`).

## The stub edit strategy

The real editing model returns an edited fragment with the mask tokens preserved verbatim. The
gateway **stub** returns a deterministic digest, not HTML, so :func:`default_stub_edit_strategy`
stands in for the model's *fragment transform*: it preserves the masked fragment and every token
untouched and appends one deterministic, token-free, class-free marker paragraph — enough for the
pipeline to run end to end (mask → re-inject → verify → overwrite → undo) exactly as it will with
a real model, which is the stub's whole reason to exist. A test can inject any other strategy
(e.g. one that drops a token or emits a bad class) to exercise the failure paths.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass

from pdpd.ai.fence_mask import (
    Manifest,
    check_class_emission,
    fence_and_mask,
    verify_reinjection,
)
from pdpd.ai.prompt_assembly import AssembledPrompt
from pdpd.seams.model_gateway import ModelGateway, ModelResult

__all__ = [
    "EditStrategy",
    "TurnResult",
    "default_stub_edit_strategy",
    "compose_model_prompt",
    "run_turn",
    "APPLIED",
    "MODEL_FAILED",
    "REINJECTION_FAILED",
    "EMISSION_VIOLATION",
]

# Turn outcomes.
APPLIED = "applied"
MODEL_FAILED = "model_failed"
REINJECTION_FAILED = "reinjection_failed"
EMISSION_VIOLATION = "emission_violation"

#: A strategy maps ``(masked_fragment, model_result)`` → the edited masked fragment. The real
#: model *is* this transform; the stub uses :func:`default_stub_edit_strategy`.
EditStrategy = Callable[[str, ModelResult], str]

# How many defined classes to surface to the model (bounded prompt overhead, spec 05 §6).
_MAX_PROMPT_CLASSES = 400


@dataclass(frozen=True)
class TurnResult:
    """The outcome of one NL turn.

    ``status`` is one of the four constants above. On :data:`APPLIED`, ``new_body`` is the
    candidate WIP body (re-injected, verified, emission-checked) the service overwrites with.
    On any failure, ``new_body`` is ``None`` and ``reason`` explains it — the caller keeps the
    WIP unchanged and reports the failure plainly.
    """

    status: str
    new_body: str | None = None
    reason: str | None = None
    model_result: ModelResult | None = None
    manifest: Manifest | None = None
    masked: str | None = None

    @property
    def applied(self) -> bool:
        return self.status == APPLIED


def default_stub_edit_strategy(masked: str, result: ModelResult) -> str:
    """The stub's fragment transform: preserve the fragment + all tokens, append a marker.

    Deterministic (identical input → identical output), **token-free** (never echoes the prompt
    or a mask sentinel, so re-injection stays exact), and **class-free** (an inline style only,
    so the class-emission bound passes). The marker changes per turn — the masked fragment grows
    each turn, so the digest below differs — which is what makes overwrite/undo observable.
    """
    marker = hashlib.sha256((result.text or "").encode("utf-8")).hexdigest()[:12]
    return f'{masked}<p style="margin-top:1em">pdpd draft revision {marker}</p>'


def compose_model_prompt(
    assembled: AssembledPrompt, *, masked_fragment: str, defined_classes: set[str]
) -> str:
    """Compose the user message: the turn prompt + the fenced fragment + the usable classes.

    The masked fragment is fenced with an explicit preserve-tokens instruction (the tokens stand
    for load-bearing entities the model must not alter); the stylesheet's defined classes are the
    only ones generated markup may use (hard constraint #3, restated in-prompt — enforced in code
    regardless by :func:`~pdpd.ai.fence_mask.check_class_emission`).
    """
    classes = sorted(defined_classes)[:_MAX_PROMPT_CLASSES]
    classes_block = ", ".join(classes) if classes else "(none — use self-contained inline styles)"
    return (
        f"{assembled.prompt.strip()}\n\n"
        "Here is the current product description. The @@PDPD:n@@ tokens stand for load-bearing "
        "code (tracking pixels, review widgets, structured data, shortcodes). Preserve every "
        "token exactly, once each, unchanged — never delete, duplicate, or reword one.\n"
        "Style generated markup only with these stylesheet classes, or self-contained inline "
        f"styles: {classes_block}\n\n"
        "<<<FRAGMENT\n"
        f"{masked_fragment}\n"
        "FRAGMENT"
    )


def run_turn(
    *,
    body: str,
    assembled: AssembledPrompt,
    gateway: ModelGateway,
    defined_classes: set[str],
    edit_strategy: EditStrategy = default_stub_edit_strategy,
) -> TurnResult:
    """Run one NL turn over ``body`` and return a candidate WIP body or a safe failure.

    Never raises for an expected failure (a gateway error, a lost token, an emission violation) —
    each becomes a :class:`TurnResult` the caller reports while keeping the WIP unchanged.
    """
    mask = fence_and_mask(body)
    model_prompt = compose_model_prompt(
        assembled, masked_fragment=mask.masked, defined_classes=defined_classes
    )

    try:
        result = gateway.complete(model_prompt, system=assembled.system)
    except Exception as exc:  # a model failure/timeout — the WIP must be left unchanged
        return TurnResult(
            status=MODEL_FAILED,
            reason=f"the model did not respond ({exc.__class__.__name__})",
            masked=mask.masked,
            manifest=mask.manifest,
        )

    edited = edit_strategy(mask.masked, result)

    verification = verify_reinjection(edited, mask.tokens)
    if not verification.ok:
        return TurnResult(
            status=REINJECTION_FAILED,
            reason=verification.reason,
            model_result=result,
            masked=mask.masked,
            manifest=mask.manifest,
        )

    new_body = verification.reinjected or ""
    emission = check_class_emission(
        new_body, allowed_classes=defined_classes, original_classes=mask.original_classes
    )
    if not emission.ok:
        offenders = ", ".join(sorted(emission.violating_classes))
        return TurnResult(
            status=EMISSION_VIOLATION,
            reason=(f"generated markup uses classes the stylesheet does not define: {offenders}"),
            model_result=result,
            masked=mask.masked,
            manifest=mask.manifest,
        )

    return TurnResult(
        status=APPLIED,
        new_body=new_body,
        model_result=result,
        manifest=mask.manifest,
        masked=mask.masked,
    )
