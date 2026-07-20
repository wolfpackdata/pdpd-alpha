"""AI-side helpers that assemble what reaches the model gateway (spec 05).

Nothing here calls a model — the single model seam is :mod:`pdpd.seams.model_gateway`. This
package is the grounding/assembly layer above it: today, the context-memory prompt assembly
(:mod:`pdpd.ai.prompt_assembly`) the editor consumes.
"""

from __future__ import annotations
