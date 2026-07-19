"""Server-side session lifecycle (spec 06 §1, spec 08 §1).

The cookie carries an opaque token (:func:`new_token`); the DB row stores only its SHA-256
hash (:func:`hash_token`). :func:`create_session` mints a row and returns the raw token to set
as the cookie; :func:`load_valid_session` looks a token up, rejects revoked/expired rows, and
**slides the 30-day window forward** (rolling lifetime); :func:`revoke_session` is logout.

Tokens are high-entropy (:func:`secrets.token_urlsafe`) and compared by hash, so a database
read never yields a usable session and the lookup is not vulnerable to token guessing.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import secrets
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.auth.config import AuthConfig
from pdpd.db.models.session import Session as SessionRow

_TOKEN_BYTES = 32


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def new_token() -> str:
    """A fresh, high-entropy, URL-safe session token (the raw cookie value)."""
    return secrets.token_urlsafe(_TOKEN_BYTES)


def new_csrf_token() -> str:
    """A fresh CSRF token, bound to one session."""
    return secrets.token_urlsafe(_TOKEN_BYTES)


def hash_token(token: str) -> str:
    """The SHA-256 hex the ``session`` row stores for ``token`` — never the token itself."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class IssuedSession:
    """A freshly created session: the row plus the raw token to hand to the cookie."""

    row: SessionRow
    token: str


def create_session(
    db: DbSession,
    *,
    user_id: uuid.UUID,
    auth_config: AuthConfig,
    scope: str = "desktop",
) -> IssuedSession:
    """Mint a new session row for ``user_id`` and return it with its raw token."""
    token = new_token()
    now = _utcnow()
    row = SessionRow(
        user_id=user_id,
        token_hash=hash_token(token),
        csrf_token=new_csrf_token(),
        scope=scope,
        last_used_at=now,
        expires_at=now + dt.timedelta(days=auth_config.session_lifetime_days),
    )
    db.add(row)
    db.flush()
    return IssuedSession(row=row, token=token)


def load_valid_session(
    db: DbSession,
    token: str,
    *,
    auth_config: AuthConfig,
) -> SessionRow | None:
    """Return the valid session for ``token`` (rolling its window forward), else ``None``.

    A row is valid iff it is unrevoked and unexpired. On a hit the 30-day horizon is slid to
    ``now + lifetime`` and ``last_used_at`` is stamped — the "rolling" in *rolling lifetime*.
    """
    if not token:
        return None
    row = db.scalar(select(SessionRow).where(SessionRow.token_hash == hash_token(token)))
    if row is None:
        return None
    now = _utcnow()
    if row.revoked_at is not None:
        return None
    if _as_utc(row.expires_at) <= now:
        return None
    row.last_used_at = now
    row.expires_at = now + dt.timedelta(days=auth_config.session_lifetime_days)
    db.flush()
    return row


def revoke_session(db: DbSession, row: SessionRow) -> None:
    """Mark a session revoked (logout). Idempotent."""
    if row.revoked_at is None:
        row.revoked_at = _utcnow()
        db.flush()


def _as_utc(value: dt.datetime) -> dt.datetime:
    """Coerce a possibly-naive timestamp to aware UTC for safe comparison."""
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.UTC)
    return value
