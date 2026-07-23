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
    "WriteAuthorizationRevoked",
    "WRITE_CONSENT_REQUIRED",
    "WRITE_AUTHORIZATION_REVOKED",
    "get_write_connection",
    "get_inactive_write_connection",
    "grant_write_connection",
    "revoke_write_connection",
]

#: Machine-readable reason codes the publish gate carries (D-023: the server ships a code, the
#: client authors the merchant sentence). ``required`` = write was never authorized; ``revoked`` =
#: it was authorized and is no longer valid. Two distinct, satisfiable states — never conflated.
WRITE_CONSENT_REQUIRED = "write_consent_required"
WRITE_AUTHORIZATION_REVOKED = "write_authorization_revoked"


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
    path raises it so the caller can present the write-consent prompt (spec 01 §8a). Carries a
    machine-readable ``reason_code`` the router surfaces verbatim in the payload — the merchant
    sentence is authored client-side (D-023), never here.
    """

    reason_code = WRITE_CONSENT_REQUIRED


class WriteAuthorizationRevoked(WriteConnectionRequired):
    """A publish was attempted after the write authorization was revoked or expired (issue #88).

    A subclass of :class:`WriteConnectionRequired` so every existing caller still catches it, but
    it carries its **own** reason code: this store *did* authorize writes and the authorization is
    no longer valid, which is a different sentence — and a different remedy — than "never
    authorized". The live page is untouched: the gate raises before any adapter call. Re-authorize
    to publish; the degrade is honest and satisfiable, never a dead end.
    """

    reason_code = WRITE_AUTHORIZATION_REVOKED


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
    """The store's **active** write connection (the second consent), if one is in force.

    Active only: a revoked or expired write row is deliberately not returned here, so the publish
    gate and the preflight both read a revoked authorization as "not authorized to write" — the
    honest state — and :func:`get_inactive_write_connection` is what distinguishes *why*.
    """
    return db.scalar(
        select(StoreConnection).where(
            StoreConnection.store_id == store_id,
            StoreConnection.scope == ConnectionScope.WRITE.value,
            StoreConnection.status == "active",
        )
    )


def get_inactive_write_connection(db: DbSession, store_id: uuid.UUID) -> StoreConnection | None:
    """A write row that exists but is **no longer active** (revoked / expired), if any.

    The single ``(store_id, scope)`` write row means this is the *same* row a re-grant would
    refresh in place. Its presence is what lets the gate tell "authorization was revoked" apart
    from "never authorized" (issue #88) — two states that must not degrade to the same sentence.
    """
    return db.scalar(
        select(StoreConnection).where(
            StoreConnection.store_id == store_id,
            StoreConnection.scope == ConnectionScope.WRITE.value,
            StoreConnection.status != "active",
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

    # The upsert keys on the *write row*, active or not — the ``(store_id, scope)`` unique
    # constraint permits exactly one, so a re-grant after a revoke must refresh that same row back
    # to ``active`` rather than insert a second one (this is the satisfiable half of the honest
    # revoke degrade: "re-authorize to publish"). ``created`` reports a genuinely first grant.
    existing = db.scalar(
        select(StoreConnection).where(
            StoreConnection.store_id == store_id,
            StoreConnection.scope == ConnectionScope.WRITE.value,
        )
    )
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


def revoke_write_connection(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    user_id: uuid.UUID,
) -> StoreConnection | None:
    """Withdraw the store's write authorization (issue #88). Returns the row, or ``None`` if none.

    A merchant can take back the write consent they granted — the second authorization is theirs
    to revoke, exactly as it was theirs to grant. This flips the active write row to ``revoked``
    (the append-only-elsewhere rule does not apply to a mutable connection's status) and audits it.
    After this, :func:`get_write_connection` reports no active write connection, so the next
    publish refuses with the honest *revoked* reason (:class:`WriteAuthorizationRevoked`) while the
    live page stays untouched. Idempotent: revoking an already-revoked (or never-granted) store is
    a no-op that returns the current state.

    The token reference is intentionally left in place: a re-grant refreshes it, and pdpd holds a
    reference — not the token — so a revoked row carries no usable secret regardless.
    """
    active = get_write_connection(db, store_id)
    if active is None:
        return get_inactive_write_connection(db, store_id)
    active.status = "revoked"
    db.flush()
    db.add(
        AuditLog(
            store_id=store_id,
            user_id=user_id,
            action="store.revoke_write",
            subject_type="store_connection",
            subject_id=str(active.id),
        )
    )
    db.flush()
    return active
