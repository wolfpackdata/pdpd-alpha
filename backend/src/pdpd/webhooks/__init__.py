"""Inbound platform webhooks (spec 06 §4, spec 01 §2).

Catalog-change webhooks keep the identifier index fresh incrementally. This package is the
receipt skeleton: verify the delivery's signature at the adapter seam, record it once
(idempotent, replay-safe), and enqueue a coalesced refresh ingest job. The actual index update
is the ingest worker's job — a webhook only says *something changed, go re-read*.
"""

from __future__ import annotations
