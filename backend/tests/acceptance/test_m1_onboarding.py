"""THE M1 acceptance test — the milestone lens (spec 01 §1/§2, design 04 §A).

The whole of Milestone 1 seen through one end-to-end run, on the product's own isolation seam
(a fresh per-instance Postgres in a throwaway data dir — the "test instance" of spec 07):

    fresh test instance + mock adapter
      → connect (read-scope, identity check passes)
      → ingestion completes
      → identifiers queryable  (the omnibox index)
      → CSS available/stored   (the editor's stylesheet)
      → dimensions learned     (template variants across the catalog)
      → connection proof displayed  (the trust moment)

This is the acceptance flow the issue names, wired to run in CI.

**On this branch vs. after integration.** Connect, ingestion, the identifier index, and the
proof land in units 2–3 (already on ``develop``) and unit 5 (this unit) — those facets are
asserted **hard**. CSS *persistence* and catalog-*dimensions* persistence are unit 4's tables
(``css_template`` / ``catalog_dimensions``, issue #25), which land separately. So this test:

* asserts hard that the **raw material** for CSS and dimensions is available on this branch —
  the mock adapter serves theme CSS and the catalog carries ≥2 template variants — proving the
  milestone's inputs exist end to end today; and
* asserts the **DB persistence** of CSS/dimensions *conditionally*, guarded on the unit-4
  tables being present. Before integration the guard is false (the facet is reported deferred);
  once rebased onto a unit-4-inclusive ``develop`` the tables exist, the guard flips, and the
  persistence assertions run — the worker is given the instance seams (as worker mode is in
  production) so its post-ingest style/dimensions phase persists ``css_template`` /
  ``catalog_dimensions``. The guarded facets are announced (never silently skipped) so a
  reviewer sees exactly what was proven.
"""

from __future__ import annotations

import warnings

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select

from pdpd.adapters.normalized import ReportWindow
from pdpd.adapters.shopify.adapter import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.jobs import Job
from pdpd.db.session import build_sessionmaker
from pdpd.workers.runtime import Worker

pytestmark = pytest.mark.acceptance


def _signup(client: TestClient, email: str = "founder@app.example") -> str:
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return r.json()["csrf_token"]


def _drain_ingest(engine, seams) -> int:
    """Run the worker to completion; return how many jobs it processed.

    The worker is given the instance's seams (blobs + model) so it runs exactly as worker mode
    does in production (:func:`pdpd.workers.runtime.run_worker`): after a full ingest succeeds it
    learns the store's CSS + template + dimensions map (unit 4), persisting ``css_template`` and
    ``catalog_dimensions``. Without seams that phase is off and those tables stay empty.
    """
    worker = Worker(engine, seams=seams)
    processed = 0
    # A bounded loop — a single connect enqueues one ingest job; the cap guards a runaway.
    for _ in range(50):
        if not worker.run_once():
            break
        processed += 1
    return processed


def test_m1_acceptance_flow(wired_app, migrated_instance):
    engine = migrated_instance.engine
    client = TestClient(wired_app)

    # --- the instance under test IS a fresh test instance (spec 07 seam) --------------------
    health = client.get("/health").json()
    assert health["instance"]["is_production_default"] is False  # never the production dir
    assert health["database"]["connected"] is True

    # --- connect: read-scope OAuth + identity check + proof ---------------------------------
    csrf = _signup(client)
    connected = client.post(
        "/connect/read",
        json={
            "platform": "shopify",
            "consenting_email": STORE_ACCOUNT_EMAIL,
            "granted_scopes": ["read_products"],
            "shop_domain": "fixture-parts.myshopify.com",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert connected.status_code == 201, connected.text
    body = connected.json()
    store_id = body["store_id"]

    # FACET — connection proof displayed (the trust moment; spec 01 §1 step 3).
    proof = body["proof"]
    assert proof["available"] is True
    assert proof["kind"] == "revenue_best_seller"  # Shopify's rich-report top rung
    assert proof["product_title"]  # a real best-seller PDP is named to the user
    assert proof["sku"]
    # And it re-fetches for a resumed wizard.
    assert client.get("/connect/session/proof").json()["kind"] == "revenue_best_seller"

    # --- ingestion completes ----------------------------------------------------------------
    assert _drain_ingest(engine, migrated_instance.seams) == 1  # exactly the one connect ingest job

    ingestion = client.get(f"/catalog/{store_id}/ingestion").json()
    assert ingestion["state"] == "succeeded"  # FACET — ingestion completes
    assert ingestion["items_upserted"] > 0

    maker = build_sessionmaker(engine)
    with maker() as db:
        job = db.scalar(select(Job).where(Job.store_id == store_id, Job.kind == "ingest"))
        assert job.state == "succeeded" and job.progress["phase"] == "done"

        # FACET — identifiers queryable (the omnibox index is populated).
        pdp_count = db.scalar(select(func.count()).select_from(Pdp).where(Pdp.store_id == store_id))
        assert pdp_count == ingestion["items_upserted"]
        rows = db.scalars(select(Pdp).where(Pdp.store_id == store_id)).all()
        assert any(r.sku for r in rows)  # SKUs indexed
        assert any(r.url for r in rows)  # storefront URLs indexed
        assert any(r.upc for r in rows)  # UPC/barcode indexed

    # --- CSS + dimensions: raw material present on this branch (hard) -----------------------
    adapter = MockShopifyAdapter()

    # FACET (input) — the editor's stylesheet is served by the connection (spec 01 §2.3).
    css = adapter.read_theme_css()
    assert css.available is True and css.stylesheets, "CSS must be readable for the editor"

    # FACET (input) — template/CSS variants exist across the catalog (spec 01 §2.4, the
    # dimensions the agent learns). The fixture store carries ≥2 template variants.
    signals: set[str | None] = set()
    cursor: str | None = None
    while True:
        page = adapter.list_catalog(cursor)
        for item in page.items:
            signals.add(adapter.read_product(item.platform_product_id).template_signal)
        if page.next_cursor is None:
            break
        cursor = page.next_cursor
    assert len({s for s in signals}) >= 2, "the catalog must carry ≥2 template variants"

    # And the reporting the proof rides on is present (revenue-by-SKU, 90-day).
    skus = tuple(r.sku for r in rows if r.sku)
    report = adapter.read_reports(skus, ReportWindow.DAYS_90)
    assert report.rows, "revenue-by-SKU reporting must answer for the proof"

    # --- CSS + dimensions: DB persistence, guarded on unit 4's tables -----------------------
    insp = inspect(engine)
    deferred: list[str] = []

    if insp.has_table("css_template"):
        with engine.connect() as conn:
            css_rows = conn.execute(
                select(func.count()).select_from(_table(engine, "css_template"))
            ).scalar()
        assert css_rows and css_rows > 0, "CSS must be stored once unit 4's css_template lands"
    else:
        deferred.append("CSS persistence (css_template — unit 4 / issue #25)")

    if insp.has_table("catalog_dimensions"):
        with engine.connect() as conn:
            dim_rows = conn.execute(
                select(func.count()).select_from(_table(engine, "catalog_dimensions"))
            ).scalar()
        assert dim_rows and dim_rows > 0, "dimensions must be learned once unit 4 lands"
    else:
        deferred.append("dimensions persistence (catalog_dimensions — unit 4 / issue #25)")

    if deferred:
        warnings.warn(
            "M1 acceptance: connect + ingest + identifiers + proof asserted; "
            "CSS/dimensions inputs asserted; DB-persistence facets deferred pending "
            "integration: " + "; ".join(deferred),
            stacklevel=1,
        )


def _table(engine, name):
    """A lightweight reflected table for a COUNT(*), used only when the table is present."""
    import sqlalchemy as sa

    md = sa.MetaData()
    return sa.Table(name, md, autoload_with=engine)
