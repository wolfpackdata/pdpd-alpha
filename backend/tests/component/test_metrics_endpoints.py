"""Component: the metrics API — admin-by-default visibility and the two reads (FR-7, issue #65).

Driven over real HTTP against a real cluster. The visibility split (spec 08 §6, R7 Q25) is the
sharp edge: metrics are admin-only by default, an admin can grant a regular member access, and the
gate is **server-side** — a regular member without the grant gets a 403 from the API itself, not a
merely-hidden button. The two reads (per-SKU live, store-level rollup) are exercised for shape and
for the honest *not enough data* rendering.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.db.models.catalog import Pdp
from pdpd.db.models.identity import Store, StoreUser, User
from pdpd.db.models.metrics import MetricsBaseline, MetricsObservation, MetricsRollup
from pdpd.stores import metrics_rollup, tracked_sku

pytestmark = pytest.mark.component

_NOW = dt.datetime(2026, 7, 20, 12, 0, tzinfo=dt.UTC)


def _signup(wired_app, email):
    c = TestClient(wired_app)
    r = c.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return c, r.json()["user_id"], r.json()["csrf_token"]


@pytest.fixture
def scenario(wired_app, db_session):
    """A store (admin + regular + outsider), a tracked SKU with a real +50% units Δ, rolled up."""
    admin_c, admin_id, admin_csrf = _signup(wired_app, "m-admin@example.com")
    regular_c, regular_id, regular_csrf = _signup(wired_app, "m-regular@example.com")
    outsider_c, outsider_id, _ = _signup(wired_app, "m-outsider@example.com")

    admin_user = db_session.scalar(select(User).where(User.email == "m-admin@example.com"))
    store = Store(account_id=admin_user.account_id, platform="shopify", name="Metrics Store")
    db_session.add(store)
    db_session.flush()
    db_session.add(StoreUser(store_id=store.id, user_id=admin_user.id, role="admin"))
    db_session.add(StoreUser(store_id=store.id, user_id=regular_id, role="regular"))

    pdp = Pdp(store_id=store.id, platform_product_id="gid://shopify/Product/EP-1", sku="EP-1")
    db_session.add(pdp)
    db_session.flush()
    tracked_sku.track_pdpd_published(
        db_session, store_id=store.id, pdp_id=pdp.id, at=_NOW - dt.timedelta(days=1)
    )
    db_session.add(
        MetricsBaseline(
            store_id=store.id,
            pdp_id=pdp.id,
            sku="EP-1",
            snapshot={"30d": {"units": 100}},
            supplied_kpis={},
        )
    )
    db_session.add(
        MetricsObservation(
            store_id=store.id,
            pdp_id=pdp.id,
            sku="EP-1",
            window="30d",
            source_report_id="rpt-ep-30",
            observed_at=_NOW,
            kpis={"units": 150},
            supplied_kpis=["units"],
        )
    )
    db_session.commit()
    metrics_rollup.refresh_rollups(db_session, store_id=store.id, now=_NOW)
    db_session.commit()

    return {
        "store_id": str(store.id),
        "pdp_id": str(pdp.id),
        "admin": (admin_c, admin_csrf),
        "regular": (regular_c, regular_csrf),
        "outsider": (outsider_c, None),
        "regular_id": regular_id,
    }


# --- visibility split -------------------------------------------------------------------------
def test_admin_sees_store_metrics(scenario):
    c, _ = scenario["admin"]
    r = c.get(f"/stores/{scenario['store_id']}/metrics", params={"window": "30d"})
    assert r.status_code == 200, r.text
    rows = r.json()["rows"]
    assert len(rows) == 1
    assert rows[0]["deltas"]["units"]["delta_pct"] == 50.0


def test_regular_without_grant_is_forbidden(scenario):
    """The server-side gate: no grant → 403 from the API, not a hidden UI."""
    c, _ = scenario["regular"]
    r = c.get(f"/stores/{scenario['store_id']}/metrics", params={"window": "30d"})
    assert r.status_code == 403
    r2 = c.get(f"/stores/{scenario['store_id']}/pdps/{scenario['pdp_id']}/metrics")
    assert r2.status_code == 403


def test_non_member_is_forbidden(scenario):
    c, _ = scenario["outsider"]
    assert c.get(f"/stores/{scenario['store_id']}/metrics").status_code == 403


def test_unauthenticated_is_401(wired_app, scenario):
    c = TestClient(wired_app)
    assert c.get(f"/stores/{scenario['store_id']}/metrics").status_code == 401


def test_admin_grant_opens_the_surface_to_a_regular_member(scenario):
    """Admin grants metrics_visibility; the regular member then reads — the grant is real access."""
    admin_c, admin_csrf = scenario["admin"]
    regular_c, _ = scenario["regular"]
    store_id, regular_id = scenario["store_id"], scenario["regular_id"]

    # before the grant: forbidden
    assert regular_c.get(f"/stores/{store_id}/metrics").status_code == 403

    # grant requires admin + CSRF
    no_csrf = admin_c.post(
        f"/stores/{store_id}/team/{regular_id}/metrics-visibility",
        json={"metrics_visibility": True},
    )
    assert no_csrf.status_code == 403  # CSRF gate
    granted = admin_c.post(
        f"/stores/{store_id}/team/{regular_id}/metrics-visibility",
        json={"metrics_visibility": True},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert granted.status_code == 200, granted.text
    assert granted.json()["metrics_visibility"] is True

    # after the grant: the regular member reads
    assert regular_c.get(f"/stores/{store_id}/metrics").status_code == 200


def test_admin_can_revoke_the_grant(scenario):
    admin_c, admin_csrf = scenario["admin"]
    regular_c, _ = scenario["regular"]
    store_id, regular_id = scenario["store_id"], scenario["regular_id"]

    admin_c.post(
        f"/stores/{store_id}/team/{regular_id}/metrics-visibility",
        json={"metrics_visibility": True},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert regular_c.get(f"/stores/{store_id}/metrics").status_code == 200
    admin_c.post(
        f"/stores/{store_id}/team/{regular_id}/metrics-visibility",
        json={"metrics_visibility": False},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert regular_c.get(f"/stores/{store_id}/metrics").status_code == 403


def test_regular_cannot_grant_itself_visibility(scenario):
    """A regular member cannot flip its own grant — the grant route is admin-only."""
    regular_c, regular_csrf = scenario["regular"]
    store_id, regular_id = scenario["store_id"], scenario["regular_id"]
    r = regular_c.post(
        f"/stores/{store_id}/team/{regular_id}/metrics-visibility",
        json={"metrics_visibility": True},
        headers={"X-CSRF-Token": regular_csrf},
    )
    assert r.status_code == 403
    assert regular_c.get(f"/stores/{store_id}/metrics").status_code == 403


# --- the reads --------------------------------------------------------------------------------
def test_per_sku_metrics_shape(scenario):
    c, _ = scenario["admin"]
    r = c.get(f"/stores/{scenario['store_id']}/pdps/{scenario['pdp_id']}/metrics")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sku"] == "EP-1"
    windows = {w["window"]: w for w in body["windows"]}
    assert set(windows) == {"30d", "90d", "365d"}
    units = next(k for k in windows["30d"]["kpis"] if k["kpi"] == "units")
    assert units["state"] == "ok" and units["delta_pct"] == 50.0
    assert windows["30d"]["attribution"]["mixed"] is False
    # a window with no observation reads as no data, never a fabricated number
    assert windows["365d"]["has_observation"] is False
    assert windows["365d"]["kpis"] == []


def test_per_sku_narrowed_to_one_window(scenario):
    c, _ = scenario["admin"]
    r = c.get(
        f"/stores/{scenario['store_id']}/pdps/{scenario['pdp_id']}/metrics",
        params={"windows": ["30d"]},
    )
    assert r.status_code == 200
    assert [w["window"] for w in r.json()["windows"]] == ["30d"]


def test_bad_window_is_422(scenario):
    c, _ = scenario["admin"]
    assert (
        c.get(f"/stores/{scenario['store_id']}/metrics", params={"window": "7d"}).status_code == 422
    )
    assert (
        c.get(
            f"/stores/{scenario['store_id']}/pdps/{scenario['pdp_id']}/metrics",
            params={"windows": ["7d"]},
        ).status_code
        == 422
    )


# --- the population is measured, never inferred from a page (issue #71, F1) --------------------
#: The honest "pdpd hasn't attributed this window to a version" payload the rollup pass writes.
_NO_ATTRIBUTION = {
    "mixed": False,
    "version_ids": [],
    "live_version_id": None,
    "sole_version_id": None,
    "interval_start": None,
    "interval_end": None,
    "segments": [],
}


def _pad_store_to(db, store_id: uuid.UUID, window: str, extra: int) -> None:
    """Add ``extra`` more tracked, rolled-up SKUs so the store is bigger than one API page."""
    for i in range(extra):
        pdp = Pdp(
            store_id=store_id,
            platform_product_id=f"gid://shopify/Product/PAD-{i}",
            sku=f"PAD-{i:04d}",
        )
        db.add(pdp)
        db.flush()
        tracked_sku.track_pdpd_published(
            db, store_id=store_id, pdp_id=pdp.id, at=_NOW - dt.timedelta(days=1)
        )
        db.add(
            MetricsRollup(
                store_id=store_id,
                pdp_id=pdp.id,
                sku=pdp.sku,
                window=window,
                deltas={},
                attribution=_NO_ATTRIBUTION,
                current_source_report_id=None,
                current_observed_at=None,
                computed_at=_NOW,
            )
        )
    db.commit()


def test_the_store_read_reports_a_counted_population_not_a_page_length(scenario, db_session):
    """A store bigger than the API's own page cap still gets its **real** size back.

    The regression for issue #71 F1. ``limit`` caps at 200, so for any real catalog ``len(rows)``
    is a page and nothing more. A caller that treats it as the population — as the tracker's footer
    did, printing "Showing 200 of 200 tracked SKUs" over a 5,000-SKU store — is stating a number
    nobody counted. Every fixture in the suite was smaller than one page, so nothing could catch it.
    This store is 251 rolled-up SKUs against a 200-row cap.
    """
    store_id = uuid.UUID(scenario["store_id"])
    _pad_store_to(db_session, store_id, "30d", extra=250)
    c, _ = scenario["admin"]

    first = c.get(f"/stores/{store_id}/metrics", params={"window": "30d", "limit": 200})
    assert first.status_code == 200, first.text
    body = first.json()
    assert len(body["rows"]) == 200, "the API must still page — this is not a fix by loading it all"
    assert body["total"] == 251, "the population is a count, not the length of the page"
    assert body["has_more"] is True

    # The last page closes the population out exactly: 200 + 51 == the counted total.
    last = c.get(
        f"/stores/{store_id}/metrics", params={"window": "30d", "limit": 200, "offset": 200}
    )
    assert last.status_code == 200, last.text
    tail = last.json()
    assert len(tail["rows"]) == 51
    assert tail["total"] == 251
    assert tail["has_more"] is False


def test_the_count_is_per_window_not_per_store(scenario, db_session):
    """The padded SKUs were rolled up for 30d only — a window with fewer rows must say so."""
    store_id = uuid.UUID(scenario["store_id"])
    _pad_store_to(db_session, store_id, "30d", extra=10)
    c, _ = scenario["admin"]

    assert c.get(f"/stores/{store_id}/metrics", params={"window": "30d"}).json()["total"] == 11
    ninety = c.get(f"/stores/{store_id}/metrics", params={"window": "90d"}).json()
    assert ninety["total"] == 1, "a 30d-only pad must not inflate the 90d population"
    assert ninety["has_more"] is False


def test_unknown_pdp_is_404(scenario):
    c, _ = scenario["admin"]
    r = c.get(f"/stores/{scenario['store_id']}/pdps/{uuid.uuid4()}/metrics")
    assert r.status_code == 404
