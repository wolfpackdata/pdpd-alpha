"""The binding-ask cache — one model call per *unseen* question (issue #97).

A thin store over :class:`~pdpd.db.models.binding.BindingAskCache`, satisfying
:class:`~pdpd.sources.binding.AskCache` (the protocol the pure proposal code depends on).
It exists for the same reason the tier-2 triage cache does (``pdpd.stores.triage_cache``): a model
tier is only affordable if a repeated question is free. Fetching the proposals screen twice for the
same source asks the model **once**.

Store-scoped (ADR 0002). The cached value is the model's **raw reply text**, re-parsed on every hit
by the same parser a live reply goes through — a cached answer is never trusted more than a fresh
one.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.binding import BindingAskCache as BindingAskCacheRow

__all__ = ["DbBindingAskCache"]


class DbBindingAskCache:
    """The Postgres-backed binding-ask cache for one store."""

    def __init__(self, db: DbSession, store_id: uuid.UUID) -> None:
        self._db = db
        self._store_id = store_id

    def get(self, fingerprint: str) -> str | None:
        """The cached reply text for this question in this store, or ``None`` on a miss."""
        row = self._db.scalar(
            select(BindingAskCacheRow).where(
                BindingAskCacheRow.store_id == self._store_id,
                BindingAskCacheRow.fingerprint == fingerprint,
            )
        )
        return None if row is None else row.answer

    def put(self, fingerprint: str, *, prompt: str, answer: str, model: str) -> None:
        """Record a fresh reply so the next identical question costs nothing.

        Idempotent on ``(store, fingerprint)``: a re-ask that raced another request refreshes the
        stored reply rather than violating the unique key.
        """
        row = self._db.scalar(
            select(BindingAskCacheRow).where(
                BindingAskCacheRow.store_id == self._store_id,
                BindingAskCacheRow.fingerprint == fingerprint,
            )
        )
        if row is None:
            row = BindingAskCacheRow(
                store_id=self._store_id,
                fingerprint=fingerprint,
                prompt=prompt,
                answer=answer,
                model=model,
            )
            self._db.add(row)
        else:
            row.prompt = prompt
            row.answer = answer
            row.model = model
        self._db.flush()
