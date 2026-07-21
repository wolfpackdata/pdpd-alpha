"""FastAPI dependencies for auth and store-scoped authorization (spec 06 §1/§2, spec 08 §6).

The chain, smallest to largest:

* :func:`get_db` — a request-scoped ORM session bound to the instance engine.
* :func:`current_session` — the authenticated user + session (reads the cookie, rolls the
  window). 401 if absent/invalid.
* :func:`require_csrf` — the CSRF gate for mutating routes (double-checked token).
* :func:`require_membership` — the caller holds a ``store_user`` seat on the path's store.
  403 for a non-member.
* :func:`require_admin` — that seat's role is ``admin``. 403 for a ``regular`` member.
* :func:`require_metrics_visibility` — admin, or a ``regular`` member an admin has granted
  metrics access (R7 Q25). 403 otherwise — the server-side half of the admin-by-default split.
* :func:`count_seats` — seats on a store (the seat-band count).

The store-scoped guards read ``store_id`` from the path, so the tenant boundary is enforced by
construction: no route reaches store data without one of these having run.
"""

from __future__ import annotations

import hmac
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from pdpd.auth.config import AuthConfig
from pdpd.auth.lockout import LockoutTracker
from pdpd.auth.oidc import OidcProvider
from pdpd.auth.sessions import load_valid_session
from pdpd.db.models.identity import StoreUser, User
from pdpd.db.models.session import Session as SessionRow

SESSION_COOKIE = "pdpd_session"
CSRF_COOKIE = "pdpd_csrf"
CSRF_HEADER = "X-CSRF-Token"
SURFACE_HEADER = "X-PDPD-Surface"


# --- ambient instance objects (set on app.state by the factory) -------------------------
def get_auth_config(request: Request) -> AuthConfig:
    return request.app.state.auth_config


def get_lockout(request: Request) -> LockoutTracker:
    return request.app.state.lockout


def get_oidc_provider(request: Request) -> OidcProvider:
    return request.app.state.oidc


def get_db(request: Request) -> Iterator[DbSession]:
    """Open one ORM session for the request; commit on success, roll back on error, always close."""
    maker = getattr(request.app.state, "sessionmaker", None)
    if maker is None:  # constructed without an engine — auth is unavailable
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="database not connected"
        )
    db = maker()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@dataclass
class AuthContext:
    """The resolved caller: the user and the live session row backing this request."""

    user: User
    session: SessionRow


def current_session(
    request: Request,
    db: DbSession = Depends(get_db),
    auth_config: AuthConfig = Depends(get_auth_config),
) -> AuthContext:
    """The authenticated caller, or 401. Rolls the session's 30-day window forward on success."""
    token = request.cookies.get(SESSION_COOKIE)
    row = load_valid_session(db, token or "", auth_config=auth_config)
    if row is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="not authenticated")
    user = db.get(User, row.user_id)
    if user is None:  # a session whose user vanished is not a valid session
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="not authenticated")
    return AuthContext(user=user, session=row)


def require_csrf(
    request: Request,
    ctx: AuthContext = Depends(current_session),
) -> AuthContext:
    """Enforce the per-session CSRF token on a mutating route. 403 on mismatch/absence."""
    sent = request.headers.get(CSRF_HEADER, "")
    if not sent or not hmac.compare_digest(sent, ctx.session.csrf_token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="missing or invalid CSRF token"
        )
    return ctx


def desktop_only(request: Request) -> None:
    """Reject a mobile-surface caller (signup is desktop-only, spec 06 §1/§2).

    The surface is declared by the ``X-PDPD-Surface`` header (``desktop`` | ``mobile``),
    defaulting to desktop. The mobile PWA-lite sets it to ``mobile``; the guard is server-side
    so absence-of-UI is never the only control.
    """
    surface = request.headers.get(SURFACE_HEADER, "desktop").strip().lower()
    if surface == "mobile":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="signup is available on desktop only"
        )


# --- store-scoped authorization ---------------------------------------------------------
def load_membership(db: DbSession, user_id: uuid.UUID, store_id: uuid.UUID) -> StoreUser | None:
    """The caller's seat on ``store_id`` (``store_user`` row), or ``None`` if not a member."""
    return db.scalar(
        select(StoreUser).where(StoreUser.store_id == store_id, StoreUser.user_id == user_id)
    )


def count_seats(db: DbSession, store_id: uuid.UUID) -> int:
    """The number of seats on ``store_id`` — the seat-band count (spec 03 §1)."""
    return int(
        db.scalar(select(func.count()).select_from(StoreUser).where(StoreUser.store_id == store_id))
        or 0
    )


def require_membership(
    store_id: uuid.UUID,
    ctx: AuthContext = Depends(current_session),
    db: DbSession = Depends(get_db),
) -> StoreUser:
    """The caller's seat on the path's ``store_id``, or 403. The store-scoping gate."""
    membership = load_membership(db, ctx.user.id, store_id)
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="not a member of this store"
        )
    return membership


def require_admin(
    membership: StoreUser = Depends(require_membership),
) -> StoreUser:
    """The caller is an ``admin`` on the path's store, or 403 (a ``regular`` member is rejected)."""
    if membership.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin role required")
    return membership


def require_metrics_visibility(
    membership: StoreUser = Depends(require_membership),
) -> StoreUser:
    """The caller may see this store's metrics/ROI, or 403 (spec 08 §6, R7 Q25).

    Metrics are an **admin surface by default**: an ``admin`` always passes. A ``regular`` member
    passes only when an admin has explicitly granted them access (``store_user.metrics_visibility``
    — default false). The gate is **server-side** so a hidden UI is never the only control: a
    regular member without the grant gets a 403 from the API itself.
    """
    if membership.role == "admin" or membership.metrics_visibility:
        return membership
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="metrics access not granted")
