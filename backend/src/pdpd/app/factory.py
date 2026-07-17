"""The FastAPI application factory, wired to a resolved instance config.

No auth, no schema, no UI yet — this unit is the scaffold. The factory takes an already
brought-up instance's config/engine/seams and exposes the health surface. The frontend
lands in a later unit.
"""

from __future__ import annotations

from fastapi import FastAPI
from sqlalchemy import Engine

from pdpd.config import InstanceConfig
from pdpd.seams import Seams, build_seams

from .health import router as health_router


def create_app(
    config: InstanceConfig,
    *,
    engine: Engine | None = None,
    seams: Seams | None = None,
) -> FastAPI:
    """Build the FastAPI app for one instance.

    ``engine`` is optional so the app can be constructed for inspection without a running
    cluster; ``/health`` reports the database as disconnected in that case.
    """
    app = FastAPI(
        title="pdpd",
        version="0.0.0",
        summary="pdpd backend — application scaffold (data-dir + port seam)",
    )
    app.state.config = config
    app.state.engine = engine
    app.state.seams = seams if seams is not None else build_seams(config)

    app.include_router(health_router)
    return app
