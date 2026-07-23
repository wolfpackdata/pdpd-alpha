"""Source → PDP field bindings (spec 01 §16.3, ADR 0003 decision 2, issue #97).

One row per **confirmed** binding: a fact from an external source (a source ``source_key`` — a
manufacturer part number, a fitment/inclusions field, a spec) related to a **writable** pdpd field
(description, bullets, SEO description, tags, media — **never the title**). The user confirms each
binding one or two at a time; a proposal is not a binding until confirmed, so a row here is always a
deliberate act — there is no bulk auto-bind.

The two invariants this table carries (guarded in :mod:`pdpd.sources.binding`, not just documented):

* ``pdp_field`` is drawn from the **writable** set — a row can never target ``title_readonly`` (hard
  constraint 2: pdpd never writes the title).
* pdpd binds only to a **user-mapped** field — the confirm path refuses a target with no
  :class:`~pdpd.db.models.catalog.FieldMapping`, so a binding can never write a field the user did
  not map.

``(store_id, source_id, source_key)`` is unique: one source fact binds to one target.
Nothing here renders to a merchant (D-023): ``source_key``/``pdp_field``/``rationale_code`` are
machine handles the client maps to copy.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk


class SourceFieldBinding(Base):
    """A confirmed relation from one source fact to one writable, user-mapped PDP field."""

    __tablename__ = "source_field_binding"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("external_source.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: The key of the fact within the source's normalized extract (a ``fields`` or ``identifiers``
    #: key), e.g. ``"mpn"``, ``"fitment"``, ``"in_the_box"``.
    source_key: Mapped[str] = mapped_column(sa.Text, nullable=False)
    #: The writable PDP field this fact feeds — never ``title_readonly`` (guarded on confirm).
    pdp_field: Mapped[str] = mapped_column(sa.Text, nullable=False)
    #: Why the AI proposed relating them — a machine code (D-023), not merchant copy.
    rationale_code: Mapped[str | None] = mapped_column(sa.Text)
    #: Who confirmed the binding (authorship of the confirmation; not a completion marker).
    confirmed_by: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("user.id"), nullable=False)
    confirmed_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.UniqueConstraint(
            "store_id", "source_id", "source_key", name="uq_source_binding_store_source_key"
        ),
    )


class BindingAskCache(Base):
    """One cached model-tier answer to a binding "ask" (issue #97, ADR 0003's cascade discipline).

    The proposal path escalates to the model tier only for the **ambiguous middle** — facts the
    deterministic heuristic did not recognize — and caches the answer on a fingerprint of the
    source's content address plus the exact question asked. Re-opening or refreshing the proposals
    screen therefore costs **no** model call, mirroring ``entity_triage`` for tier-2 triage: the
    cache is what keeps a model tier economically viable rather than a per-page-refresh spend.

    Store-scoped (ADR 0002): one merchant's cached answer never serves another's store.
    ``answer`` is the raw reply text, kept so a cache hit is interpreted by exactly the same parser
    a live reply is — a cached answer can never be trusted more than a fresh one.
    """

    __tablename__ = "binding_ask_cache"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    #: sha256 of ``(source content_hash, the exact prompt)`` — the question's identity.
    fingerprint: Mapped[str] = mapped_column(sa.Text, nullable=False)
    #: The exact prompt sent (fact keys + allowed fields — never the source's own values).
    prompt: Mapped[str] = mapped_column(sa.Text, nullable=False)
    #: The model's raw reply text, re-parsed on every hit (never a pre-trusted verdict).
    answer: Mapped[str] = mapped_column(sa.Text, nullable=False)
    #: Which model produced it (the stub until go-live) — provenance, not a claim of quality.
    model: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.UniqueConstraint("store_id", "fingerprint", name="uq_binding_ask_store_fingerprint"),
    )


__all__ = ["BindingAskCache", "SourceFieldBinding"]
