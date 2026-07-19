"""Serve the built SPA from FastAPI — one process per instance serves app + API.

The frontend (``frontend/``) builds to ``frontend/dist``; this module mounts that directory
so a running instance serves the React app alongside its ``/health`` and API routes. It is a
**present-but-unbuilt-safe** hook: when ``frontend/dist`` is absent (a backend-only checkout,
a fresh clone before ``npm run build``, the test suite), :func:`mount_spa` is a no-op and the
API keeps working. That keeps the factory diff to one line and the backend suite green
without a Node toolchain.

Route precedence: the SPA mounts at ``/`` **after** the API routers are included, so
``/health`` and ``/api/*`` match their own handlers first; everything else falls through to
the SPA, and unknown client-side paths get ``index.html`` (SPA deep-link fallback).
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles
from starlette.types import Scope


def spa_dist_dir() -> Path | None:
    """Resolve the built-SPA directory, or ``None`` if it is not present.

    ``PDPD_SPA_DIR`` overrides the location (per-process, like every other pdpd knob);
    otherwise it is ``frontend/dist`` at the repo root, resolved relative to this file. The
    directory only counts when it actually holds an ``index.html`` — a bare ``dist/`` from a
    half-finished build must not shadow the API with 404s.
    """
    override = os.environ.get("PDPD_SPA_DIR")
    if override:
        candidate = Path(override).expanduser().resolve()
    else:
        # this file: <repo>/backend/src/pdpd/app/spa.py → parents[4] == <repo>
        candidate = Path(__file__).resolve().parents[4] / "frontend" / "dist"
    return candidate if (candidate / "index.html").is_file() else None


class _SpaStaticFiles(StaticFiles):
    """StaticFiles that falls back to ``index.html`` for unmatched paths (SPA routing)."""

    async def get_response(self, path: str, scope: Scope):
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code == 404:
                return await super().get_response("index.html", scope)
            raise


def mount_spa(app: FastAPI) -> None:
    """Mount the built SPA at ``/`` when present; no-op when ``frontend/dist`` is absent.

    Must be called **after** the API routers are registered so their routes win.
    """
    dist = spa_dist_dir()
    if dist is None:
        return
    app.mount("/", _SpaStaticFiles(directory=str(dist), html=True), name="spa")
