"""Group rules, the cached relevance verdict, needs-review queue, and the add-on (ADR 0003, #99).

M8 unit 4 (spec 01 §16.6–16.7). Four tables, each the durable half of one decision:

* :class:`SourceGroupRule` — the **platform-neutral dynamic rule pdpd owns** (ADR 0003 decision 1).
  A predicate (brand / tag / title-contains / URL-contains / product type / identifier) plus its
  source, re-evaluated against the platform's own filter API by a per-platform resolver. pdpd stores
  the *rule*, never a frozen membership list — a growing catalog re-resolves and a newly-matching
  product **auto-inherits** the source, so membership is a query, not a snapshot.

* :class:`RelevanceVerdict` — the **cached verdict** of ADR 0003's heuristics-first cascade, keyed
  on ``(source content_hash, product content_hash)``. That key is the whole of "a growing catalog
  never re-judges an unchanged pair" guarantee: the content addresses are stable while the content
  is, so a second pass over the same pair is a cache hit and **zero** model calls.

* :class:`RelevanceReview` — the **needs-review queue**. An *uncertain* stage-2 verdict is flagged
  here, never silently skipped ([Q7](../pre-planning/summaries/02-external-source-context.md)). One
  open row per ``(source, pdp)``; a resolution records who and when.

* :class:`StoreAddonSubscription` — the **per-store add-on subscription** that gates the whole
  external-source feature (spec 01 §16, planning 05). One row per store; the placeholder price
  ($10/store/mo, bundled in tier 3) lives in config, never on this row, never rendered as decided.

Nothing here renders to a merchant verbatim (D-023): ``predicate_kind`` / ``decided_by`` /
``outcome`` / ``reason_code`` / ``status`` are machine codes the client maps to copy.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk

#: The platform-neutral predicate set pdpd owns (ADR 0003, mirrors ``PredicateKind`` in the
#: normalized model — the enum is named once in the DB and once in the transport value objects,
#: kept in step by :data:`pdpd.sources.group_rule.PREDICATE_KINDS`).
GROUP_PREDICATE_KIND = sa.Enum(
    "brand",
    "tag",
    "title_contains",
    "url_contains",
    "product_type",
    "identifier",
    name="group_predicate_kind",
)

#: What decided a relevance verdict — the cascade stage's provenance (never merchant copy).
RELEVANCE_DECIDED_BY = sa.Enum(
    "identifier",  # stage 0: normalized MPN/UPC/GTIN/SKU match short-circuited to accept
    "lexical",  # stage 1: cheap lexical overlap resolved it
    "model",  # stage 2: the model tier (stub) was consulted for the ambiguous middle
    name="relevance_decided_by",
)

#: A relevance verdict's outcome.
RELEVANCE_OUTCOME = sa.Enum("accept", "reject", "uncertain", name="relevance_outcome")

#: A needs-review queue row's lifecycle.
RELEVANCE_REVIEW_STATUS = sa.Enum("open", "resolved", name="relevance_review_status")

#: An add-on subscription's lifecycle.
ADDON_STATUS = sa.Enum("active", "cancelled", name="store_addon_status")


class SourceGroupRule(Base):
    """A platform-neutral dynamic group rule pdpd owns (ADR 0003 decision 1)."""

    __tablename__ = "source_group_rule"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("external_source.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: The predicate kind (``brand`` / ``tag`` / …) and the value it matches against.
    predicate_kind: Mapped[str] = mapped_column(GROUP_PREDICATE_KIND, nullable=False)
    predicate_value: Mapped[str] = mapped_column(sa.Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.true())
    #: When the rule was last re-resolved against the platform filter API — provenance for the
    #: webhook-kept-fresh seam, never a source of truth about membership (which is always a query).
    last_resolved_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))
    created_by: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("user.id"), nullable=False)
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        # One group rule per source: a source defines one group. Re-defining re-places it.
        sa.UniqueConstraint("store_id", "source_id", name="uq_source_group_rule_store_source"),
    )


class RelevanceVerdict(Base):
    """The cached heuristics-first relevance verdict, keyed on the content-address pair (ADR 0003).

    See the module docstring for the cache-key rationale.
    """

    __tablename__ = "relevance_verdict"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    #: The source's content address (``external_source.content_hash``) — the left half of the key.
    source_content_hash: Mapped[str] = mapped_column(sa.Text, nullable=False)
    #: The product's content address — a stable hash of the product's relevance-bearing fields, the
    #: right half of the key. A product whose content is unchanged hashes identically, so the pair
    #: is a cache hit and re-judges nothing.
    product_content_hash: Mapped[str] = mapped_column(sa.Text, nullable=False)
    #: The cascade stage that decided it: 0 identifier, 1 lexical, 2 model.
    stage: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    decided_by: Mapped[str] = mapped_column(RELEVANCE_DECIDED_BY, nullable=False)
    outcome: Mapped[str] = mapped_column(RELEVANCE_OUTCOME, nullable=False)
    #: The computed features the verdict rode on (identifier overlap, lexical score, …) — machine
    #: data, recorded so a review can show *why* without re-deriving, and never merchant copy.
    features: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        # THE CACHE KEY. A pair judged once is never judged again while its content is unchanged.
        sa.UniqueConstraint(
            "store_id",
            "source_content_hash",
            "product_content_hash",
            name="uq_relevance_verdict_pair",
        ),
    )


class RelevanceReview(Base):
    """One open (or resolved) needs-review item — an uncertain verdict never silently dropped."""

    __tablename__ = "relevance_review"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("external_source.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pdp_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("pdp.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_content_hash: Mapped[str] = mapped_column(sa.Text, nullable=False)
    product_content_hash: Mapped[str] = mapped_column(sa.Text, nullable=False)
    status: Mapped[str] = mapped_column(
        RELEVANCE_REVIEW_STATUS, nullable=False, server_default=sa.text("'open'")
    )
    #: Why this pair needs a human — the machine code (e.g. ``model_uncertain``), never a sentence.
    reason_code: Mapped[str] = mapped_column(sa.Text, nullable=False)
    features: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"))
    resolved_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))
    #: The human's verdict when resolved (``accept`` / ``reject``) — null while open.
    resolution: Mapped[str | None] = mapped_column(RELEVANCE_OUTCOME)
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        # One review item per (source, pdp): a repeat uncertain verdict updates the open row rather
        # than piling duplicates onto the queue.
        sa.UniqueConstraint(
            "store_id", "source_id", "pdp_id", name="uq_relevance_review_source_pdp"
        ),
    )


class StoreAddonSubscription(Base):
    """A per-store add-on subscription (spec 01 §16, planning 05). One row per store.

    Gates the external-source feature. The placeholder price ($10/store/mo, bundled in tier 3) is
    **config Ry sets** (:mod:`pdpd.billing.addon_config`) — never a column here, never rendered as
    decided. A store whose effective tier bundles the add-on needs no row at all; this row is the
    explicit subscription for stores that are not on a bundling tier.
    """

    __tablename__ = "store_addon_subscription"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, unique=True
    )
    #: Which add-on this subscribes to (``external_sources``). A short machine handle.
    addon: Mapped[str] = mapped_column(sa.Text, nullable=False)
    status: Mapped[str] = mapped_column(
        ADDON_STATUS, nullable=False, server_default=sa.text("'active'")
    )
    started_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"))
    started_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = created_at()


__all__ = [
    "GROUP_PREDICATE_KIND",
    "RELEVANCE_DECIDED_BY",
    "RELEVANCE_OUTCOME",
    "RELEVANCE_REVIEW_STATUS",
    "ADDON_STATUS",
    "SourceGroupRule",
    "RelevanceVerdict",
    "RelevanceReview",
    "StoreAddonSubscription",
]
