"""The health endpoint — pdpd's 'which instance is this?' surface (spec 07 §3).

It reports the resolved instance identity (data dir + ports) and whether the instance's own
database answers. This is the surface every UI page will echo so a human never confuses the
test instance with production.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import text

router = APIRouter()


@router.get("/health")
def health(request: Request) -> dict[str, object]:
    config = request.app.state.config
    engine = request.app.state.engine

    database_ok = False
    detail: str | None = None
    if engine is not None:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            database_ok = True
        except Exception as exc:  # report, don't crash the health probe
            detail = str(exc)

    seams = request.app.state.seams
    return {
        "status": "ok" if (engine is None or database_ok) else "degraded",
        "instance": config.identity(),
        "database": {"connected": database_ok, "detail": detail},
        "seams": {
            "blobs": type(seams.blobs).__name__ if seams else None,
            "model": type(seams.model).__name__ if seams else None,
            "secrets": type(seams.secrets).__name__ if seams else None,
        },
    }
