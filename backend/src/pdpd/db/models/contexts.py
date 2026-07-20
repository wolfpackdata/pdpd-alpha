"""Store context-memory models (spec 03 §8, spec 01 §17, summary 04).

The two context-memory layers, the CLAUDE.md-style standing instructions pdpd's AI reads in
so a merchant never restates them per prompt:

* **``store_context``** — the **admin** store-level layer, one row per store (``store_id``
  unique). Admin-only edit (with all AI settings, summary 04 §5). Injected into *every* AI
  surface. ``updated_by`` records the admin who last wrote it.
* **``store_user_context``** — the **user** store-user-level layer, one row per
  ``(store_id, user_id)``. Any user edits their own only; it is injected into that user's
  chat/editing sessions only, and persists per user + store. A non-blank row drives the
  session reminder (spec 01 §17).

Both fields are a single free-text blob capped at **2,000 characters** to bound prompt
overhead (summary 04 §4). The cap is enforced twice — at the API and, as the last line of
defense, by the column ``CHECK`` here (``char_length(text) <= 2000``). **Admin wins on
conflict** is not a schema fact: it lives in the prompt-assembly order + instruction
(:mod:`pdpd.ai.prompt_assembly`), never here.
"""

from __future__ import annotations

import datetime as dt
import uuid

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from pdpd.db.base import Base
from pdpd.db.models._common import created_at, uuid_pk

#: The context-memory character cap (summary 04 §4) — enforced at the API and the column.
CONTEXT_CHAR_CAP = 2000


class StoreContext(Base):
    """The admin store-level context — one per store, injected into every AI surface.

    Admin-only edit (summary 04 §5); the ``store_id`` unique constraint makes it exactly one
    row per store (a re-save upserts). The column ``CHECK`` is the last-line cap enforcement.
    """

    __tablename__ = "store_context"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, unique=True
    )
    text: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default=sa.text("''"))
    # The admin who last wrote this layer (authorship; never a completion marker).
    updated_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("user.id"))
    updated_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.CheckConstraint(f"char_length(text) <= {CONTEXT_CHAR_CAP}", name="ck_store_context_cap"),
    )


class StoreUserContext(Base):
    """The store-user-level context — one per ``(store_id, user_id)``, the user's own layer.

    Any user edits their own only (self-only by construction: there is no cross-user write
    path). Injected into that user's chat/editing sessions only; persists per user + store.
    A non-blank row drives the session reminder (spec 01 §17).
    """

    __tablename__ = "store_user_context"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("store.id"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("user.id"), nullable=False, index=True)
    text: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default=sa.text("''"))
    updated_at: Mapped[dt.datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    created_at: Mapped[dt.datetime] = created_at()

    __table_args__ = (
        sa.UniqueConstraint("store_id", "user_id", name="uq_store_user_context_store_user"),
        sa.CheckConstraint(
            f"char_length(text) <= {CONTEXT_CHAR_CAP}", name="ck_store_user_context_cap"
        ),
    )
