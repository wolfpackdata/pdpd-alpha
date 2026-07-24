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
* :func:`require_capability` — the store's **tier** entitles the capability
  (:mod:`pdpd.entitlements`). 403 with a coded payload otherwise.
* :func:`count_seats` — seats on a store (the seat-band count).

Role and entitlement are different questions and are asked separately on purpose: *"is this person
allowed to do it"* is a seat, *"has this store bought it"* is a tier. A route that needs both holds
both dependencies, and neither one implies the other.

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
from pdpd.entitlements.authority import EntitlementDenied, assert_entitled
from pdpd.entitlements.catalog import CAPABILITIES
from pdpd.guardrails.limiter import FairUseLimiter, GuardrailTripped

SESSION_COOKIE = "pdpd_session"
CSRF_COOKIE = "pdpd_csrf"
CSRF_HEADER = "X-CSRF-Token"
SURFACE_HEADER = "X-PDPD-Surface"


# --- ambient instance objects (set on app.state by the factory) -------------------------
def get_auth_config(request: Request) -> AuthConfig:
    return request.app.state.auth_config


def get_lockout(request: Request) -> LockoutTracker:
    return request.app.state.lockout


def get_guardrails(request: Request) -> FairUseLimiter:
    return request.app.state.guardrails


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


# --- tier-scoped authorization (the entitlement gate) -----------------------------------
def entitlement_error(denied: EntitlementDenied) -> HTTPException:
    """Turn a refusal from the authority into the HTTP shape, unchanged.

    403, and the authority's **codes** as the detail — never a sentence (D-023). The client owns the
    words a merchant reads; the server owns the fact, the numbers, and the remedies that satisfy it.
    """
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=denied.payload())


def require_capability(capability: str):
    """Build a dependency that admits a request only if the path's store is entitled.

    Every gated route holds one of these, and **no route decides for itself**: the rule is
    :func:`pdpd.entitlements.authority.assert_entitled`, here as everywhere. A client-side check is
    a rendering decision — this is the one that stops a hand-rolled request, which is the only kind
    that matters.
    """
    if capability not in CAPABILITIES:  # a typo'd gate must fail at import, not deny a merchant
        raise ValueError(f"unknown capability: {capability!r}")

    def _dependency(
        store_id: uuid.UUID,
        _membership: StoreUser = Depends(require_membership),
        db: DbSession = Depends(get_db),
    ) -> str:
        try:
            assert_entitled(db, store_id=store_id, capability=capability)
        except EntitlementDenied as exc:
            raise entitlement_error(exc) from exc
        return capability

    return _dependency


# --- anti-abuse guardrails (the fair-use backstop) --------------------------------------
def guardrail_error(tripped: GuardrailTripped) -> HTTPException:
    """Turn a tripped guardrail into the HTTP shape — **429**, codes only, with ``Retry-After``.

    429 (not 403): the action is not forbidden, it was paused because it arrived too fast,
    and the honest signal for *"slow down and come back"* is Too Many Requests plus a
    ``Retry-After`` header. The detail is the guardrail's coded payload (D-023) — no sentence and no
    money field a client could mistake for the merchant's own spend cap.
    """
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=tripped.payload(),
        headers={"Retry-After": str(tripped.retry_after_seconds)},
    )


def require_fair_use(action: str):
    """Build a dependency that pauses ``action`` when it arrives at abuse-level volume.

    The guardrail is **not** entitlement and **not** a spend cap: every plan holds it, free and
    paid alike (spec 06 §5), sized so no honest human reaches it. The key it counts against is set
    by the rule's scope — per **user** (one abusive seat, paused alone) or per **store** — so the
    dependency reads both the path's ``store_id`` and the authenticated caller and lets the
    configured rule decide which one keys the count.

    **Membership is proven before the counter moves** (issue #95). The counter is keyed by the
    path's ``store_id``, so a dependency that counted before authorization let a *non-member*
    inflate a **victim** store's counter to the pause threshold — a cross-tenant effect on the one
    invariant this project treats as sacred (the store is the tenant boundary). Depending on
    :func:`require_membership` here makes the 403 for a non-member fire *before* ``check`` records
    anything, so the only requests that can ever move a store's counter are ones allowed to reach
    that store. FastAPI caches the sub-dependency, so a route that also holds ``require_membership``
    on its handler resolves it exactly once. The ordering is a property of this dependency, so it
    holds for **every** route that guards an action — not one the call sites must remember.
    """

    def _dependency(
        store_id: uuid.UUID,
        request: Request,
        ctx: AuthContext = Depends(current_session),
        _membership: StoreUser = Depends(require_membership),
        guardrails: FairUseLimiter = Depends(get_guardrails),
    ) -> None:
        rule = guardrails.config_rule(action)
        if rule is None:
            return
        key = f"{store_id}:{ctx.user.id}" if rule.scope == "user" else str(store_id)
        try:
            guardrails.check(action, key)
        except GuardrailTripped as exc:
            raise guardrail_error(exc) from exc

    return _dependency
