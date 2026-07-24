"""Component: the server-side mobile scope (ADR 0005, spec 06 §2; issue #109, M10).

The mobile view is a *viewer-and-revert* surface — "view everything, revert anything, edit
nothing" — and ADR 0005 requires that posture be enforced **server-side as a named scope on the
session route group, never by UI absence**. These tests drive the wired app directly (bypassing
any UI) with ``X-PDPD-Surface: mobile`` and assert both halves of the scope:

* the **negative space** — every out-of-scope route (editor, omnibox, publish, free-publish,
  bulk create/start, sources, mappings, media, connect, signup, tier, billing) is refused with a
  machine-readable code (D-023) **before the endpoint runs**, so nothing is written; and
* the **allowed set** — metrics read, version/PDP browse, jobs + activity, notifications, team
  settings, and revert (single + whole run) all work on the mobile surface.

Non-vacuity is built in: every refusal is paired with the same route on the **desktop** surface
(no header), which is *not* refused — so deleting the scope, or moving a route across the
allowlist boundary, flips exactly one of these assertions.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.auth.surface import MOBILE_SCOPE_FORBIDDEN
from pdpd.db.models.audit import AuditLog
from pdpd.db.models.bulk import SavedBulkAction
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.identity import StoreConnection, StoreUser, User
from pdpd.db.models.money import METER_DEBIT, CreditLedgerEntry
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash

pytestmark = pytest.mark.component

_MOBILE = {"X-PDPD-Surface": "mobile"}
_GID = "gid://shopify/Product/1001"
_LIVE = MockShopifyAdapter().read_product(_GID).description_html or ""
#: A revert target that only *adds* prose, so the judge passes and the revert genuinely lands.
_TARGET = _LIVE + "<p>Fitment notes are listed in the manual.</p>"


# --- setup helpers ------------------------------------------------------------------------------
def _signup(client: TestClient, email: str) -> str:
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return r.json()["csrf_token"]


def _connect(client: TestClient, csrf: str) -> str:
    r = client.post(
        "/connect/read",
        json={
            "platform": "shopify",
            "consenting_email": STORE_ACCOUNT_EMAIL,
            "granted_scopes": ["read_products"],
            "shop_domain": "fixture-parts.myshopify.com",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 201, r.text
    return r.json()["store_id"]


def _seed_history(
    engine, store_id: str, *, bulk_run_id: uuid.UUID | None = None
) -> tuple[str, str]:
    """A PDP whose baseline (``_TARGET``) sits behind the live body (``_LIVE``): a revert target."""
    import datetime as dt

    sid = uuid.UUID(store_id)
    product = MockShopifyAdapter().read_product(_GID)
    opened = dt.datetime.now(dt.UTC) - dt.timedelta(days=2)
    closed = dt.datetime.now(dt.UTC) - dt.timedelta(days=1)
    with build_sessionmaker(engine)() as db:
        pdp = Pdp(store_id=sid, platform_product_id=_GID, url=product.identifiers.url)
        db.add(pdp)
        db.flush()
        db.add(
            FieldMapping(store_id=sid, pdp_field="description", platform_address="descriptionHtml")
        )
        db.add(
            StoreConnection(
                store_id=sid,
                scope="write",
                platform_identity_email=STORE_ACCOUNT_EMAIL,
                token_ref=f"store/{sid}/connection/write/token",
                status="active",
            )
        )
        baseline = PdpVersion(
            store_id=sid,
            pdp_id=pdp.id,
            content_hash=content_hash({"description": _TARGET}),
            fields={"description": _TARGET},
            kind="baseline",
            provenance="pdpd_push",
            live_from=opened,
            live_until=closed,
        )
        db.add(baseline)
        db.add(
            PdpVersion(
                store_id=sid,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": _LIVE}),
                fields={"description": _LIVE},
                kind="published",
                provenance="pdpd_push",
                bulk_run_id=bulk_run_id,
                live_from=closed,
            )
        )
        db.commit()
        return str(pdp.id), str(baseline.id)


@pytest.fixture
def store(app_client, migrated_instance):
    csrf = _signup(app_client, "mobile-scope@example.com")
    store_id = _connect(app_client, csrf)
    return {
        "client": app_client,
        "csrf": csrf,
        "store_id": store_id,
        "engine": migrated_instance.engine,
    }


# --- the negative space (refused server-side, before any row is written) ------------------------
def _out_of_scope(store_id: str):
    """Representative out-of-scope requests, one per refused family (spec 06 §2)."""
    s = store_id
    p = "22222222-2222-2222-2222-222222222222"
    return {
        "editor.load": ("GET", f"/stores/{s}/editor/pdps/{p}/load", None),
        "editor.turn": ("POST", f"/stores/{s}/editor/pdps/{p}/turn", {}),
        "omnibox.resolve": ("GET", f"/stores/{s}/omnibox/resolve?url=https://x.example", None),
        "publish": ("POST", f"/stores/{s}/publish/pdps/{p}", {}),
        "free_publish": ("POST", f"/stores/{s}/free-publish/pdps/{p}/clipboard", {}),
        "bulk.create_run": ("POST", f"/stores/{s}/bulk-runs", {"saved_bulk_action_id": p}),
        "bulk.saved_action": ("POST", f"/stores/{s}/bulk/saved-actions", {"label": "phone"}),
        "sources.watches": ("GET", f"/stores/{s}/watches", None),
        "mappings": ("GET", f"/stores/{s}/field-mappings", None),
        "media": ("GET", f"/stores/{s}/editor/pdps/{p}/media", None),
        "connect": ("POST", "/connect/read", {"platform": "shopify", "consenting_email": "a@b.co"}),
        "signup": ("POST", "/auth/signup", {"email": "x@y.co", "password": "hunter2pw"}),
        "tier": ("POST", f"/stores/{s}/tier", {"tier": "tier_3"}),
        "billing.checkout": ("POST", f"/stores/{s}/billing/credits/checkout", {"amount_usd": 50}),
    }


def test_every_out_of_scope_route_is_refused_on_the_mobile_surface(store):
    """A phone driving the API directly is refused at each out-of-scope family — server-side."""
    client, csrf = store["client"], store["csrf"]
    headers = {**_MOBILE, "X-CSRF-Token": csrf}
    refusals = {}
    for name, (method, path, body) in _out_of_scope(store["store_id"]).items():
        r = client.request(method, path, json=body, headers=headers)
        refusals[name] = (r.status_code, r.json().get("detail"))

    for name, (code, detail) in refusals.items():
        assert code == 403, f"{name} was not refused: {code} {detail}"
        assert isinstance(detail, dict) and detail.get("reason") == MOBILE_SCOPE_FORBIDDEN, (
            f"{name} refused without the mobile-scope code: {detail}"
        )


def test_the_same_routes_are_not_refused_on_the_desktop_surface(store):
    """Non-vacuity: with no mobile header, none of those routes carry the mobile-scope refusal.

    The scope is the *only* thing refusing them above — drop the header and the request reaches
    its endpoint (to be judged on auth/tier/validity), never the ``mobile_scope_forbidden`` code.
    """
    client, csrf = store["client"], store["csrf"]
    headers = {"X-CSRF-Token": csrf}
    for name, (method, path, body) in _out_of_scope(store["store_id"]).items():
        r = client.request(method, path, json=body, headers=headers)
        detail = (
            r.json().get("detail")
            if r.headers.get("content-type", "").startswith("application/json")
            else None
        )
        coded = isinstance(detail, dict) and detail.get("reason") == MOBILE_SCOPE_FORBIDDEN
        assert not coded, f"{name} was mobile-refused on the desktop surface: {detail}"


def test_a_refused_mobile_write_creates_no_rows(store):
    """The refusal happens before routing, so a refused create writes nothing (acceptance)."""
    client, csrf, engine = store["client"], store["csrf"], store["engine"]
    s = store["store_id"]
    r = client.post(
        f"/stores/{s}/bulk/saved-actions",
        json={"label": "from a phone"},
        headers={**_MOBILE, "X-CSRF-Token": csrf},
    )
    assert r.status_code == 403 and r.json()["detail"]["reason"] == MOBILE_SCOPE_FORBIDDEN
    with build_sessionmaker(engine)() as db:
        assert db.scalars(select(SavedBulkAction)).all() == [], (
            "a mobile-refused create still wrote a saved bulk action"
        )


# --- the allowed set works ----------------------------------------------------------------------
def test_the_allowed_read_set_is_reachable_on_the_mobile_surface(store):
    """Every in-scope read answers on the mobile surface (never the scope refusal)."""
    client = store["client"]
    s = store["store_id"]
    pdp_id, _version = _seed_history(store["engine"], s)  # a real PDP so /versions is a 200
    allowed = {
        "account.stores": ("GET", "/account/stores"),
        "metrics": ("GET", f"/stores/{s}/metrics"),
        "changed_products": ("GET", f"/stores/{s}/changed-products"),
        "versions": ("GET", f"/stores/{s}/pdps/{pdp_id}/versions"),
        "jobs": ("GET", f"/stores/{s}/jobs"),
        "activity": ("GET", f"/stores/{s}/activity"),
        "notifications": ("GET", f"/stores/{s}/notifications"),
        "team": ("GET", f"/stores/{s}/team"),
    }
    for name, (method, path) in allowed.items():
        r = client.request(method, path, headers=_MOBILE)
        assert r.status_code == 200, f"{name} not reachable on mobile: {r.status_code} {r.text}"


def test_jobs_and_activity_refuse_a_non_member(store):
    """Tenant boundary on the new jobs/activity routes: a non-member is refused (403), unscoped."""
    other = TestClient(store["client"].app)  # a fresh, separate session
    _signup(other, "outsider@example.com")
    s = store["store_id"]
    for path in (f"/stores/{s}/jobs", f"/stores/{s}/activity"):
        r = other.get(path, headers=_MOBILE)
        assert r.status_code == 403, r.text
        # This is the membership refusal, not the scope refusal — the route is in scope.
        assert r.json()["detail"] != {"reason": MOBILE_SCOPE_FORBIDDEN, "surface": "mobile"}


def test_jobs_view_filters_by_state_and_kind_and_orders_newest_first(store):
    """The jobs endpoint's advertised behaviour: newest first, filterable by state and kind."""
    import datetime as dt

    from pdpd.db.models.jobs import Job

    engine = store["engine"]
    s = uuid.UUID(store["store_id"])
    now = dt.datetime.now(dt.UTC)
    with build_sessionmaker(engine)() as db:
        # created_at is set at insert (a deterministic ordering the query must respect) rather than
        # updated after — job rows carry no update trigger, but setting it inline keeps the two
        # seeders symmetric with the append-only audit log below.
        db.add(
            Job(
                store_id=s,
                kind="ingest",
                state="succeeded",
                progress={"total": 3},
                created_at=now - dt.timedelta(hours=1),
            )
        )
        db.add(
            Job(
                store_id=s,
                kind="bulk",
                state="running",
                progress={"pages": 2, "items": {}},
                created_at=now,
            )
        )
        db.commit()

    client = store["client"]
    # (connect enqueues its own ingest job, so the store already holds one — the assertions below
    # are written to hold regardless of pre-existing rows.)
    every = client.get(f"/stores/{s}/jobs", headers=_MOBILE).json()["jobs"]
    created = [dt.datetime.fromisoformat(j["created_at"]) for j in every]
    assert created == sorted(created, reverse=True), "jobs are not newest-first"
    assert every[0]["kind"] == "bulk", "the just-added running bulk job is not first"
    # The per-item ledger is projected out of the list view; the scalar counts remain.
    assert "items" not in every[0]["progress"] and every[0]["progress"].get("pages") == 2

    only_running = client.get(f"/stores/{s}/jobs?state=running", headers=_MOBILE).json()["jobs"]
    assert only_running and all(j["state"] == "running" for j in only_running)
    only_ingest = client.get(f"/stores/{s}/jobs?kind=ingest", headers=_MOBILE).json()["jobs"]
    assert only_ingest and all(j["kind"] == "ingest" for j in only_ingest)


def test_activity_log_orders_newest_first(store):
    """The activity endpoint returns the store's audit entries newest-first (advertised)."""
    import datetime as dt

    engine = store["engine"]
    s = uuid.UUID(store["store_id"])
    now = dt.datetime.now(dt.UTC)
    with build_sessionmaker(engine)() as db:
        # The audit log is append-only (UPDATE refused by trigger), so created_at is set at insert.
        db.add(
            AuditLog(
                store_id=s,
                action="alpha_action",
                subject_type="pdp",
                subject_id="a",
                created_at=now - dt.timedelta(minutes=5),
            )
        )
        db.add(
            AuditLog(
                store_id=s,
                action="omega_action",
                subject_type="pdp",
                subject_id="b",
                created_at=now,
            )
        )
        db.commit()

    entries = store["client"].get(f"/stores/{s}/activity", headers=_MOBILE).json()["entries"]
    actions = [e["action"] for e in entries]
    assert actions.index("omega_action") < actions.index("alpha_action"), "not newest-first"


def test_admin_only_team_write_refuses_a_regular_member_on_the_mobile_surface(
    store, migrated_instance
):
    """Team settings are admin-write; a regular member is refused server-side even on mobile."""
    engine = store["engine"]
    s = uuid.UUID(store["store_id"])
    # Seat a second, *regular* member and log them in on their own client.
    regular = TestClient(store["client"].app)
    csrf = _signup(regular, "regular-member@example.com")
    with build_sessionmaker(engine)() as db:
        uid = db.scalar(select(User.id).where(User.email == "regular-member@example.com"))
        db.add(StoreUser(store_id=s, user_id=uid, role="regular"))
        db.commit()
    r = regular.post(
        f"/stores/{s}/team",
        json={"email": "invitee@example.com", "role": "regular"},
        headers={**_MOBILE, "X-CSRF-Token": csrf},
    )
    assert r.status_code == 403, r.text
    # Admin gate, not the scope gate: the route is in scope, the seat is not.
    assert r.json()["detail"] != {"reason": MOBILE_SCOPE_FORBIDDEN, "surface": "mobile"}


# --- revert: the sole mobile write --------------------------------------------------------------
def test_single_revert_from_mobile_bills_nothing_and_appends(store):
    """Revert one PDP from the phone: 200, no meter debit, an appended revert_of version, logged."""
    client, csrf, engine = store["client"], store["csrf"], store["engine"]
    s = store["store_id"]
    pdp_id, version_id = _seed_history(engine, s)
    r = client.post(
        f"/stores/{s}/pdps/{pdp_id}/revert",
        json={"version_id": version_id, "confirm": True},
        headers={**_MOBILE, "X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["provenance"] == "revert_of" and body["metered"] is False

    with build_sessionmaker(engine)() as db:
        # M4 invariant, asserted on credit_ledger: revert emits NO billable event.
        debits = db.scalars(
            select(CreditLedgerEntry).where(CreditLedgerEntry.kind == METER_DEBIT)
        ).all()
        assert debits == [], "a mobile revert wrote a meter debit to the credit ledger"
        appended = db.get(PdpVersion, uuid.UUID(body["version_id"]))
        assert appended.provenance == "revert_of"
        assert appended.revert_of_version_id == uuid.UUID(version_id)
        # The activity log carries the action (debugging + security requirement).
        actions = db.scalars(select(AuditLog.action).where(AuditLog.store_id == uuid.UUID(s))).all()
        assert any("revert" in a for a in actions), f"no revert in the activity log: {actions}"


def test_batch_revert_from_mobile_enqueues_a_job_visible_in_the_jobs_view(store):
    """Revert a whole run from the phone: 202 + a job, and that job shows in the mobile jobs view.

    The per-page revert semantics (append-only, zero credit for the whole batch) are pinned at the
    service level in ``test_bulk_revert.py``; here the M10 contract is that a phone can *reach*
    the batch revert and *watch* it through the shared jobs endpoint — and that the enqueue itself
    bills nothing.
    """
    client, csrf, engine = store["client"], store["csrf"], store["engine"]
    s = store["store_id"]
    run_id = uuid.uuid4()
    _seed_history(engine, s, bulk_run_id=run_id)

    r = client.post(
        f"/stores/{s}/bulk-runs/{run_id}/revert",
        json={"confirm": True},
        headers={**_MOBILE, "X-CSRF-Token": csrf},
    )
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]

    jobs = client.get(f"/stores/{s}/jobs", headers=_MOBILE)
    assert jobs.status_code == 200, jobs.text
    listed = {j["id"]: j for j in jobs.json()["jobs"]}
    assert job_id in listed and listed[job_id]["kind"] == "bulk", listed

    with build_sessionmaker(engine)() as db:
        debits = db.scalars(
            select(CreditLedgerEntry).where(CreditLedgerEntry.kind == METER_DEBIT)
        ).all()
        assert debits == [], "enqueuing a batch revert wrote a meter debit"
