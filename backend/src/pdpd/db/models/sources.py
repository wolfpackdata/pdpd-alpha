"""External-source ingest record (spec 01 §16, ADR 0004, issue #96).

One row per successfully-ingested external source — a spreadsheet, an attested product URL, or a
born-digital PDF that passed the usability gate. It is the durable, **content-addressed**
(ADR 0002 discipline) normalized record every later step reads: the field-binding UI (§16.3), the
flesh-out loop (§16.4), and — keyed on ``content_hash`` — ADR 0003's relevance cache.

Shape:

* ``store_id`` scopes it to the tenant (the store is the tenant boundary).
* ``content_hash`` is the sha256 of the source's canonical bytes; ``(store_id, content_hash)`` is
  unique so a re-ingest of identical content dedups instead of piling up duplicate rows.
* ``payload`` (JSONB) holds the normalized extract — ``fields``, ``rows``, ``identifiers``, ``text``
  — as produced by the parser behind the one ingest interface.
* ``status`` is ``ingested`` (usable) or ``needs_review`` (recorded but usability unestablished);
  a *rejected* or *refused* source is **not** stored — it never became a source.
* The **attestation** columns record the legal consent this ingest required (ADR 0004): the exact
  version the user accepted and who accepted it. They are never null on a stored row — no source
  comes to rest without an attestation.

Nothing here renders to a merchant verbatim (D-023): ``reason_code``/``extractor``/``status`` are
machine codes the client maps to copy.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk


class ExternalSource(Base):
    """A normalized, attested external source ingested for a store (ADR 0004)."""

    __tablename__ = "external_source"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    #: ``spreadsheet`` | ``url`` | ``pdf`` (the SourceKind enum value).
    kind: Mapped[str] = mapped_column(sa.Text, nullable=False)
    #: The filename or the exact attested URL — the human-facing provenance handle.
    origin: Mapped[str] = mapped_column(sa.Text, nullable=False)
    #: sha256 of the source's canonical bytes — content-addressed (ADR 0002).
    content_hash: Mapped[str] = mapped_column(sa.Text, nullable=False)
    #: Which parser path produced the extract (``csv``/``xlsx``/``jsonld``/``dom``/``pdfplumber``…).
    extractor: Mapped[str] = mapped_column(sa.Text, nullable=False)
    #: ``ingested`` (usable) or ``needs_review`` (recorded, usability unestablished).
    status: Mapped[str] = mapped_column(sa.Text, nullable=False)
    #: The normalized extract: ``{fields, rows, identifiers, text, warnings}``.
    payload: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    #: Whether the user marked this source the **manufacturer** (spec 01 §16.1, issue #97) — the
    #: source the flesh-out loop trusts. Default false: a source is never the manufacturer until
    #: the user says so. The flag is **store-scoped and unconstrained**: a source row has no PDP or
    #: product relation, and nothing here (or in ``mark_manufacturer``) restricts a store to one
    #: manufacturer source — marking one does not unmark another. Any per-PDP "the manufacturer"
    #: semantics belong to a later unit that actually relates a source to a product.
    is_manufacturer: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.false()
    )

    # --- the legal consent this ingest required (ADR 0004) — never null on a stored row ------
    #: The attestation version the user accepted (placeholder-* until counsel finalizes, #8).
    attestation_version: Mapped[str] = mapped_column(sa.Text, nullable=False)
    #: The user who accepted the attestation (authorship of the consent, not a completion marker).
    attested_by: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("user.id"), nullable=False)
    attested_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        # A re-ingest of byte-identical content for the same store dedups on this key.
        sa.UniqueConstraint("store_id", "content_hash", name="uq_external_source_store_hash"),
    )


__all__ = ["ExternalSource"]
