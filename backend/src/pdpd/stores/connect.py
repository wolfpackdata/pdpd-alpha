"""Connecting a store — the front door (spec 01 §1, spec 08 §1).

The read-scope connection is pdpd's plagiarism gate: nothing works without one. This service
runs the flow the router exposes:

1. Drive the adapter's ``connect_read`` over the completed OAuth grant.
2. **Identity check:** the authenticating identity must be an email associated with the
   official store account. A grant that fails — an unaffiliated token — is **refused and never
   stored** (spec 08 §1): the token never reaches the secrets seam and no ``store_connection``
   row is written. The wizard records the reason and stays open (resumable).
3. **On success:** the store is created as a tenant (ADR 0002), the connecting user becomes
   its **admin** seat, the read token is stored *by reference* in the secrets seam
   (``token_ref``, never inlined), the ``store_connection`` row is written, an **ingestion job
   is enqueued** (a ``pending`` ``job`` row — unit 3 consumes it; we enqueue only), and the
   grant is audited.

Write authorization is deliberately **not** here: the second, explicit consent lives at first
publish (spec 01 §4 / §8), and the adapter already carries the ``connect_write`` seam.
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
from pdpd.db.models.connect import ConnectSession
from pdpd.db.models.identity import Store, StoreConnection, StoreUser, User
from pdpd.db.models.jobs import Job
from pdpd.entitlements import authority as entitlement_authority
from pdpd.entitlements import catalog as entitlements
from pdpd.seams.secrets import SecretStore
from pdpd.stores.proof import ConnectionProof, connection_proof


class ConnectionRefused(Exception):
    """The connection was refused and **not stored** (spec 08 §1).

    Raised for a failed identity check or a forbidden (theme-write) scope. Carries the
    resumable ``reason`` the wizard shows; the token never reached the secrets seam.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ConnectionResult:
    """A completed read connection: the tenant, its connection row, the enqueued ingest job,
    and the connection proof to show (spec 01 §1)."""

    store: Store
    connection: StoreConnection
    ingest_job: Job
    proof: ConnectionProof


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def token_ref_key(store_id: uuid.UUID, scope: ConnectionScope) -> str:
    """The secrets-seam key a connection's token is stored under (never the token in a row)."""
    return f"store/{store_id}/connection/{scope.value}/token"


def get_session(db: DbSession, user_id: uuid.UUID) -> ConnectSession | None:
    """The user's current in-flight connect wizard, if any (spec 01 §1 resumability)."""
    return db.scalar(select(ConnectSession).where(ConnectSession.user_id == user_id))


def _upsert_session(
    db: DbSession, user_id: uuid.UUID, platform: str, shop_domain: str | None
) -> ConnectSession:
    row = get_session(db, user_id)
    if row is None:
        row = ConnectSession(user_id=user_id, platform=platform, shop_domain=shop_domain)
        db.add(row)
    else:
        row.platform = platform
        row.shop_domain = shop_domain
    row.status = "pending"
    row.reason = None
    row.store_id = None
    row.updated_at = _now()
    db.flush()
    return row


def start_session(
    db: DbSession, user_id: uuid.UUID, platform: str, shop_domain: str | None
) -> ConnectSession:
    """Begin (or restart) a connect wizard for ``user_id`` — the ``pending`` step."""
    return _upsert_session(db, user_id, platform, shop_domain)


def record_oauth_denied(
    db: DbSession, user_id: uuid.UUID, platform: str, shop_domain: str | None, reason: str
) -> ConnectSession:
    """OAuth was denied → the wizard remains, reason shown, resumable (spec 01 §1)."""
    row = _upsert_session(db, user_id, platform, shop_domain)
    row.status = "oauth_denied"
    row.reason = reason
    row.updated_at = _now()
    db.flush()
    return row


def _fail_identity(db: DbSession, session_row: ConnectSession, reason: str) -> None:
    session_row.status = "identity_failed"
    session_row.reason = reason
    session_row.store_id = None
    session_row.updated_at = _now()
    db.flush()


def complete_read_connection(
    db: DbSession,
    secrets: SecretStore,
    *,
    user: User,
    adapter: PlatformAdapter,
    platform: str,
    oauth: OAuthGrant,
    shop_domain: str | None,
    store_name: str | None,
    public_base_url: str | None,
) -> ConnectionResult:
    """Run the read-scope connect flow end to end (spec 01 §1).

    On a refused identity check the token is **never stored** and no ``store_connection`` is
    written — :class:`ConnectionRefused` is raised and the wizard row records the reason. On
    success the tenant, the admin seat, the token reference, the connection row, the enqueued
    ingest job, and the audit entry are all written, and the wizard flips to ``connected``.
    """
    # 0. The account's store allowance (spec 01 §19: free is **1 store**). Checked before the
    # adapter runs and before anything is written, so a refused store leaves no half-made tenant —
    # the refusal is :class:`pdpd.entitlements.EntitlementDenied`, carrying the limit and the
    # remedy, and the router turns it into the coded 403.
    entitlement_authority.assert_store_allowed(db, account_id=user.account_id)

    session_row = _upsert_session(db, user.id, platform, shop_domain)

    # 1-2. Drive the adapter and enforce the identity gate. A failure here must leave no trace
    # of the token anywhere — we are strictly *before* any secrets-seam write.
    try:
        grant = adapter.connect_read(oauth)
    except IdentityCheckFailed as exc:
        reason = f"That sign-in isn't associated with this store account. {exc}"
        _fail_identity(db, session_row, reason)
        raise ConnectionRefused(reason) from exc
    except ForbiddenScopeError as exc:
        reason = f"Refused a scope pdpd never holds: {exc}"
        _fail_identity(db, session_row, reason)
        raise ConnectionRefused(reason) from exc

    # 3. Success. Create the tenant and the connecting user's admin seat.
    # A new store lands on **free**, stated rather than defaulted (spec 01 §19). The column has a
    # server default, but a store whose tier is only decided by the database is a store whose tier
    # is invisible in this function — and this is the one place a store is born.
    store = Store(
        account_id=user.account_id,
        platform=platform,
        name=store_name or shop_domain or f"{platform} store",
        public_base_url=public_base_url or shop_domain,
        tier=entitlements.FREE,
    )
    db.add(store)
    db.flush()

    db.add(StoreUser(store_id=store.id, user_id=user.id, role="admin"))

    # Store the token *by reference* — the row never carries the token itself (spec 08 §1).
    ref = token_ref_key(store.id, ConnectionScope.READ)
    secrets.set(ref, grant.token)

    connection = StoreConnection(
        store_id=store.id,
        scope=ConnectionScope.READ.value,
        platform_identity_email=grant.identity_email,
        token_ref=ref,
        granted_by=user.id,
        granted_at=_now(),
        status="active",
    )
    db.add(connection)
    db.flush()

    # Enqueue ingestion — a pending job row only; unit 3's worker consumes it (spec 01 §2).
    ingest_job = Job(
        store_id=store.id,
        kind="ingest",
        state="pending",
        payload={"reason": "store_connected", "connection_id": str(connection.id)},
    )
    db.add(ingest_job)

    # Audit the connection grant (spec 08 §4).
    db.add(
        AuditLog(
            store_id=store.id,
            user_id=user.id,
            action="store.connect",
            subject_type="store_connection",
            subject_id=str(connection.id),
        )
    )

    session_row.status = "connected"
    session_row.reason = None
    session_row.store_id = store.id
    session_row.updated_at = _now()
    db.flush()

    proof = connection_proof(adapter)
    return ConnectionResult(store=store, connection=connection, ingest_job=ingest_job, proof=proof)


__all__ = [
    "ConnectionRefused",
    "ConnectionResult",
    "token_ref_key",
    "get_session",
    "start_session",
    "record_oauth_denied",
    "complete_read_connection",
]
