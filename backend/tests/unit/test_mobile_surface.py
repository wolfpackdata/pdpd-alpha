"""Unit: the named mobile scope (ADR 0005, spec 06 §2; issue #109) — no cluster required.

These pin the *definition* of the scope against the real route table (built without an engine —
route inspection needs none) and the resolver's semantics. They are the D-025 pins for the scope:
adding a route to :data:`MOBILE_SCOPE` that does not exist, moving an out-of-scope family into it,
or dropping an allowed one, each flips exactly one assertion here.
"""

from __future__ import annotations

import pathlib
import tempfile

import pytest

from pdpd.app.factory import create_app
from pdpd.auth.surface import (
    MOBILE_SCOPE,
    _flatten_routes,
    canonical_path,
)
from pdpd.config import resolve_config

pytestmark = pytest.mark.unit


def _app():
    cfg = resolve_config(
        data_dir=pathlib.Path(tempfile.mkdtemp()) / "instance", port=8123, db_port=8124
    )
    return create_app(cfg)  # no engine — route table only


def _real_pairs(app) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for route in _flatten_routes(app.router.routes):
        for method in getattr(route, "methods", None) or []:
            if method in ("HEAD", "OPTIONS"):
                continue
            pairs.add((method, canonical_path(route.path_format)))
    return pairs


def test_canonical_path_collapses_parameters():
    assert canonical_path("/stores/{store_id}/bulk-runs/{run_id}") == "/stores/{}/bulk-runs/{}"
    # Parameter *names* are not part of the surface contract — two spellings canonicalize equal.
    assert canonical_path("/stores/{store_id}/bulk-runs/{bulk_run_id}") == canonical_path(
        "/stores/{store_id}/bulk-runs/{run_id}"
    )


def test_every_scope_entry_names_a_real_route():
    """No allowlist entry is a typo: each maps to a real (method, path) the app actually serves."""
    real = _real_pairs(_app())
    orphans = sorted(e for e in MOBILE_SCOPE if e not in real)
    assert orphans == [], f"allowlist entries with no matching route: {orphans}"


def test_the_editor_and_publish_families_are_not_in_scope():
    """The load-bearing negative: the editor, NL turn, and paid publish are refused to mobile.

    If any of these were ever added to the scope, ADR 0005's "edit nothing" would be violated —
    so their *absence* from the scope is asserted directly.
    """
    canon = {canonical_path(p) for _m, p in MOBILE_SCOPE}
    for forbidden in (
        "/stores/{}/editor/pdps/{}/load",
        "/stores/{}/editor/pdps/{}/turn",
        "/stores/{}/publish/pdps/{}",
        "/stores/{}/omnibox/resolve",
        "/auth/signup",
        "/connect/read",
    ):
        assert forbidden not in canon, f"{forbidden} must never be in the mobile scope"


def test_the_revert_and_reporting_families_are_in_scope():
    """The load-bearing positive: revert (single + run) and metrics read are on the mobile view."""
    assert ("POST", "/stores/{}/pdps/{}/revert") in MOBILE_SCOPE
    assert ("POST", "/stores/{}/bulk-runs/{}/revert") in MOBILE_SCOPE
    assert ("GET", "/stores/{}/metrics") in MOBILE_SCOPE
    assert ("GET", "/stores/{}/jobs") in MOBILE_SCOPE
    assert ("GET", "/stores/{}/activity") in MOBILE_SCOPE
