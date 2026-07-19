"""Account / session endpoints (spec 06 §1/§2).

signup (desktop-only), login, logout, current-session, and the Google OIDC start/callback.
Passwords are argon2-hashed and **never logged**; sessions are server-side (Postgres) with an
http-only cookie and CSRF protection on mutating routes.
"""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.app.cookies import clear_auth_cookies, set_auth_cookies
from pdpd.auth.config import AuthConfig
from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    desktop_only,
    get_auth_config,
    get_db,
    get_lockout,
    get_oidc_provider,
    require_csrf,
)
from pdpd.auth.lockout import LockoutTracker
from pdpd.auth.oidc import OidcProvider
from pdpd.auth.passwords import hash_password, verify_password
from pdpd.auth.sessions import create_session, revoke_session
from pdpd.db.models.identity import Account, User

router = APIRouter(prefix="/auth", tags=["auth"])

OIDC_STATE_COOKIE = "pdpd_oidc_state"


# --- schemas ----------------------------------------------------------------------------
class SignupRequest(BaseModel):
    email: EmailStr
    password: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class SessionInfo(BaseModel):
    user_id: str
    email: str
    scope: str
    csrf_token: str


class OidcStart(BaseModel):
    authorization_url: str
    state: str


# --- helpers ----------------------------------------------------------------------------
def _session_info(ctx: AuthContext) -> SessionInfo:
    return SessionInfo(
        user_id=str(ctx.user.id),
        email=ctx.user.email,
        scope=ctx.session.scope,
        csrf_token=ctx.session.csrf_token,
    )


def _callback_redirect_uri(request: Request) -> str:
    return str(request.url_for("oidc_google_callback"))


# --- endpoints --------------------------------------------------------------------------
@router.post("/signup", response_model=SessionInfo, status_code=status.HTTP_201_CREATED)
def signup(
    payload: SignupRequest,
    request: Request,
    response: Response,
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
    auth_config: AuthConfig = Depends(get_auth_config),
) -> SessionInfo:
    """Create an account + user (argon2), then log in. Desktop surface only."""
    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="email already registered")

    account = Account()
    db.add(account)
    db.flush()
    user = User(
        account_id=account.id,
        email=payload.email,
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    db.flush()

    issued = create_session(db, user_id=user.id, auth_config=auth_config)
    set_auth_cookies(request, response, issued, auth_config)
    return SessionInfo(
        user_id=str(user.id),
        email=user.email,
        scope=issued.row.scope,
        csrf_token=issued.row.csrf_token,
    )


@router.post("/login", response_model=SessionInfo)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: DbSession = Depends(get_db),
    auth_config: AuthConfig = Depends(get_auth_config),
    lockout: LockoutTracker = Depends(get_lockout),
) -> SessionInfo:
    """Email+password login. Minimal lockout guards repeated failures (spec 06 §5)."""
    if lockout.is_locked(payload.email):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="too many failed attempts — try again shortly",
        )

    user = db.scalar(select(User).where(User.email == payload.email))
    if (
        user is None
        or user.password_hash is None
        or not verify_password(user.password_hash, payload.password)
    ):
        lockout.record_failure(payload.email)
        # Generic message — never reveal whether the email exists (no enumeration).
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid email or password"
        )

    lockout.reset(payload.email)
    issued = create_session(db, user_id=user.id, auth_config=auth_config)
    set_auth_cookies(request, response, issued, auth_config)
    return SessionInfo(
        user_id=str(user.id),
        email=user.email,
        scope=issued.row.scope,
        csrf_token=issued.row.csrf_token,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    ctx: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> Response:
    """Revoke the current session and clear the cookies. CSRF-protected."""
    revoke_session(db, ctx.session)
    clear_auth_cookies(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/session", response_model=SessionInfo)
def current(ctx: AuthContext = Depends(current_session)) -> SessionInfo:
    """The current session — who am I, my scope, and my CSRF token."""
    return _session_info(ctx)


@router.get("/oidc/google/start", response_model=OidcStart)
def oidc_google_start(
    request: Request,
    response: Response,
    provider: OidcProvider = Depends(get_oidc_provider),
    auth_config: AuthConfig = Depends(get_auth_config),
) -> OidcStart:
    """Begin the Google OIDC flow: mint anti-forgery ``state`` and return the authorize URL."""
    from pdpd.auth.config import resolve_cookie_secure

    state = secrets.token_urlsafe(24)
    redirect_uri = _callback_redirect_uri(request)
    url = provider.authorization_url(state=state, redirect_uri=redirect_uri)
    secure = resolve_cookie_secure(auth_config, request.app.state.config.host)
    response.set_cookie(
        OIDC_STATE_COOKIE,
        state,
        max_age=600,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    return OidcStart(authorization_url=url, state=state)


@router.get("/oidc/google/callback", response_model=SessionInfo, name="oidc_google_callback")
def oidc_google_callback(
    request: Request,
    response: Response,
    code: str,
    state: str,
    provider: OidcProvider = Depends(get_oidc_provider),
    db: DbSession = Depends(get_db),
    auth_config: AuthConfig = Depends(get_auth_config),
) -> SessionInfo:
    """Complete the Google OIDC flow: validate state, exchange the code, find-or-create, log in."""
    expected = request.cookies.get(OIDC_STATE_COOKIE)
    if not expected or not secrets.compare_digest(expected, state):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid OIDC state")

    identity = provider.exchange_code(code=code, redirect_uri=_callback_redirect_uri(request))

    user = db.scalar(select(User).where(User.google_oidc_subject == identity.subject))
    if user is None:
        # Link to an existing email if one exists; otherwise register a fresh account.
        user = db.scalar(select(User).where(User.email == identity.email))
        if user is not None:
            user.google_oidc_subject = identity.subject
        else:
            account = Account()
            db.add(account)
            db.flush()
            user = User(
                account_id=account.id,
                email=identity.email,
                google_oidc_subject=identity.subject,
            )
            db.add(user)
        db.flush()

    issued = create_session(db, user_id=user.id, auth_config=auth_config)
    set_auth_cookies(request, response, issued, auth_config)
    response.delete_cookie(OIDC_STATE_COOKIE, path="/")
    return SessionInfo(
        user_id=str(user.id),
        email=user.email,
        scope=issued.row.scope,
        csrf_token=issued.row.csrf_token,
    )
