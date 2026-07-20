"""Store-domain services (spec 01 §1-2).

The orchestration layer between the HTTP routers and the platform adapters for store-level
concerns: connecting a store (the identity gate, tenant creation, ingestion enqueue) and the
connection proof. Everything here speaks the normalized model and the ORM — never a platform's
object shape, which lives only behind an adapter (ADR 0001).
"""

from __future__ import annotations
