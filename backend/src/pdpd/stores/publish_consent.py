"""The write-consent flow — the second, explicit authorization at first publish (D-013).

§8a requires a *second* consent before pdpd ever writes to a live store: the read connection
is the plagiarism gate (mandatory at connect); the **write** connection is granted only when
the user first attempts a publish on a paid tier (spec 01 §8a, spec 08 §1). M7 owns the full
free/paid tier boundary — this module is the minimal write-consent seam publish needs today.

The contract (spec 04 §1 ``connect_write``, spec 08 §1-2):

* **Same store-email identity.** The write grant must authenticate as the *same* identity the
  read connection did — a different email is refused, never stored.
* **Write surfaces only, never theme-write.** The adapter interface already refuses a
  theme-write scope structurally (:func:`~pdpd.adapters.interface._reject_theme_write`); a
  forbidden scope surfaces here as a refusal.
* **Stored by reference.** The write token lands in the secrets seam under its own key; the
  ``store_connection`` row (``scope='write'``) never inlines it (spec 08 §1).

Idempotent per store: the ``(store_id, scope)`` unique constraint means one write row — a
re-grant refreshes the token reference and identity in place.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.errors import ForbiddenScopeError, IdentityCheckFailed
from pdpd.adapters.interface import PlatformAdapter
from pdpd.adapters.normalized import ConnectionScope, OAuthGrant
from pdpd.db.models.audit import AuditLog
from pdpd.db.models.identity import StoreConnection, User
from pdpd.seams.secrets import SecretStore
from pdpd.stores.connect import token_ref_key

__all__ = [
    "WriteConsentRefused",
    "WriteConnectionRequired",
    "get_write_connection",
    "grant_write_connection",
]


class WriteConsentRefused(Exception):
    """The write consent was refused and **not stored** (spec 08 §1).

    Raised for a failed identity check, an identity that differs from the read connection's, or
    a forbidden (theme-write) scope. Carries the human-readable ``reason``; the token never
    reached the secrets seam and no ``store_connection`` row was written.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class WriteConnectionRequired(Exception):
    """A publish was attempted before write consent was granted (the D-013 gate).

    Not an error the user did wrong — the *your-write-consent-is-needed* moment. The publish
    path raises it so the caller can present the write-consent prompt (spec 01 §8a).
    """


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def get_read_connection(db: DbSession, store_id: uuid.UUID) -> StoreConnection | None:
    """The store's mandatory read connection (the plagiarism gate), if present."""
    return db.scalar(
        select(StoreConnection).where(
            StoreConnection.store_id == store_id,
            StoreConnection.scope == ConnectionScope.READ.value,
        )
    )


def get_write_connection(db: DbSession, store_id: uuid.UUID) -> StoreConnection | None:
    """The store's write connection (the second consent), if one has been granted."""
    return db.scalar(
        select(StoreConnection).where(
            StoreConnection.store_id == store_id,
            StoreConnection.scope == ConnectionScope.WRITE.value,
            StoreConnection.status == "active",
        )
    )


@dataclass(frozen=True)
class WriteConnectionResult:
    """A completed write connection: the row and whether it was newly created."""

    connection: StoreConnection
    created: bool


def grant_write_connection(
    db: DbSession,
    secrets: SecretStore,
    *,
    store_id: uuid.UUID,
    user: User,
    adapter: PlatformAdapter,
    consenting_email: str,
    granted_scopes: tuple[str, ...],
) -> WriteConnectionResult:
    """Run the write-scope consent flow (D-013; spec 01 §8a, spec 08 §1-2).

    Requires an existing read connection (the write consent is the *second* consent). Drives
    ``connect_write``, enforces the **same store-email identity** as the read connection, refuses
    a theme-write scope, and on success stores the token by reference and upserts the
    ``store_connection`` (``scope='write'``) row — never inlining the token. A refusal raises
    :class:`WriteConsentRefused` and writes nothing.
    """
    read = get_read_connection(db, store_id)
    if read is None:
        # The read connection is the plagiarism gate — write consent cannot precede it.
        raise WriteConsentRefused(
            "This store has no read connection yet; connect it before authorizing writes."
        )

    oauth = OAuthGrant(
        scope=ConnectionScope.WRITE,
        consenting_email=consenting_email,
        granted_scopes=granted_scopes,
    )
    try:
        grant = adapter.connect_write(oauth)
    except IdentityCheckFailed as exc:
        raise WriteConsentRefused(
            f"That sign-in isn't associated with this store account. {exc}"
        ) from exc
    except ForbiddenScopeError as exc:
        raise WriteConsentRefused(f"Refused a scope pdpd never holds: {exc}") from exc

    # Same store-email identity as the read connection (spec 08 §1: both must authenticate as an
    # email associated with the official store account — and it must be the *same* one).
    if grant.identity_email.lower() != read.platform_identity_email.lower():
        raise WriteConsentRefused(
            "Write authorization must use the same store account identity as the read "
            f"connection ({read.platform_identity_email})."
        )

    ref = token_ref_key(store_id, ConnectionScope.WRITE)
    secrets.set(ref, grant.token)

    existing = get_write_connection(db, store_id)
    created = existing is None
    if existing is None:
        connection = StoreConnection(
            store_id=store_id,
            scope=ConnectionScope.WRITE.value,
            platform_identity_email=grant.identity_email,
            token_ref=ref,
            granted_by=user.id,
            granted_at=_now(),
            status="active",
        )
        db.add(connection)
    else:  # re-grant: refresh identity + token reference in place (one row per scope)
        existing.platform_identity_email = grant.identity_email
        existing.token_ref = ref
        existing.granted_by = user.id
        existing.granted_at = _now()
        existing.status = "active"
        connection = existing
    db.flush()

    db.add(
        AuditLog(
            store_id=store_id,
            user_id=user.id,
            action="store.connect_write",
            subject_type="store_connection",
            subject_id=str(connection.id),
        )
    )
    db.flush()
    return WriteConnectionResult(connection=connection, created=created)
