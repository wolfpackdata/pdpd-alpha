"""Component: the revert API surface over the wired app (spec 01 §11; issue #56).

Real HTTP against a real cluster. Scoped to the **HTTP contract** — the confirmation gate, CSRF,
tenancy, the queueing of a bulk run, and that a pipeline outcome is re-presented as a structured
409 rather than a 500. The pipeline's own behaviour (append-not-mutate, zero credits, media
survival, the judge block, idempotency) is asserted against the service in ``test_revert.py`` and
``test_bulk_revert.py``, where a single adapter instance can be held across a whole run; the wired
app builds a fresh mock adapter per request, so a live storefront cannot be staged through it.

One thing here is not merely a contract detail: revert carries **no** ``desktop_only`` dependency.
Publish is desktop-only, but revert is the one live-touching action the mobile view has
(spec 01 §18), so a mobile request must reach it.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient
from seed import seed_connected_store
from sqlalchemy import select

from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.billing.pricing import TIER_3
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.identity import Store, StoreConnection
from pdpd.db.models.jobs import Job
from pdpd.db.models.money import CreditLedgerEntry
from pdpd.db.models.usage import UsageEvent
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.entitlements import catalog

pytestmark = pytest.mark.component

_GID = "gid://shopify/Product/1001"
_MOBILE_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15"

#: The mock storefront's own body. The wired app builds a pristine adapter per request, so this is
#: what "live" is for every request — the seeded chain is written to agree with it.
_LIVE = MockShopifyAdapter().read_product(_GID).description_html or ""
#: A revert target that only *adds* prose, so the judge passes and the revert genuinely lands.
_TARGET = _LIVE + "<p>Fitment notes are listed in the manual.</p>"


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
    engine,
    store_id: str,
    *,
    target: str,
    current: str,
    bulk_run_id: uuid.UUID | None = None,
    write_consent: bool = True,
) -> tuple[str, str]:
    """A PDP whose history holds ``target`` (the revert target) under a live ``current``.

    ``bulk_run_id`` is set on the live version **at insert** — ``pdp_version`` is append-only and
    a trigger refuses any update but closing ``live_until``, so a run cannot be tagged on later.
    """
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
        if write_consent:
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
            content_hash=content_hash({"description": target}),
            fields={"description": target},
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
                content_hash=content_hash({"description": current}),
                fields={"description": current},
                kind="published",
                provenance="pdpd_push",
                bulk_run_id=bulk_run_id,
                live_from=closed,
            )
        )
        db.commit()
        return str(pdp.id), str(baseline.id)


@pytest.fixture
def wired(app_client, migrated_instance):
    csrf = _signup(app_client, "revert-api@example.com")
    store_id = _connect(app_client, csrf)
    pdp_id, version_id = _seed_history(
        migrated_instance.engine, store_id, target=_TARGET, current=_LIVE
    )
    return {
        "client": app_client,
        "csrf": csrf,
        "store_id": store_id,
        "pdp_id": pdp_id,
        "version_id": version_id,
        "engine": migrated_instance.engine,
    }


def _url(w) -> str:
    return f"/stores/{w['store_id']}/pdps/{w['pdp_id']}/revert"


# --- the happy path ---------------------------------------------------------------------------
def test_reverting_returns_the_appended_version_and_bills_nothing(wired):
    w = wired
    r = w["client"].post(
        _url(w),
        json={"version_id": w["version_id"], "confirm": True},
        headers={"X-CSRF-Token": w["csrf"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "published"
    assert body["provenance"] == "revert_of"
    assert body["target_version_id"] == w["version_id"]
    # A revert appends: what it produced is a *new* row, never the one it restored.
    assert body["version_id"] not in (None, w["version_id"])
    assert body["metered"] is False

    with build_sessionmaker(w["engine"])() as db:
        assert db.scalars(select(UsageEvent).where(UsageEvent.kind == "publish")).all() == [], (
            "the revert endpoint billed a publish"
        )
        appended = db.get(PdpVersion, uuid.UUID(body["version_id"]))
        assert appended.provenance == "revert_of"
        assert appended.revert_of_version_id == uuid.UUID(w["version_id"])


def test_revert_is_available_to_the_mobile_view(wired):
    """Publish is desktop-only; revert deliberately is not (spec 01 §18)."""
    w = wired
    r = w["client"].post(
        _url(w),
        json={"version_id": w["version_id"], "confirm": True},
        headers={"X-CSRF-Token": w["csrf"], "User-Agent": _MOBILE_UA},
    )
    assert r.status_code == 200, r.text


# --- confirmation and CSRF --------------------------------------------------------------------
def test_reverting_without_confirmation_is_refused(wired):
    w = wired
    r = w["client"].post(
        _url(w), json={"version_id": w["version_id"]}, headers={"X-CSRF-Token": w["csrf"]}
    )
    assert r.status_code == 400, r.text
    assert "confirm" in r.text.lower()


def test_an_unconfirmed_revert_writes_nothing(wired):
    w = wired
    w["client"].post(
        _url(w), json={"version_id": w["version_id"]}, headers={"X-CSRF-Token": w["csrf"]}
    )
    with build_sessionmaker(w["engine"])() as db:
        appended = db.scalars(select(PdpVersion).where(PdpVersion.provenance == "revert_of")).all()
        assert appended == []


def test_reverting_without_csrf_is_refused(wired):
    w = wired
    r = w["client"].post(_url(w), json={"version_id": w["version_id"], "confirm": True})
    assert r.status_code in (401, 403), r.text


# --- outcomes are re-presented, not 500s -------------------------------------------------------
def test_a_pipeline_outcome_comes_back_as_a_structured_conflict(app_client, migrated_instance):
    """A live page that no longer matches what pdpd knew: a 409 with a reason, never a 500."""
    csrf = _signup(app_client, "revert-conflict@example.com")
    store_id = _connect(app_client, csrf)
    pdp_id, version_id = _seed_history(
        migrated_instance.engine,
        store_id,
        target=_TARGET,
        current="<p>A body the merchant has since replaced by hand.</p>",
    )
    r = app_client.post(
        f"/stores/{store_id}/pdps/{pdp_id}/revert",
        json={"version_id": version_id, "confirm": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["status"] == "your_page_changed"
    assert body["version_id"] is None
    assert body["message"]


def test_an_unknown_version_is_a_404(wired):
    w = wired
    r = w["client"].post(
        _url(w),
        json={"version_id": str(uuid.uuid4()), "confirm": True},
        headers={"X-CSRF-Token": w["csrf"]},
    )
    assert r.status_code == 404, r.text


# --- what may be reverted *to* ------------------------------------------------------------------
def _seed_draft(engine, store_id: str, pdp_id: str, body: str) -> str:
    """A saved draft on this PDP — brand-new copy that was never on the storefront."""
    with build_sessionmaker(engine)() as db:
        draft = PdpVersion(
            store_id=uuid.UUID(store_id),
            pdp_id=uuid.UUID(pdp_id),
            content_hash=content_hash({"description": body}),
            fields={"description": body},
            kind="draft",
            provenance="pdpd_push",
        )
        db.add(draft)
        db.commit()
        return str(draft.id)


def test_a_draft_is_not_a_revert_target(wired):
    """Revert restores what was **live**. A draft never was, so pushing it is a publish.

    This is the entitlement and metering boundary, not a validation nicety. ``revert`` is entitled
    on *every* tier and bills nothing by rule, so if a draft were a legal target then a **free**
    store — which is what ``/connect/read`` creates, asserted below — could push brand-new copy to
    its live storefront through this endpoint, unmetered, while ``POST /publish/pdps/{id}`` refuses
    it 403. The refusal is measured on rows here: no version appended, no meter event.

    **Counterfactual:** drop the ``LIVE_KINDS`` check from
    :func:`pdpd.stores.revert.revert_pdp_to_version` and this returns 200
    ``{"status": "published"}`` with a new ``kind='published'`` row carrying the draft's hash —
    which is exactly how the hole was found.
    """
    w = wired
    with build_sessionmaker(w["engine"])() as db:
        assert db.get(Store, uuid.UUID(w["store_id"])).tier == catalog.FREE

    new_copy = _LIVE + "<p>Copy the merchant has never published anywhere.</p>"
    draft_id = _seed_draft(w["engine"], w["store_id"], w["pdp_id"], new_copy)
    before = _version_ids(w["engine"], w["store_id"])

    r = w["client"].post(
        _url(w),
        json={"version_id": draft_id, "confirm": True},
        headers={"X-CSRF-Token": w["csrf"]},
    )
    assert r.status_code == 400, r.text
    assert r.json()["detail"]["reason"] == "not_a_revert_target"

    with build_sessionmaker(w["engine"])() as db:
        assert _version_ids(w["engine"], w["store_id"]) == before, "the refused revert wrote a row"
        assert (
            db.scalars(
                select(PdpVersion).where(
                    PdpVersion.store_id == uuid.UUID(w["store_id"]),
                    PdpVersion.content_hash == content_hash({"description": new_copy}),
                    PdpVersion.kind == "published",
                )
            ).all()
            == []
        ), "draft copy reached the storefront as a published version"
        assert db.scalars(select(UsageEvent)).all() == [], "an unmetered publish was recorded"


def _version_ids(engine, store_id: str) -> set[str]:
    with build_sessionmaker(engine)() as db:
        return {
            str(v)
            for v in db.scalars(
                select(PdpVersion.id).where(PdpVersion.store_id == uuid.UUID(store_id))
            )
        }


def test_a_paid_store_cannot_publish_a_draft_unmetered_through_revert(wired):
    """The other half of the same hole: on a **paid** store it would be a *free* publish.

    Publishing is entitled here, so the entitlement gate is not what matters — the meter is.
    A revert bills nothing by rule (FR-5), so a draft accepted as a revert target would put new
    copy on the storefront with **zero** credit events, breaking *exactly one credit event per
    published page*. Measured on ``usage_event`` and ``credit_ledger``, which stay empty.
    """
    w = wired
    with build_sessionmaker(w["engine"])() as db:
        db.get(Store, uuid.UUID(w["store_id"])).tier = TIER_3
        db.commit()

    draft_id = _seed_draft(
        w["engine"], w["store_id"], w["pdp_id"], _LIVE + "<p>Never-published copy.</p>"
    )
    r = w["client"].post(
        _url(w),
        json={"version_id": draft_id, "confirm": True},
        headers={"X-CSRF-Token": w["csrf"]},
    )
    assert r.status_code == 400, r.text
    assert r.json()["detail"]["reason"] == "not_a_revert_target"
    with build_sessionmaker(w["engine"])() as db:
        assert db.scalars(select(UsageEvent)).all() == []
        assert db.scalars(select(CreditLedgerEntry)).all() == []


def test_a_baseline_is_still_a_revert_target(wired):
    """The narrowing is to *drafts only* — the ordinary revert path is untouched.

    Stated as its own test so a future tightening that accidentally excluded ``baseline`` or
    ``published`` versions could not pass by making the test above greener.
    """
    w = wired
    _seed_draft(w["engine"], w["store_id"], w["pdp_id"], _LIVE + "<p>Unrelated draft.</p>")
    r = w["client"].post(
        _url(w),
        json={"version_id": w["version_id"], "confirm": True},
        headers={"X-CSRF-Token": w["csrf"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "published"


# --- tenancy -----------------------------------------------------------------------------------
def test_another_store_cannot_revert_this_stores_version(wired, migrated_instance):
    """The store is the tenant boundary (ADR 0002) — over HTTP as much as in the service."""
    w = wired
    other = seed_connected_store(migrated_instance.engine, email="intruder@example.com")
    r = w["client"].post(
        f"/stores/{other.store_id}/pdps/{w['pdp_id']}/revert",
        json={"version_id": w["version_id"], "confirm": True},
        headers={"X-CSRF-Token": w["csrf"]},
    )
    assert r.status_code in (403, 404), r.text


# --- bulk-run revert ---------------------------------------------------------------------------
@pytest.fixture
def wired_run(app_client, migrated_instance):
    csrf = _signup(app_client, "revert-run@example.com")
    store_id = _connect(app_client, csrf)
    run_id = uuid.uuid4()
    pdp_id, version_id = _seed_history(
        migrated_instance.engine, store_id, target=_TARGET, current=_LIVE, bulk_run_id=run_id
    )
    return {
        "client": app_client,
        "csrf": csrf,
        "store_id": store_id,
        "run_id": str(run_id),
        "engine": migrated_instance.engine,
    }


def test_bulk_run_revert_queues_one_job_and_reports_it(wired_run):
    w = wired_run
    url = f"/stores/{w['store_id']}/bulk-runs/{w['run_id']}/revert"

    r = w["client"].post(url, json={"confirm": True}, headers={"X-CSRF-Token": w["csrf"]})
    # 202, not 200: spec 06 §3 rules every long-running operation answers "accepted + job id".
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    assert r.json()["state"] == "pending"
    assert r.json()["bulk_run_id"] == w["run_id"]

    # Asking again coalesces rather than racing a second job over the same live pages.
    again = w["client"].post(url, json={"confirm": True}, headers={"X-CSRF-Token": w["csrf"]})
    assert again.status_code == 202, again.text
    assert again.json()["job_id"] == job_id

    status = w["client"].get(url)
    assert status.status_code == 200, status.text
    assert status.json()["job_id"] == job_id

    with build_sessionmaker(w["engine"])() as db:
        jobs = db.scalars(select(Job).where(Job.kind == "bulk")).all()
        assert len(jobs) == 1
        payload = jobs[0].payload
        assert payload["action"] == "revert_run"
        assert payload["confirmed"] is True
        # The revert is its own run, so it never joins the run it is undoing.
        assert payload["revert_run_id"] != payload["bulk_run_id"]


def test_bulk_run_revert_requires_confirmation(wired_run):
    w = wired_run
    r = w["client"].post(
        f"/stores/{w['store_id']}/bulk-runs/{w['run_id']}/revert",
        json={},
        headers={"X-CSRF-Token": w["csrf"]},
    )
    assert r.status_code == 400, r.text
    with build_sessionmaker(w["engine"])() as db:
        assert db.scalars(select(Job).where(Job.kind == "bulk")).all() == []


def test_an_unknown_bulk_run_is_a_404(wired_run):
    w = wired_run
    r = w["client"].post(
        f"/stores/{w['store_id']}/bulk-runs/{uuid.uuid4()}/revert",
        json={"confirm": True},
        headers={"X-CSRF-Token": w["csrf"]},
    )
    assert r.status_code == 404, r.text


def test_the_status_of_a_run_with_no_revert_job_is_a_404(wired_run):
    w = wired_run
    r = w["client"].get(f"/stores/{w['store_id']}/bulk-runs/{w['run_id']}/revert")
    assert r.status_code == 404, r.text


def test_reverting_without_write_consent_is_the_same_402_publish_gives(
    app_client, migrated_instance
):
    """Revert writes to the live store, so it needs the D-013 authorization publish needs.

    Surfaced in the same shape as publish's — the same actionable moment must not arrive as two
    different errors depending on which button the merchant pressed.
    """
    csrf = _signup(app_client, "revert-no-consent@example.com")
    store_id = _connect(app_client, csrf)
    pdp_id, version_id = _seed_history(
        migrated_instance.engine, store_id, target=_TARGET, current=_LIVE, write_consent=False
    )
    r = app_client.post(
        f"/stores/{store_id}/pdps/{pdp_id}/revert",
        json={"version_id": version_id, "confirm": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 402, r.text
    assert r.json()["detail"]["reason"] == "write_consent_required"
