"""The FastAPI application factory, wired to a resolved instance config.

The factory takes an already brought-up instance's config/engine/seams and mounts the
surfaces that exist so far: the health probe (spec 07 §3) and the M0 auth/account/store-team
routes (spec 06 §1). The catalog, editor, and the rest land in later units. The frontend is
served by a separate unit.
"""

from __future__ import annotations

from fastapi import FastAPI
from sqlalchemy import Engine

from pdpd.auth.config import load_auth_config
from pdpd.auth.lockout import LockoutTracker
from pdpd.auth.oidc import build_oidc_provider
from pdpd.auth.surface import enforce_mobile_scope
from pdpd.billing.rebate_config import load_billing_ladders
from pdpd.config import InstanceConfig
from pdpd.db.session import build_sessionmaker
from pdpd.guardrails.config import load_guardrail_config
from pdpd.guardrails.limiter import FairUseLimiter
from pdpd.seams import Seams, build_seams
from pdpd.sources.config import load_usability_thresholds

from .health import router as health_router
from .routers.account import router as account_router
from .routers.auth import router as auth_router
from .routers.billing import router as billing_router
from .routers.binding import router as binding_router
from .routers.bulk import router as bulk_router
from .routers.catalog import router as catalog_router
from .routers.connect import router as connect_router
from .routers.context import router as context_router
from .routers.editor import router as editor_router
from .routers.free_publish import router as free_publish_router
from .routers.group_rules import router as group_rules_router
from .routers.jobs import router as jobs_router
from .routers.mappings import router as mappings_router
from .routers.media import router as media_router
from .routers.metrics import router as metrics_router
from .routers.omnibox import router as omnibox_router
from .routers.publish import router as publish_router
from .routers.revert import router as revert_router
from .routers.sources import router as sources_router
from .routers.stores import router as stores_router
from .routers.tiers import router as tiers_router
from .routers.versions import router as versions_router
from .routers.watch import router as watch_router
from .routers.webhooks import router as webhooks_router
from .spa import mount_spa


def create_app(
    config: InstanceConfig,
    *,
    engine: Engine | None = None,
    seams: Seams | None = None,
) -> FastAPI:
    """Build the FastAPI app for one instance.

    ``engine`` is optional so the app can be constructed for inspection without a running
    cluster; ``/health`` reports the database as disconnected in that case and the auth routes
    return 503 (no session store to read).
    """
    app = FastAPI(
        title="pdpd",
        version="0.0.0",
        summary="pdpd backend — application scaffold (data-dir + port seam)",
    )
    resolved_seams = seams if seams is not None else build_seams(config)
    app.state.config = config
    app.state.engine = engine
    app.state.seams = resolved_seams

    # Auth wiring — the Ry-editable guardrail config, the in-memory lockout, the OIDC provider
    # seam (stub until real Google creds land), and the ORM session factory for this engine.
    app.state.auth_config = load_auth_config(config)
    app.state.lockout = LockoutTracker(app.state.auth_config)
    app.state.oidc = build_oidc_provider(config, resolved_seams.secrets)
    app.state.sessionmaker = build_sessionmaker(engine) if engine is not None else None

    # The Ry-editable rebate + pre-buy-bundle ladders (spec 01 §15). Empty by default: no rebate
    # program and no bundle deeper than the ruled 25% floor until Ry writes real numbers, so no
    # placeholder rate is ever rendered as a decided one (D-023, issue #89).
    app.state.billing_ladders = load_billing_ladders(config)

    # The Ry-editable anti-abuse guardrails (spec 01 §19, spec 06 §5). Thresholds are code defaults
    # sized so no honest human hits one, overridable at <data-dir>/config/guardrails.json. The
    # limiter is per-process and in-memory (the login-lockout shape); M7 hardens it behind the same
    # interface. It is neither the entitlement gate nor the spend cap — a third, distinct mechanism.
    app.state.guardrail_config = load_guardrail_config(config)
    app.state.guardrails = FairUseLimiter(app.state.guardrail_config)

    # The external-source fetch seam (ADR 0004, spec 01 §16) comes from the instance's seams, so
    # the API and the **worker** share one fetcher — a scheduled watch (issue #98) re-reads a
    # source outside any HTTP request, and a seam that lived only on ``app.state`` could not serve
    # it. Until go-live there is NO real network egress (standing ruling); see
    # :func:`pdpd.seams.build_seams` for the mock + self-rate-limiter it selects.
    # ``source_fetcher_backing`` exposes the mock so a test can stage responses; the routers only
    # ever use ``source_fetcher``.
    app.state.source_fetcher = resolved_seams.fetcher
    app.state.source_fetcher_backing = getattr(
        resolved_seams.fetcher, "inner", resolved_seams.fetcher
    )

    # The Ry-editable source-usability calibration (issue #97). The judge's prose and named-column
    # floors are read from <data-dir>/config/source-usability.json here and handed to every ingest,
    # so retuning them is a per-instance config change, not a code change and redeploy.
    app.state.usability_thresholds = load_usability_thresholds(config)

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(account_router)
    app.include_router(connect_router)
    app.include_router(stores_router)
    app.include_router(tiers_router)
    app.include_router(mappings_router)
    app.include_router(catalog_router)
    app.include_router(omnibox_router)
    app.include_router(context_router)
    app.include_router(editor_router)
    app.include_router(media_router)
    app.include_router(publish_router)
    app.include_router(free_publish_router)
    app.include_router(versions_router)
    app.include_router(revert_router)
    app.include_router(sources_router)
    app.include_router(binding_router)
    app.include_router(watch_router)
    app.include_router(group_rules_router)
    app.include_router(metrics_router)
    app.include_router(bulk_router)
    app.include_router(jobs_router)
    app.include_router(billing_router)
    app.include_router(webhooks_router)

    # The server-side mobile scope (ADR 0005, spec 06 §2). Registered **after** the routers so it
    # resolves against the fully-built route table: a request that declares ``X-PDPD-Surface:
    # mobile`` is refused, before any endpoint runs, unless its route is in the named allowlist
    # (:data:`pdpd.auth.surface.MOBILE_SCOPE`). Desktop requests pass through untouched.
    app.middleware("http")(enforce_mobile_scope)

    mount_spa(app)  # serves frontend/dist when built; no-op when absent (see app/spa.py)
    return app
