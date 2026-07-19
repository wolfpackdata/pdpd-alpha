"""Session/CSRF cookie helpers (spec 06 §1, spec 08 §1).

The session cookie is **http-only** (JS can never read the session token) and ``Secure`` in
any non-loopback deployment; the CSRF cookie is deliberately readable so the SPA can echo it
back in the ``X-CSRF-Token`` header (the double-submit half of the CSRF defense). Both are
``SameSite=Lax`` and scoped to ``/``.
"""

from __future__ import annotations

from fastapi import Request, Response

from pdpd.auth.config import AuthConfig, resolve_cookie_secure
from pdpd.auth.dependencies import CSRF_COOKIE, SESSION_COOKIE
from pdpd.auth.sessions import IssuedSession


def set_auth_cookies(
    request: Request,
    response: Response,
    issued: IssuedSession,
    auth_config: AuthConfig,
) -> None:
    """Set the http-only session cookie and the readable CSRF cookie for a new session."""
    host = request.app.state.config.host
    secure = resolve_cookie_secure(auth_config, host)
    max_age = auth_config.session_lifetime_days * 24 * 60 * 60
    response.set_cookie(
        SESSION_COOKIE,
        issued.token,
        max_age=max_age,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE,
        issued.row.csrf_token,
        max_age=max_age,
        httponly=False,  # the SPA must read this to echo it in the CSRF header
        secure=secure,
        samesite="lax",
        path="/",
    )


def clear_auth_cookies(response: Response) -> None:
    """Delete both auth cookies (logout)."""
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
