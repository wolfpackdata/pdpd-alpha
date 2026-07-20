"""The unknown-entity triage cache — one model call per widget, not per SKU (spec 05 §6).

A thin store over :class:`~pdpd.db.models.usage.EntityTriage`: look up a cached tier-2
classification by ``(store_id, fingerprint)``, and write one on a miss. The cache is what makes
tier-2 triage economically viable — *"the same widget across 40,000 SKUs costs exactly one call"*
(research §5). Store-scoped (ADR 0002): one merchant's classification of a widget never leaks into
another's.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.usage import EntityTriage
from pdpd.judge.tier2 import Tier2Classification

__all__ = ["get_cached_classification", "cache_classification"]


def get_cached_classification(
    db: DbSession, *, store_id: uuid.UUID, fingerprint: str
) -> Tier2Classification | None:
    """The cached classification for ``fingerprint`` in this store, or ``None`` on a miss."""
    row = db.scalar(
        select(EntityTriage).where(
            EntityTriage.store_id == store_id,
            EntityTriage.fingerprint == fingerprint,
        )
    )
    if row is None:
        return None
    return Tier2Classification.from_payload(fingerprint, row.classification)


def cache_classification(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    signature: str,
    classification: Tier2Classification,
) -> EntityTriage:
    """Persist a fresh classification so the next occurrence of this fingerprint is a cache hit."""
    row = EntityTriage(
        store_id=store_id,
        fingerprint=classification.fingerprint,
        signature=signature,
        classification=classification.to_payload(),
        model=classification.model,
    )
    db.add(row)
    db.flush()
    return row
