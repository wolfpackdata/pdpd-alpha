"""App authentication: sessions, email+password, OIDC seam, and store-scoped authorization.

M0 unit 3 (spec 06 §1, spec 08 §1/§6, ADR 0009). Nothing outside this package hashes a
password, mints a session, or decides a role — the FastAPI routers and dependencies are the
only callers. The OIDC provider is a seam mirroring the model-gateway stub pattern: a
deterministic local stub by default, the real Google provider (authlib) selected only when
credentials are configured (a go-live item).
"""

from __future__ import annotations
