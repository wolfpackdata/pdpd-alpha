"""THE M5 acceptance test — the milestone lens (spec 01 §12; FR-7; issue #66).

Milestone 5 seen through one end-to-end run on the product's own isolation seam (a fresh
per-instance Postgres in a throwaway data dir — the "test instance" of spec 07), driving the real
app over HTTP against the **mock** Shopify adapter and the deterministic model-gateway **stub**.
No network egress exists anywhere in this file.

The flow issue #66 specifies, in the order a merchant lives it:

    fresh test instance + one pinned mock storefront
      → ingest the platform's own reports through the mock
      → the tracked-SKU population resolves per **R8 on both tiers** (paid: sold in the trailing
        2 years; free: the trailing 30 days; every tier: everything published through pdpd)
      → edit a PDP — which captures the irreplaceable pre-edit **baseline** — and publish it
      → later reports ingest (the platform restates its numbers)
      → the tracker shows the trailing windows and Δ% vs baseline for that SKU, attributed to the
        version that was live over the window
      → **the mirrored numbers match the platform report exactly** — the fidelity assertion, and
        the lens this whole milestone is judged through
      → a free-tier SKU whose paste was never verified has no baseline and does not appear.

The load-bearing word throughout is **mirror**. FR-7 makes pdpd emphatically *not* the system of
record for metrics: every figure on the tracker is the platform's own report, reproduced exactly,
or an explicit absence. So the assertions below come in two flavours and no third — a number is
byte-for-byte what the platform said, or it is a stated gap. Nothing in this file ever asserts a
0% or a zero-filled row, because producing one would be the bug the milestone exists to prevent.

`frontend/src/metrics/*.test.tsx` proves the surface half at the screen a merchant actually
touches. This one proves it against a real Postgres, the real ingest job, the real append-only
version chain, and the server-side visibility gate.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.adapters.normalized import ReportWindow
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.identity import Store, StoreUser, User
from pdpd.db.models.jobs import Job
from pdpd.db.models.metrics import MetricsBaseline, MetricsObservation, TrackedSku
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.workers import queue
from pdpd.workers.ingest import run_ingest
from pdpd.workers.metrics import run_metrics_ingest

pytestmark = pytest.mark.acceptance

#: The page the single-PDP flow runs on. Odd-numbered, so on the DEFAULT theme template — an even
#: fixture carries the "pagefly" page-builder variant, which refuses instead of publishing.
MAIN_GID = "gid://shopify/Product/1021"

_WINDOWS = ("30d", "90d", "365d")

#: The normalized KPI name → the raw field name the platform's own report uses. The fidelity
#: assertions compare against the **platform's** row, so they have to speak its field names.
_RAW_FIELD = {
    "revenue": "revenue",
    "units": "units",
    "traffic": "sessions",
    "conversion_rate": "conversionRate",
}

#: The free store's finished option — the thing the merchant copies and (deliberately) never pastes.
_FREE_CANDIDATE = "<p>A rewritten description the merchant liked but never pasted.</p>"


class Storefront:
    """One pinned mock storefront every router and every worker share.

    ``build_adapter`` mints a fresh adapter (and fresh fixture state) per call — correct in
    production, wrong for an acceptance run where a publish has to still be there when the next
    report read goes looking, and where a **restatement** has to persist across ingests. Pinning
    one transport makes every path see the single storefront a merchant actually has.

    Every window is declared restatable, because "later reports ingest" is precisely a platform
    changing its own numbers between two reads.
    """

    def __init__(self, transport: MockShopifyTransport | None = None) -> None:
        self.transport = transport or MockShopifyTransport(restate_windows=_WINDOWS)

    def build(self, platform: str, *, budget=None):
        assert platform == "shopify"
        return MockShopifyAdapter(budget, transport=self.transport)

    def adapter(self) -> MockShopifyAdapter:
        return MockShopifyAdapter(transport=self.transport)

    def report_rows(self, window: str) -> dict[str, dict]:
        """The platform's own report for a window, as the storefront currently serves it."""
        snapshot = self.transport.report_snapshot(window)
        return {} if snapshot is None else snapshot["rows"]

    def report_id(self, window: str) -> str | None:
        snapshot = self.transport.report_snapshot(window)
        return None if snapshot is None else snapshot["report_id"]


class PatchyReportTransport(MockShopifyTransport):
    """A platform that **declares** a KPI it cannot always fill — the shape the fixture never had.

    ``generate.py`` writes all four raw fields on every report row, and ``_project_row`` *drops*
    undeclared fields rather than nulling them, so against the stock fixture the "an unsupplied KPI
    is absent, never zero-filled" branch below could never execute: every declared KPI was always
    present. The assertion guarding it was therefore vacuous — it asserted nothing, while the build
    report claimed it as verified (issue #71, F4).

    Real platforms are patchier than the fixture. Shopify declares sessions store-wide and still
    returns rows without one. This transport is exactly that case and nothing more:
    ``supplied_kpis`` keeps declaring ``sessions``, and every other SKU's row simply does not carry
    one — so the ingest meets a declared-but-missing KPI and must choose absence or a zero.
    """

    #: The raw report field withheld from half the rows. ``traffic`` in pdpd's own vocabulary.
    WITHHELD = "sessions"

    def report_snapshot(self, window: str) -> dict | None:
        snapshot = super().report_snapshot(window)
        if snapshot is None:
            return None
        rows = dict(snapshot["rows"])
        for i, sku in enumerate(sorted(rows)):
            if i % 2 == 0:
                thinned = dict(rows[sku])
                thinned.pop(self.WITHHELD, None)
                rows[sku] = thinned
        out = dict(snapshot)
        out["rows"] = rows
        return out

    def withheld_skus(self, window: str) -> set[str]:
        """The SKUs this transport served without a ``sessions`` figure — read back for the test."""
        snapshot = self.report_snapshot(window)
        if snapshot is None:
            return set()
        return {sku for sku, raw in snapshot["rows"].items() if self.WITHHELD not in raw}


def _pin(monkeypatch, storefront: Storefront) -> None:
    for module in ("publish", "free_publish", "revert"):
        monkeypatch.setattr(f"pdpd.app.routers.{module}.build_adapter", storefront.build)


# --- setup helpers ----------------------------------------------------------------------------
def _signup(client: TestClient, email: str) -> tuple[str, str]:
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return r.json()["user_id"], r.json()["csrf_token"]


def _connect(client: TestClient, csrf: str) -> str:
    r = client.post(
        "/connect/read",
        json={
            "platform": "shopify",
            "consenting_email": STORE_ACCOUNT_EMAIL,
            "granted_scopes": ["read_products"],
            "shop_domain": "fixture-parts.myshopify.com",
            "public_base_url": "https://fixture-parts.example.com",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 201, r.text
    return r.json()["store_id"]


def _set_tier(engine, store_id: str, tier: str) -> None:
    """Put the store on ``tier``. Since issue #87 the value must be one the catalog knows — the
    database's ``ck_store_tier_known`` refuses anything else, so a test can no longer stand a flow
    up on a tier the product does not have."""
    with build_sessionmaker(engine)() as db:
        db.get(Store, uuid.UUID(store_id)).tier = tier
        db.commit()


def _map_description(engine, store_id: str) -> None:
    with build_sessionmaker(engine)() as db:
        db.add(
            FieldMapping(
                store_id=uuid.UUID(store_id),
                pdp_field="description",
                platform_address="descriptionHtml",
            )
        )
        db.commit()


def _ingest_catalog(engine, store_id: str, storefront: Storefront) -> None:
    """Populate the store's ``pdp`` rows — the SKU keys a report read attributes to."""
    with build_sessionmaker(engine)() as db:
        job = queue.enqueue(
            db, store_id=uuid.UUID(store_id), kind="ingest", payload={"mode": "full"}
        )
        db.commit()
        run_ingest(db, db.get(Job, job.id), storefront.adapter())


def _run_metrics_ingest(engine, store_id: str, storefront: Storefront, windows=_WINDOWS) -> None:
    """Run the real ingest job: mirror → population refresh → rollup, exactly as production does."""
    with build_sessionmaker(engine)() as db:
        job = queue.ensure_metrics_job(
            db, store_id=uuid.UUID(store_id), payload={"windows": list(windows)}
        )
        db.commit()
        outcome = run_metrics_ingest(db, db.get(Job, job.id), storefront.adapter())
        assert outcome.state == "succeeded", outcome


def _pdps_by_sku(engine, store_id: str) -> dict[str, uuid.UUID]:
    with build_sessionmaker(engine)() as db:
        rows = db.execute(
            select(Pdp.sku, Pdp.id).where(Pdp.store_id == uuid.UUID(store_id), Pdp.sku.is_not(None))
        ).all()
    return {sku: pdp_id for sku, pdp_id in rows}


def _tracked(engine, store_id: str) -> dict[uuid.UUID, str]:
    """The store's *current* tracked population: open intervals only, with each SKU's reason."""
    with build_sessionmaker(engine)() as db:
        rows = db.execute(
            select(TrackedSku.pdp_id, TrackedSku.reason).where(
                TrackedSku.store_id == uuid.UUID(store_id), TrackedSku.until.is_(None)
            )
        ).all()
    return {pdp_id: reason for pdp_id, reason in rows}


def _set_wip(engine, store_id: str, pdp_id: uuid.UUID, body: str) -> None:
    with build_sessionmaker(engine)() as db:
        user_id = db.scalar(select(User.id))
        wip = db.scalar(select(WipState).where(WipState.pdp_id == pdp_id))
        if wip is None:
            db.add(
                WipState(
                    store_id=uuid.UUID(store_id),
                    pdp_id=pdp_id,
                    user_id=user_id,
                    current_fields={"description": body},
                    undo_stack=[],
                )
            )
        else:
            wip.current_fields = {"description": body}
        db.commit()


def _sold_in(rows: dict[str, dict]) -> set[str]:
    """The SKUs a report actually shows a *sale* for — a positive unit or a positive revenue.

    Derived from the storefront rather than from pdpd, so the R8 assertion below compares pdpd's
    answer against the platform's own data rather than against pdpd's own restatement of it.
    """
    sold: set[str] = set()
    for sku, raw in rows.items():
        units = raw.get("units")
        revenue = raw.get("revenue") or {}
        amount = revenue.get("amount")
        if (units is not None and int(units) > 0) or (
            amount is not None and Decimal(str(amount)) > 0
        ):
            sold.add(sku)
    return sold


def _expected_paid_population(storefront: Storefront) -> set[str]:
    """R8 paid: sold in the trailing 2 years — every ingested window is inside that lookback."""
    sold: set[str] = set()
    for window in _WINDOWS:
        sold |= _sold_in(storefront.report_rows(window))
    return sold


def _expected_free_population(storefront: Storefront) -> set[str]:
    """R8 free: sold in the trailing 30 days — only the 30-day report is inside that lookback."""
    return _sold_in(storefront.report_rows("30d"))


# --- the acceptance flow ----------------------------------------------------------------------
def test_m5_acceptance_flow(wired_app, migrated_instance, monkeypatch):
    engine = migrated_instance.engine
    storefront = Storefront()
    _pin(monkeypatch, storefront)
    client = TestClient(wired_app)

    # --- the instance under test IS a fresh test instance (spec 07 seam) ----------------------
    health = client.get("/health").json()
    assert health["instance"]["is_production_default"] is False
    assert health["database"]["connected"] is True

    _admin_id, csrf = _signup(client, "m5-metrics@app.example")
    store_id = _connect(client, csrf)
    # The paid population lookback (R8) — and, since issue #87, the tier that entitles publishing
    # to the live store at all.
    _set_tier(engine, store_id, "tier_3")
    _map_description(engine, store_id)
    granted = client.post(
        f"/stores/{store_id}/publish/consent",
        json={"consenting_email": STORE_ACCOUNT_EMAIL, "granted_scopes": ["write_products"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert granted.status_code == 201, granted.text

    _ingest_catalog(engine, store_id, storefront)
    by_sku = _pdps_by_sku(engine, store_id)
    assert by_sku, "the catalog ingest produced no SKU-bearing PDPs"

    # === ingest the platform's reports through the mock =======================================
    _run_metrics_ingest(engine, store_id, storefront)

    # === the tracked population resolves per R8 — the PAID tier ===============================
    expected_paid = {by_sku[s] for s in _expected_paid_population(storefront) if s in by_sku}
    tracked = _tracked(engine, store_id)
    assert set(tracked) == expected_paid, "the paid population is not R8's trailing-2-year set"
    assert set(tracked.values()) == {"sold_window"}, "nothing is published through pdpd yet"
    # The paid lookback is wide enough that the fixture's whole catalog sold inside it, which is
    # the honest answer for a 2-year window — the *negative* control for the population rule is
    # the free tier's narrower 30-day window, asserted at the end of this flow.
    assert expected_paid == set(by_sku.values())

    # === edit the PDP (the baseline is captured) and publish ==================================
    main_pdp_id = next(pid for sku, pid in by_sku.items() if _gid_of(engine, pid) == MAIN_GID)
    main_sku = next(sku for sku, pid in by_sku.items() if pid == main_pdp_id)

    live_body = storefront.adapter().read_product(MAIN_GID).description_html or ""
    edited = live_body.replace(
        "fits a wide range of vehicles", "fits a genuinely wide range of vehicles"
    )
    assert edited != live_body, "the fixture changed shape — the edit is a no-op"
    _set_wip(engine, store_id, main_pdp_id, edited)

    published = client.post(
        f"/stores/{store_id}/publish/pdps/{main_pdp_id}", headers={"X-CSRF-Token": csrf}
    )
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "published"

    # The irreplaceable t₀: captured once, at the publish pre-read, from the reports as they stood
    # BEFORE the edit went live. Everything below is measured against this and nothing else.
    with build_sessionmaker(engine)() as db:
        baseline = db.scalar(select(MetricsBaseline).where(MetricsBaseline.pdp_id == main_pdp_id))
        assert baseline is not None, "publishing an edit must capture the pre-edit baseline"
        baseline_snapshot = dict(baseline.snapshot)
    assert baseline_snapshot, "the baseline snapshot is empty — nothing to measure against"

    # === later reports ingest — the platform restates its own numbers =========================
    pre_restate_ids = {w: storefront.report_id(w) for w in _WINDOWS}
    for window in _WINDOWS:
        storefront.transport.restate(window)
    assert storefront.report_id("30d") != pre_restate_ids["30d"], "the restatement did not land"

    _run_metrics_ingest(engine, store_id, storefront)

    # The published SKU is now tracked because pdpd published it — the reason that never expires.
    tracked_after = _tracked(engine, store_id)
    assert tracked_after[main_pdp_id] == "pdpd_published"

    # === the tracker: trailing windows, Δ% vs baseline, version attribution ===================
    published_version_id = _live_version_id(engine, main_pdp_id)

    for window in _WINDOWS:
        listing = client.get(f"/stores/{store_id}/metrics", params={"window": window, "limit": 200})
        assert listing.status_code == 200, listing.text
        rows = {r["pdp_id"]: r for r in listing.json()["rows"]}
        assert str(main_pdp_id) in rows, f"the edited SKU is missing from the {window} tracker"
        row = rows[str(main_pdp_id)]

        report_row = storefront.report_rows(window)[main_sku]

        # --- THE FIDELITY ASSERTION -----------------------------------------------------------
        # Every mirrored figure is the platform's own report reproduced EXACTLY. Revenue keeps its
        # decimal string and its currency (never a float), units and traffic keep their integers.
        # This is the milestone's whole claim, stated as an equality rather than a tolerance.
        assert row["current_source_report_id"] == storefront.report_id(window)

        revenue = row["deltas"]["revenue"]
        assert revenue["current"] == {
            "amount": report_row["revenue"]["amount"],
            "currency_code": report_row["revenue"]["currencyCode"],
        }
        assert row["deltas"]["units"]["current"] == report_row["units"]
        assert row["deltas"]["traffic"]["current"] == report_row["sessions"]

        # --- Δ% vs baseline: the platform's own arithmetic, not pdpd's opinion ----------------
        base_units = baseline_snapshot[window]["units"]
        expected_units_delta = float(
            (
                (Decimal(str(report_row["units"])) - Decimal(str(base_units)))
                / Decimal(str(base_units))
                * 100
            ).quantize(Decimal("0.0001"))
        )
        units = row["deltas"]["units"]
        assert units["baseline"] == base_units
        assert units["state"] == "ok"
        assert units["delta_pct"] == expected_units_delta

        # --- version attribution over the window's trailing interval --------------------------
        attribution = row["attribution"]
        assert attribution["live_version_id"] == str(published_version_id), (
            "the window's numbers are not attributed to the version that was live"
        )
        assert str(published_version_id) in attribution["version_ids"]
        # The interval spans the publish, so pdpd refuses to credit the whole aggregate to one
        # version: it says MIXED and reports the live fractions instead of splitting the number.
        assert attribution["mixed"] is True
        assert attribution["sole_version_id"] is None
        assert len(attribution["segments"]) == len(attribution["version_ids"]) >= 2
        assert sum(s["fraction"] for s in attribution["segments"]) <= 1.0 + 1e-9

    # The per-SKU detail carries all three trailing windows off the same mirror.
    detail = client.get(f"/stores/{store_id}/pdps/{main_pdp_id}/metrics")
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["baseline"]["captured"] is True
    assert [w["window"] for w in body["windows"]] == list(_WINDOWS)
    assert all(w["has_observation"] for w in body["windows"])
    # The honesty record travels with the numbers: what the platform *declared* it could supply.
    assert all("units" in w["supplied_kpis"] for w in body["windows"])

    # === the visibility split is server-side, not UI-absence ==================================
    member_client = TestClient(wired_app)
    member_id, _member_csrf = _signup(member_client, "m5-member@app.example")
    with build_sessionmaker(engine)() as db:
        db.add(
            StoreUser(store_id=uuid.UUID(store_id), user_id=uuid.UUID(member_id), role="regular")
        )
        db.commit()
    assert member_client.get(f"/stores/{store_id}/metrics").status_code == 403
    grant = client.post(
        f"/stores/{store_id}/team/{member_id}/metrics-visibility",
        json={"metrics_visibility": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert grant.status_code == 200, grant.text
    assert member_client.get(f"/stores/{store_id}/metrics").status_code == 200

    # === the free tier: R8's narrower window, and the never-verified paste ====================
    free_store_id, unsold_pdp_id, unsold_sku = _seed_free_store(engine, storefront, by_sku)
    _run_metrics_ingest(engine, free_store_id, storefront, windows=("30d",))

    free_tracked = _tracked(engine, free_store_id)
    free_by_sku = _pdps_by_sku(engine, free_store_id)
    expected_free = {
        free_by_sku[s] for s in _expected_free_population(storefront) if s in free_by_sku
    }
    assert set(free_tracked) == expected_free, "the free population is not R8's trailing-30-day set"
    # The negative control the paid tier could not provide: the narrower window genuinely excludes
    # a SKU, so this rule is not passing by tracking everything.
    assert len(expected_free) < len(free_by_sku), "the free window excluded nothing"
    assert unsold_pdp_id not in free_tracked

    # The merchant copied the clipboard package — and never came back to say they pasted. On the
    # free tier that is the ONLY event pdpd could have attributed, so there is no baseline...
    copied = client.post(
        f"/stores/{free_store_id}/free-publish/pdps/{unsold_pdp_id}/clipboard",
        headers={"X-CSRF-Token": csrf},
    )
    assert copied.status_code == 200, copied.text
    assert copied.json()["blocks"] is False  # the free path warns, it never gates

    with build_sessionmaker(engine)() as db:
        assert (
            db.scalar(select(MetricsBaseline).where(MetricsBaseline.pdp_id == unsold_pdp_id))
            is None
        ), "an unverified paste must never yield a metrics baseline"
        assert not db.scalars(
            select(PdpVersion).where(
                PdpVersion.pdp_id == unsold_pdp_id, PdpVersion.kind == "published"
            )
        ).all(), "an unverified paste must never reach history"

    # ...and the SKU simply is not on the tracker. Not a zero row, not an empty row — absent.
    free_listing = client.get(f"/stores/{free_store_id}/metrics", params={"window": "30d"})
    assert free_listing.status_code == 200, free_listing.text
    free_rows = free_listing.json()["rows"]
    assert str(unsold_pdp_id) not in {r["pdp_id"] for r in free_rows}
    assert unsold_sku not in {r["sku"] for r in free_rows}


# --- fidelity, stated once more at the storage layer -------------------------------------------
def test_the_mirror_stores_exactly_what_the_platform_reported(
    wired_app, migrated_instance, monkeypatch
):
    """No KPI is invented, and none the platform declined to report is stored as a zero.

    The flow test asserts fidelity at the API. This asserts it one layer down, over the *whole*
    ingested corpus, so a surface that happened to round-trip correctly cannot hide a mirror that
    zero-filled underneath it.

    It runs against :class:`PatchyReportTransport` rather than the stock fixture on purpose: the
    zero-fill half of fidelity is only a *claim* unless the platform actually withholds a KPI it
    declared. The stock fixture never does, so this test used to assert it against a condition that
    could not arise (issue #71, F4). Now half of every report's rows arrive without ``sessions``,
    the branch fires on every one of them, and the count below refuses to let it go vacuous again.
    """
    engine = migrated_instance.engine
    transport = PatchyReportTransport(restate_windows=_WINDOWS)
    storefront = Storefront(transport)
    _pin(monkeypatch, storefront)
    client = TestClient(wired_app)

    _admin_id, csrf = _signup(client, "m5-fidelity@app.example")
    store_id = _connect(client, csrf)
    _ingest_catalog(engine, store_id, storefront)
    _run_metrics_ingest(engine, store_id, storefront)

    declared = {
        w: set(storefront.adapter().read_reports(("__none__",), ReportWindow(w)).supplied_kpis)
        for w in _WINDOWS
    }

    with build_sessionmaker(engine)() as db:
        observations = list(
            db.scalars(
                select(MetricsObservation).where(MetricsObservation.store_id == uuid.UUID(store_id))
            )
        )
    assert observations, "the ingest recorded nothing to check"

    #: How many times the "declared but not supplied for this row" branch actually ran. A guard that
    #: never fires proves nothing, so this is asserted non-zero at the end.
    zero_fill_checks = 0

    for obs in observations:
        report_row = storefront.report_rows(obs.window).get(obs.sku)
        assert report_row is not None, f"pdpd mirrored {obs.sku} from a report that has no such row"
        assert obs.source_report_id == storefront.report_id(obs.window)

        for kpi, value in obs.kpis.items():
            assert kpi in declared[obs.window], f"pdpd stored an undeclared KPI: {kpi}"
            if kpi == "revenue":
                assert value == {
                    "amount": report_row["revenue"]["amount"],
                    "currency_code": report_row["revenue"]["currencyCode"],
                }
            else:
                raw = report_row[_RAW_FIELD[kpi]]
                assert value == raw, f"{obs.sku}/{obs.window}/{kpi} was not mirrored"

        # The other half of fidelity: a KPI the platform DECLARED but did not put on this row is
        # ABSENT from the mirror, never a 0. `PatchyReportTransport` withholds `sessions` from half
        # the rows precisely so this branch has something to run on.
        for kpi in declared[obs.window]:
            if report_row.get(_RAW_FIELD[kpi]) is None:
                zero_fill_checks += 1
                assert kpi not in obs.kpis, f"{kpi} was zero-filled instead of left absent"

    # The guard is not vacuous: it ran, on real declared-but-missing KPIs, over real observations.
    assert zero_fill_checks > 0, (
        "the 'never zero-filled' assertion never executed — it is asserting nothing (issue #71 F4)"
    )
    withheld = {w: transport.withheld_skus(w) for w in _WINDOWS}
    assert any(withheld.values()), "the patchy transport withheld nothing — the case is not set up"
    # And the absence is visible from the other side too: the mirrored rows for a withheld SKU
    # genuinely carry no `traffic` key, while a SKU the platform did fill still does.
    by_sku_window = {(o.sku, o.window): o for o in observations}
    checked_pairs = 0
    for window, skus in withheld.items():
        for sku in skus:
            obs = by_sku_window.get((sku, window))
            if obs is None:
                continue  # not in the tracked population — nothing was mirrored, nothing to check
            assert "traffic" not in obs.kpis, f"{sku}/{window} zero-filled a withheld sessions"
            checked_pairs += 1
    assert checked_pairs > 0, "no withheld SKU was in the mirrored population"
    filled = [
        o for o in observations if o.sku not in withheld.get(o.window, set()) and "units" in o.kpis
    ]
    assert filled, "every row was withheld — the negative half of the case is missing"
    assert any("traffic" in o.kpis for o in filled), (
        "no row kept its sessions figure, so 'absent' here would not mean anything"
    )


# --- small readers -----------------------------------------------------------------------------
def _gid_of(engine, pdp_id: uuid.UUID) -> str:
    with build_sessionmaker(engine)() as db:
        return db.get(Pdp, pdp_id).platform_product_id


def _live_version_id(engine, pdp_id: uuid.UUID) -> uuid.UUID:
    """The one version live right now — ADR 0002's chain invariant, read back."""
    with build_sessionmaker(engine)() as db:
        live = db.scalars(
            select(PdpVersion).where(
                PdpVersion.pdp_id == pdp_id,
                PdpVersion.kind.in_(("baseline", "published")),
                PdpVersion.live_until.is_(None),
            )
        ).all()
    assert len(live) == 1, f"expected exactly one live version, found {len(live)}"
    return live[0].id


def _seed_free_store(
    engine, storefront: Storefront, paid_by_sku: dict[str, uuid.UUID]
) -> tuple[str, uuid.UUID, str]:
    """A second, **free-tier** store carrying two real fixture SKUs.

    One sold in the trailing 30 days (so R8's free rule has a positive) and one that is not (the
    SKU the never-verified-paste claim rides on). Both are chosen from the storefront's own
    reports rather than hard-coded, so a fixture regeneration cannot silently invert the case.
    """
    sold_30d = _sold_in(storefront.report_rows("30d"))
    sold_365d = _sold_in(storefront.report_rows("365d"))
    unsold_sku = next(s for s in sorted(sold_365d - sold_30d) if s in paid_by_sku)
    sold_sku = next(s for s in sorted(sold_30d) if s in paid_by_sku)

    with build_sessionmaker(engine)() as db:
        user = db.scalars(select(User).order_by(User.created_at.asc())).first()
        store = Store(
            account_id=user.account_id, platform="shopify", name="Free Store", tier="free"
        )
        db.add(store)
        db.flush()
        db.add(StoreUser(store_id=store.id, user_id=user.id, role="admin"))
        db.add(
            FieldMapping(
                store_id=store.id, pdp_field="description", platform_address="descriptionHtml"
            )
        )

        ids: dict[str, uuid.UUID] = {}
        for sku in (unsold_sku, sold_sku):
            source = db.get(Pdp, paid_by_sku[sku])
            pdp = Pdp(
                store_id=store.id,
                platform_product_id=source.platform_product_id,
                sku=sku,
                title=source.title,
                url=source.url,
            )
            db.add(pdp)
            db.flush()
            ids[sku] = pdp.id

        # A finished option waiting to be copied across — the free path's input.
        db.add(
            WipState(
                store_id=store.id,
                pdp_id=ids[unsold_sku],
                user_id=user.id,
                current_fields={"description": _FREE_CANDIDATE},
                undo_stack=[],
            )
        )
        db.commit()
        return str(store.id), ids[unsold_sku], unsold_sku
