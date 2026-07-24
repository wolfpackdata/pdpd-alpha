"""The mobile surface scope — a **named, server-side allowlist** on the session route group.

ADR 0005 rules the mobile view a *viewer-and-revert* surface: "view everything, revert
anything, edit nothing." Spec 06 §2 requires that posture be enforced **server-side as a scope
on the session route group — not by UI absence**. This module is that scope.

The mechanism generalizes the ``X-PDPD-Surface`` guard the desktop-only routes already carried
(``desktop_only`` in :mod:`pdpd.auth.dependencies`, which refused *specific* routes to a mobile
caller). That shape is **default-allow**: a route is open to mobile unless it opts out. The whole
of ADR 0005 is the opposite — a phone may reach *exactly* an enumerated set and nothing else — so
the scope here is **default-deny**: a mobile-surface request is refused unless the route it
resolves to is a member of :data:`MOBILE_SCOPE`.

The enumerated set (the "named scope"):

* session login — **returning login only**: no signup and no connect exist on the mobile surface,
* the store switcher (list stores),
* metrics read (the reporting viewer; the admin-visibility split still gates the read itself),
* team settings, including the admin writes,
* version browse/read (the PDP file-browser and version history — reads only),
* jobs + activity read (background jobs and the activity log — a debugging/security requirement),
* notifications read + mark-read,
* **revert** — one PDP or a whole bulk run — the sole live-touching action a phone carries.

Everything else — the editor, the omnibox/NL turn, publish (other than revert), bulk
creation/start, sources, mappings, media, connect, signup, tier changes, billing — is refused by
:func:`enforce_mobile_scope` **before the route runs**, so a refused request writes no rows.

The refusal is a coded payload (D-023): ``{"reason": "mobile_scope_forbidden", ...}``. No
merchant sentence crosses the wire; the mobile client authors the copy from the code.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Match

from pdpd.auth.dependencies import SURFACE_HEADER

__all__ = [
    "SURFACE_HEADER",
    "MOBILE",
    "DESKTOP",
    "MOBILE_SCOPE_FORBIDDEN",
    "MOBILE_SCOPE",
    "canonical_path",
    "route_is_mobile_allowed",
    "enforce_mobile_scope",
]

#: The two declared surfaces. A request with no header, or any other value, is treated as
#: ``desktop`` — the scope only ever *narrows* what a request that declares itself mobile may do,
#: it never widens anything, so an unknown surface can never gain access by omission.
DESKTOP = "desktop"
MOBILE = "mobile"

#: The machine-readable refusal code (D-023). The mobile client renders the sentence a person
#: sees ("this isn't available on the phone — do it on desktop"); the server only states the fact.
MOBILE_SCOPE_FORBIDDEN = "mobile_scope_forbidden"


def canonical_path(path_format: str) -> str:
    """Collapse every ``{param}`` to ``{}`` so the allowlist is immune to parameter-name drift.

    A route registered as ``/stores/{store_id}/bulk-runs/{run_id}`` and one registered as
    ``/stores/{store_id}/bulk-runs/{bulk_run_id}`` are, for scoping purposes, the same shape; the
    parameter names are the router author's choice, not part of the surface contract. Comparing on
    the canonical form means renaming a path parameter can never silently open or close the scope.
    """
    return re.sub(r"\{[^}]+\}", "{}", path_format)


def _scope(*entries: tuple[str, str]) -> frozenset[tuple[str, str]]:
    """Build the allowlist as ``(METHOD, canonical-path)`` pairs from readable ``(method, path)``.

    Every entry is normalized to upper-case method + canonical path so lookups are exact.
    """
    return frozenset((method.upper(), canonical_path(path)) for method, path in entries)


#: **The mobile scope.** Every pair is one endpoint a mobile-surface session may reach; a request
#: whose resolved route + method is not in this set is refused server-side. This is the single
#: authoritative definition — the later public API (spec 06 §6, E1) carves its documented subset
#: out of exactly this named group rather than re-deriving it.
MOBILE_SCOPE: frozenset[tuple[str, str]] = _scope(
    # --- instance identity (which instance am I on) ---
    ("GET", "/health"),
    # --- session: returning login only (no signup, no connect on the mobile surface) ---
    ("POST", "/auth/login"),
    ("POST", "/auth/logout"),
    ("GET", "/auth/session"),
    ("GET", "/auth/oidc/google/start"),
    ("GET", "/auth/oidc/google/callback"),
    # --- the store switcher ---
    ("GET", "/account/stores"),
    # --- team settings (admin writes; the route's own require_admin still applies) ---
    ("GET", "/stores/{store_id}/team"),
    ("POST", "/stores/{store_id}/team"),
    ("POST", "/stores/{store_id}/team/{user_id}/role"),
    ("POST", "/stores/{store_id}/team/{user_id}/metrics-visibility"),
    # --- metrics read (reporting viewer; require_metrics_visibility still gates the read) ---
    ("GET", "/stores/{store_id}/metrics"),
    ("GET", "/stores/{store_id}/pdps/{pdp_id}/metrics"),
    # --- version browse / read (the PDP file-browser + version history) — reads only ---
    ("GET", "/stores/{store_id}/changed-products"),
    ("GET", "/stores/{store_id}/changed-products/{pdp_id}"),
    ("GET", "/stores/{store_id}/pdps/{pdp_id}/versions"),
    ("GET", "/stores/{store_id}/pdps/{pdp_id}/versions/live-at"),
    ("GET", "/stores/{store_id}/pdps/{pdp_id}/versions/diff"),
    ("GET", "/stores/{store_id}/pdps/{pdp_id}/versions/{version_id}"),
    ("GET", "/stores/{store_id}/bulk-runs/{bulk_run_id}/versions"),
    ("GET", "/stores/{store_id}/pdps/{pdp_id}/tags"),
    # --- jobs + activity read (the same endpoints back the desktop jobs view) ---
    ("GET", "/stores/{store_id}/jobs"),
    ("GET", "/stores/{store_id}/activity"),
    # --- bulk-run reads = the activity view watching a run (never a bulk write) ---
    ("GET", "/stores/{store_id}/bulk/autosave"),
    ("GET", "/stores/{store_id}/bulk/saved-actions"),
    ("GET", "/stores/{store_id}/bulk-runs/{run_id}"),
    ("GET", "/stores/{store_id}/bulk-runs/{run_id}/evidence-candidates"),
    ("GET", "/stores/{store_id}/bulk-runs/{run_id}/report"),
    ("GET", "/stores/{store_id}/bulk-runs/{run_id}/buckets"),
    ("GET", "/stores/{store_id}/bulk-runs/{run_id}/review"),
    ("GET", "/stores/{store_id}/bulk-runs/{run_id}/forecast"),
    ("GET", "/stores/{store_id}/bulk-runs/{run_id}/reconciliation"),
    ("GET", "/stores/{store_id}/bulk-runs/{run_id}/sample"),
    # --- notifications read + mark-read ---
    ("GET", "/stores/{store_id}/notifications"),
    ("POST", "/stores/{store_id}/notifications/{notification_id}/read"),
    # --- revert: the sole mobile write (single PDP + whole bulk run) ---
    ("POST", "/stores/{store_id}/pdps/{pdp_id}/revert"),
    ("POST", "/stores/{store_id}/bulk-runs/{bulk_run_id}/revert"),
    ("GET", "/stores/{store_id}/bulk-runs/{bulk_run_id}/revert"),
)


def _flatten_routes(routes: list) -> list:
    """The real, leaf ``APIRoute`` objects — descending through FastAPI's ``_IncludedRouter``.

    Starlette 1.3 / FastAPI 0.139 do not flatten an ``include_router`` into the app's route list:
    each inclusion appears as an ``_IncludedRouter`` wrapper whose ``original_router`` holds the
    real routes (and which itself exposes no ``path_format``). Resolving the scope means reaching
    those leaves, so this recurses into every wrapper and returns the concrete routes — the ones
    that carry ``path_format`` and match a request the way the dispatcher will.
    """
    leaves: list = []
    for route in routes:
        original = getattr(route, "original_router", None)
        if original is not None:
            leaves.extend(_flatten_routes(original.routes))
        elif hasattr(route, "path_format"):
            leaves.append(route)
    return leaves


def _leaf_routes(request: Request) -> list:
    """The app's flattened leaf routes, memoized on ``app.state`` (the route table is static)."""
    state = request.app.state
    cached = getattr(state, "_mobile_scope_leaf_routes", None)
    if cached is None:
        cached = _flatten_routes(request.app.router.routes)
        state._mobile_scope_leaf_routes = cached
    return cached


def route_is_mobile_allowed(request: Request) -> bool | None:
    """Report whether the mobile scope admits the route(s) this request resolves to.

    Returns ``True`` (a matching route is in the named scope — admit), ``False`` (the request
    matches one or more routes and **none** are in scope — refuse), or ``None`` (no route matches
    at all — let the normal 404/405 happen; the scope refuses *routes*, not typos).

    The decision is made over the full set of routes that match this concrete method+path rather
    than a single dispatch pick, so it is independent of the optimized router's internal ordering:
    a request is admitted iff some in-scope route accepts it. No concrete request in this app
    straddles an in-scope and out-of-scope route, so "some match is in scope" and "the dispatched
    route is in scope" coincide — and the guard test pins exactly that.
    """
    method = request.method.upper()
    matched = False
    for route in _leaf_routes(request):
        try:
            match, _child = route.matches(request.scope)
        except Exception:  # a route that cannot match an HTTP scope — skip it
            continue
        if match != Match.FULL:
            continue
        matched = True
        if (method, canonical_path(route.path_format)) in MOBILE_SCOPE:
            return True
    return False if matched else None


async def enforce_mobile_scope(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Middleware: refuse a mobile-surface request to any route outside :data:`MOBILE_SCOPE`.

    Desktop requests (the default, and anything that does not declare itself mobile) pass through
    untouched — the scope only narrows the mobile surface, so no desktop behaviour changes. A
    refused mobile request is answered here, **before routing dispatches the endpoint**, so it can
    write no rows and touch no adapter: the negative space is a property of the server, never of a
    hidden button.
    """
    surface = request.headers.get(SURFACE_HEADER, DESKTOP).strip().lower()
    if surface == MOBILE and route_is_mobile_allowed(request) is False:
        return JSONResponse(
            status_code=403,
            content={"detail": {"reason": MOBILE_SCOPE_FORBIDDEN, "surface": MOBILE}},
        )
    return await call_next(request)
