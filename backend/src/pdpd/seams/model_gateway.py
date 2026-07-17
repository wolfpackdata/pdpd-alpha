"""Model access seam (spec 02 §2, ADR 0006 / 0009).

Nothing outside this seam calls a model. v1.0.0's scaffold ships only a **deterministic
stub** — it makes no network calls of any kind. The real gateway (Claude on Azure AI
Foundry, Anthropic API fallback) satisfies the same :class:`ModelGateway` protocol so it
drops in as a config change.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class ModelResult:
    """A model completion plus the token accounting the real gateway will attribute."""

    text: str
    input_tokens: int
    output_tokens: int
    model: str
    metadata: dict[str, object] = field(default_factory=dict)


@runtime_checkable
class ModelGateway(Protocol):
    """The single interface every model call passes through."""

    def complete(self, prompt: str, *, system: str | None = None) -> ModelResult:
        """Return a completion for ``prompt`` (optionally guided by ``system``)."""
        ...


class StubModelGateway:
    """A deterministic, offline stand-in — identical input always yields identical output.

    Determinism is what makes it usable as a test fixture: no real model, no network, no
    flakiness. It exists so the seam is wired end to end before a real model is connected.
    """

    model_name = "stub-deterministic-v0"

    def complete(self, prompt: str, *, system: str | None = None) -> ModelResult:
        basis = f"{system or ''}\x00{prompt}"
        digest = hashlib.sha256(basis.encode("utf-8")).hexdigest()
        text = f"[stub:{digest[:16]}] {prompt.strip()[:200]}"
        # A stable pseudo token count so accounting code has something deterministic.
        return ModelResult(
            text=text,
            input_tokens=len(basis.split()),
            output_tokens=len(text.split()),
            model=self.model_name,
            metadata={"deterministic": True},
        )
