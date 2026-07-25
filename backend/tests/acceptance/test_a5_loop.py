"""THE A5 acceptance loop — the release-gate lens, end to end (spec 09 §6; planning 01 §7; #114).

This is M11's capstone: not another per-milestone slice, but the **one continuous loop** a single
store lives from first connect to a batch revert, driven over the real app + a real per-instance
Postgres, on **all four (path × platform) combinations** —

    (free | paid) × (shopify | bigcommerce)

— with the factory-fresh **test instance running beside a second instance** the whole time
(spec 07's side-by-side requirement is *itself* asserted here, not assumed), and a **database-row**
assertion at every station:

    side-by-side proof
      → connect (read scope, identity check, proof)
      → omnibox resolve (the pasted URL loads; a foreign URL is refused)
      → single-PDP edit (an NL turn over the stub, then undo)
      → PUBLISH — the path splits here and only here:
          paid: connected write  → a `pdpd_push` version, predecessor closed, read-back real
          free: clipboard + "now check" → a `verified_paste` version (the only way free reaches
                history)
      → judge (tier-1 decides it, ZERO model calls — counted at the stub)
      → version history (append-only, exactly one live version at any instant, temporal query, diff)
      → metrics baseline (captured at the publish pre-read; the tracker mirrors the platform)
      → one bulk run with staged rollout
          paid: evidence gate blocks → hand-verified exemplar → derived buckets → forecast →
                start → **stop between buckets** → resume to completion → exactly one credit event
                per published page, append-only versions, review bucket, judge escalation ≤ 5%
          free: the capability gate **refuses** the run open (bulk is paid; issue #87) — the honest
                free-tier boundary, proven on rows (no run, nothing billed)
      → an external-source watch (subscribe the add-on, bind a source, place a watch, a changed
        source **drafts and notifies but never auto-publishes**)
      → a mobile revert (over the `X-PDPD-Surface: mobile` scope)
          paid: the whole bulk run is reverted from the phone — every page appends a `revert_of`
                version, zero credit debits, media pdpd added untouched
          free: the mobile viewer reads; a platform-write revert **degrades to the write-consent
                moment** (402) — free never wrote to the store, so it cannot re-push (the boundary)

Ry's own run against the **live test stores remains the human release gate** (planning 01 §7,
summary 06 A5); this automated drive is the build's proof of readiness, not a replacement for it.

The per-milestone acceptance files (``test_m1..m10``) are the building blocks; each already pins its
own guarantees with its own counterfactuals. What is NEW here — and what the M11 report records
counterfactuals for — is the **continuity**: one store carries an append-only, metered
history across every station without a seam leaking, on both economic paths and both platforms.
No network egress exists anywhere in this file, and no live key (LLM = stub; platform = mock;
Stripe = test mode).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from conftest import make_config, set_store_tier
from pdpd.adapters.bigcommerce import MockBigCommerceAdapter, MockBigCommerceTransport
from pdpd.adapters.bigcommerce.fixtures.generate import STORE_ACCOUNT_EMAIL as BC_EMAIL
from pdpd.adapters.normalized import MappedFieldWrite, PdpField
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL as SHOPIFY_EMAIL
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.billing import pricing
from pdpd.catalog.scan import normalize_template_signal
from pdpd.db.models.bulk import BulkPageOutcome, BulkRun
from pdpd.db.models.catalog import CssTemplate, FieldMapping, Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.identity import User
from pdpd.db.models.media import MediaItem
from pdpd.db.models.metrics import MetricsBaseline
from pdpd.db.models.money import METER_DEBIT, CreditLedgerEntry
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.runtime import bring_up, tear_down
from pdpd.seams.model_gateway import StubModelGateway
from pdpd.workers.metrics import run_metrics_ingest
from pdpd.workers.queue import ensure_metrics_job
from pdpd.workers.runtime import Worker

pytestmark = pytest.mark.acceptance

# NFR D2 (planning 01 §5): tier 1 resolves ≥95% of a bulk run's pages with no model call.
D2_TIER1_ONLY_FLOOR = 0.95
_CLEAN_FROM = "fits a wide range of vehicles"
_CLEAN_TO = "fits a genuinely wide range of vehicles"


# =================================================================================================
# The platform seam — everything the loop differs by, in one place.
# =================================================================================================
class CountingGateway:
    """The deterministic stub, wrapped so a run can COUNT real model calls (the judge lens)."""

    def __init__(self) -> None:
        self._inner = StubModelGateway()
        self.calls = 0

    def complete(self, prompt: str, *, system: str | None = None):
        self.calls += 1
        return self._inner.complete(prompt, system=system)


class ShopifyStore:
    platform = "shopify"
    account_email = SHOPIFY_EMAIL
    read_scopes = ["read_products"]
    write_scopes = ["write_products"]
    shop_domain = "fixture-parts.myshopify.com"
    public_base_url = "https://fixture-parts.example.com"
    desc_address = "descriptionHtml"
    proof_kind = "revenue_best_seller"

    def __init__(self) -> None:
        self.transport = MockShopifyTransport()

    @staticmethod
    def gid(n: int) -> str:
        return f"gid://shopify/Product/{n}"

    def build(self, platform: str, budget=None):
        assert platform == "shopify"
        return MockShopifyAdapter(budget, transport=self.transport)

    def adapter(self) -> MockShopifyAdapter:
        return MockShopifyAdapter(transport=self.transport)

    def set_mangling(self) -> None:
        self.transport = MockShopifyTransport(mangle=True)

    def honest(self) -> None:
        self.transport = MockShopifyTransport()


class BigCommerceStore:
    platform = "bigcommerce"
    account_email = BC_EMAIL
    read_scopes = ["store_v2_products_read_only"]
    write_scopes = ["store_v2_products"]
    shop_domain = "store-fixture01.mybigcommerce.com"
    public_base_url = "https://shop.aicoaching.wolfpackfixture.example"
    desc_address = "description"
    proof_kind = "units_best_seller"

    def __init__(self) -> None:
        self.transport = MockBigCommerceTransport()

    @staticmethod
    def gid(n: int) -> str:
        return str(n)

    def build(self, platform: str, budget=None):
        assert platform == "bigcommerce"
        return MockBigCommerceAdapter(budget, transport=self.transport)

    def adapter(self) -> MockBigCommerceAdapter:
        return MockBigCommerceAdapter(transport=self.transport)

    def set_mangling(self) -> None:
        self.transport = MockBigCommerceTransport(mangle=True)

    def honest(self) -> None:
        self.transport = MockBigCommerceTransport()


def _store_kit(platform: str):
    return ShopifyStore() if platform == "shopify" else BigCommerceStore()


def _pin(monkeypatch, storefront) -> None:
    """Point every route that reaches the platform at the ONE storefront under test.

    ``build_adapter`` mints a fresh adapter (and fresh fixture state) per call — correct in
    production, wrong for a lifecycle run where a page a station published has to still be published
    when the next station reads it. Pinning makes every route see the single store a merchant has.
    """
    for module in ("publish", "free_publish", "revert", "bulk", "group_rules"):
        monkeypatch.setattr(f"pdpd.app.routers.{module}.build_adapter", storefront.build)


def _live(storefront, gid: str) -> str:
    return storefront.adapter().read_product(gid).description_html or ""


# =================================================================================================
# Small HTTP + DB helpers (mirroring the per-milestone acceptance files).
# =================================================================================================
def _signup(client: TestClient, email: str) -> str:
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return r.json()["csrf_token"]


def _connect(client: TestClient, csrf: str, kit) -> dict:
    r = client.post(
        "/connect/read",
        json={
            "platform": kit.platform,
            "consenting_email": kit.account_email,
            "granted_scopes": kit.read_scopes,
            "shop_domain": kit.shop_domain,
            "public_base_url": kit.public_base_url,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _map_description(engine, store_id: str, address: str) -> None:
    with build_sessionmaker(engine)() as db:
        db.add(
            FieldMapping(
                store_id=uuid.UUID(store_id), pdp_field="description", platform_address=address
            )
        )
        db.commit()


def _seed_css(engine, blobs, store_id: str) -> None:
    with build_sessionmaker(engine)() as db:
        db.add(
            CssTemplate(
                store_id=uuid.UUID(store_id),
                source="api",
                content_hash=blobs.put(
                    b".product__description{color:#111}.pdp-note{font-size:14px}"
                ),
                variant_signature="fixture-variant",
            )
        )
        db.commit()


def _seed_pdp(engine, store_id: str, storefront, gid: str, *, wip: str | None = None) -> str:
    """Seed one PDP whose baseline **is** its live description — the post-ingestion state."""
    product = storefront.adapter().read_product(gid)
    live = product.description_html or ""
    sid = uuid.UUID(store_id)
    with build_sessionmaker(engine)() as db:
        user_id = db.scalar(select(User.id))
        pdp = Pdp(
            store_id=sid,
            platform_product_id=gid,
            sku=product.identifiers.sku or gid.rsplit("/", 1)[-1],
            title=product.identifiers.title,
            url=product.identifiers.url,
            upc=product.identifiers.upc,
            template_ref=normalize_template_signal(product.template_signal),
        )
        db.add(pdp)
        db.flush()
        db.add(
            PdpVersion(
                store_id=sid,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": live}),
                fields={"description": live},
                kind="baseline",
                provenance="pdpd_push",
            )
        )
        if wip is not None:
            db.add(
                WipState(
                    store_id=sid,
                    pdp_id=pdp.id,
                    user_id=user_id,
                    current_fields={"description": wip},
                    undo_stack=[],
                )
            )
        db.commit()
        return str(pdp.id)


def _set_wip(engine, store_id: str, pdp_id: str, body: str) -> None:
    sid, pid = uuid.UUID(store_id), uuid.UUID(pdp_id)
    with build_sessionmaker(engine)() as db:
        user_id = db.scalar(select(User.id))
        wip = db.scalar(select(WipState).where(WipState.pdp_id == pid))
        if wip is None:
            db.add(
                WipState(
                    store_id=sid,
                    pdp_id=pid,
                    user_id=user_id,
                    current_fields={"description": body},
                    undo_stack=[],
                )
            )
        else:
            wip.current_fields = {"description": body}
        db.commit()


def _versions(engine, pdp_id: str) -> list[PdpVersion]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(PdpVersion)
                .where(PdpVersion.pdp_id == uuid.UUID(pdp_id))
                .order_by(PdpVersion.live_from.asc(), PdpVersion.created_at.asc())
            )
        )


def _meter_debits(engine, store_id: str) -> list[CreditLedgerEntry]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(CreditLedgerEntry).where(
                    CreditLedgerEntry.store_id == uuid.UUID(store_id),
                    CreditLedgerEntry.kind == METER_DEBIT,
                )
            )
        )


def _assert_one_live_at_every_instant(rows: list[PdpVersion]) -> None:
    chain = [v for v in rows if v.kind in ("baseline", "published")]
    assert chain, "a changed page must have a chain"
    for earlier, later in zip(chain, chain[1:], strict=False):
        assert earlier.live_until is not None, f"{earlier.id} never closed — two live at once"
        assert earlier.live_until == later.live_from, f"gap/overlap at {earlier.id}"
    assert chain[-1].live_until is None, "the newest version must be the live one"


def _outcomes(engine, run_id: str) -> dict[uuid.UUID, BulkPageOutcome]:
    with build_sessionmaker(engine)() as db:
        rows = db.scalars(
            select(BulkPageOutcome).where(BulkPageOutcome.bulk_run_id == uuid.UUID(run_id))
        ).all()
        for row in rows:
            db.expunge(row)
        return {row.pdp_id: row for row in rows}


def _versions_of_run(engine, run_id: str, pdp_id: uuid.UUID) -> list[PdpVersion]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(PdpVersion).where(
                    PdpVersion.pdp_id == pdp_id, PdpVersion.bulk_run_id == uuid.UUID(run_id)
                )
            )
        )


def _run_debits(engine, run_id: str) -> list[CreditLedgerEntry]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(CreditLedgerEntry).where(
                    CreditLedgerEntry.bulk_run_id == uuid.UUID(run_id),
                    CreditLedgerEntry.kind == METER_DEBIT,
                )
            )
        )


def _pdp_count(engine, store_id: str) -> int:
    with build_sessionmaker(engine)() as db:
        return db.scalar(
            select(func.count()).select_from(Pdp).where(Pdp.store_id == uuid.UUID(store_id))
        )


def _drop_pending_jobs(engine, store_id: str, *, kind: str) -> None:
    """Take pending jobs of one kind off the queue, so a worker claims the job under test."""
    from pdpd.db.models.jobs import Job

    with build_sessionmaker(engine)() as db:
        for job in db.scalars(
            select(Job).where(
                Job.store_id == uuid.UUID(store_id), Job.kind == kind, Job.state == "pending"
            )
        ):
            db.delete(job)
        db.commit()


def _run_metrics_ingest(engine, store_id: str, storefront, windows) -> None:
    from pdpd.db.models.jobs import Job

    with build_sessionmaker(engine)() as db:
        job = ensure_metrics_job(
            db, store_id=uuid.UUID(store_id), payload={"windows": list(windows)}
        )
        db.commit()
        outcome = run_metrics_ingest(db, db.get(Job, job.id), storefront.adapter())
        assert outcome.state == "succeeded", outcome


@dataclass
class LoopState:
    store_id: str
    csrf: str
    edit_pdp: str
    edit_gid: str
    bulk_run_id: str | None = None
    bulk_pdp_ids: dict[str, str] | None = None


# =================================================================================================
# The bystander: spec 07's side-by-side, asserted rather than assumed.
# =================================================================================================
def _bystander_up(tmp_path):
    """A second, factory-fresh instance brought up BESIDE the loop's — with its own probe datum.

    Returns ``(runtime, config)``; the caller asserts it stays running and untouched while the whole
    A5 loop runs on the primary, and tears it down at the end. This is the spec 07 requirement made
    part of the acceptance: two data directories, two port sets, running at once, isolated.
    """
    from pdpd.db.migrate import upgrade_to_head

    config = make_config(tmp_path / "bystander")
    runtime = bring_up(config)
    password = runtime.seams.secrets.get_or_create("pg_superuser_password")
    upgrade_to_head(config, password)
    with runtime.engine.begin() as conn:
        conn.execute(text("CREATE TABLE bystander_probe (v text)"))
        conn.execute(text("INSERT INTO bystander_probe VALUES ('bystander-only')"))
    return runtime, config


def _assert_bystander_untouched(runtime, primary_config) -> None:
    assert runtime.cluster.is_running(), "the bystander instance died while the loop ran beside it"
    with runtime.engine.connect() as conn:
        assert (
            conn.execute(text("SELECT v FROM bystander_probe")).scalar_one() == "bystander-only"
        ), "the bystander's data changed while the loop ran"
    assert runtime.config.data_dir != primary_config.data_dir
    assert runtime.config.db_port != primary_config.db_port
    assert runtime.config.app_port != primary_config.app_port


# =================================================================================================
# THE LOOP.
# =================================================================================================
@pytest.mark.parametrize("path", ["paid", "free"])
@pytest.mark.parametrize("platform", ["shopify", "bigcommerce"])
def test_a5_loop(path, platform, wired_app, migrated_instance, monkeypatch, tmp_path):
    engine = migrated_instance.engine
    seams = migrated_instance.seams
    kit = _store_kit(platform)
    _pin(monkeypatch, kit)
    gateway = CountingGateway()
    wired_app.state.seams = replace(seams, model=gateway)
    live_seams = wired_app.state.seams
    client = TestClient(wired_app)
    paid = path == "paid"

    # === STATION 0: SIDE-BY-SIDE — a second instance is up BESIDE this one the whole run =========
    bystander, bystander_config = _bystander_up(tmp_path)
    try:
        assert migrated_instance.cluster.is_running() and bystander.cluster.is_running()
        assert migrated_instance.config.data_dir != bystander.config.data_dir
        assert migrated_instance.config.db_port != bystander.config.db_port

        # The instance under test IS a fresh test instance (spec 07 seam) — real data untouched.
        health = client.get("/health").json()
        assert health["instance"]["is_production_default"] is False
        assert health["database"]["connected"] is True

        st = _drive_loop(client, wired_app, engine, live_seams, kit, gateway, paid)

        # === STATION 0 (closing): the bystander is untouched by everything the loop just did ======
        _assert_bystander_untouched(bystander, migrated_instance.config)

        # Store tenancy end to end: every version, PDP and ledger row the loop wrote belongs to the
        # one store it created — the tenant boundary held across every station.
        _assert_single_tenant(engine, st.store_id)
    finally:
        tear_down(bystander)


def _drive_loop(client, wired_app, engine, seams, kit, gateway, paid: bool) -> LoopState:
    email = f"a5-{kit.platform}-{'paid' if paid else 'free'}@app.example"
    csrf = _signup(client, email)

    # === STATION 1: CONNECT (read scope, identity check, proof) ===================================
    connected = _connect(client, csrf, kit)
    store_id = connected["store_id"]
    proof = connected["proof"]
    assert proof["available"] is True
    assert proof["kind"] == kit.proof_kind, "the connection proof degraded/differs by platform"
    assert proof["product_title"], "a real best-seller PDP is named to the merchant"

    with build_sessionmaker(engine)() as db:
        from pdpd.db.models.identity import Store

        store = db.get(Store, uuid.UUID(store_id))
        assert store.platform == kit.platform
        assert store.tier == "free", "every store is born free (issue #87)"

    _map_description(engine, store_id, kit.desc_address)
    _seed_css(engine, seams.blobs, store_id)

    if paid:
        set_store_tier(engine, store_id, "tier_1")  # platform publish + bulk are paid capabilities
        granted = client.post(
            f"/stores/{store_id}/publish/consent",
            json={"consenting_email": kit.account_email, "granted_scopes": kit.write_scopes},
            headers={"X-CSRF-Token": csrf},
        )
        assert granted.status_code == 201 and granted.json()["scope"] == "write"

    # === STATION 2 + 3: OMNIBOX RESOLVE and the SINGLE-PDP EDIT ===================================
    edit_gid = kit.gid(1021)
    live_body = _live(kit, edit_gid)
    edit_pdp = _seed_pdp(engine, store_id, kit, edit_gid, wip=live_body)

    resolved = client.get(
        f"/stores/{store_id}/omnibox/resolve", params={"url": _live_url(kit, edit_gid)}
    ).json()
    assert resolved["outcome"] == "loaded"
    assert resolved["pdp"]["pdp_id"] == edit_pdp, "the pasted URL loaded the wrong PDP"
    foreign = client.get(
        f"/stores/{store_id}/omnibox/resolve",
        params={"url": "https://someone-elses-store.example.com/products/x"},
    ).json()
    assert foreign["outcome"] == "refused", "the plagiarism gate let a foreign URL through"

    # The NL turn over the stub: an edit the merchant drives, then an undo. (The publish below runs
    # a controlled clean rewrite so the judge outcome is deterministic — every milestone acceptance
    # file does this; here it keeps the *edit* station real while the *publish* station is pinned.)
    load = client.get(f"/stores/{store_id}/editor/pdps/{edit_pdp}/load")
    assert load.status_code == 200 and load.json()["version_kind"] == "baseline"
    turn = client.post(
        f"/stores/{store_id}/editor/pdps/{edit_pdp}/turn",
        json={"prompt": "make the opening punchier"},
        headers={"X-CSRF-Token": csrf},
    )
    assert turn.status_code == 200 and _sse_complete(turn.text)["status"] == "applied"
    undo = client.post(
        f"/stores/{store_id}/editor/pdps/{edit_pdp}/undo", headers={"X-CSRF-Token": csrf}
    ).json()
    assert undo["undone"] is True and undo["body"] == load.json()["body"]

    # A metrics ingest BEFORE the publish, so the publish pre-read has a real baseline to capture.
    _run_metrics_ingest(engine, store_id, kit, ("30d", "90d", "365d"))

    candidate = live_body.replace(_CLEAN_FROM, _CLEAN_TO)
    assert candidate != live_body, "the fixture changed shape — the edit is a no-op"
    _set_wip(engine, store_id, edit_pdp, candidate)

    # === STATION 4 + 5: PUBLISH and JUDGE — the path splits here, and only here ===================
    calls_before = gateway.calls
    if paid:
        published = client.post(
            f"/stores/{store_id}/publish/pdps/{edit_pdp}", headers={"X-CSRF-Token": csrf}
        )
        assert published.status_code == 200, published.text
        body = published.json()
        assert body["status"] == "published" and body["judge_outcome"] == "pass"
        assert body["snapshot_ref"] is not None, "the pre-read whole page was not snapshotted"
        rows = _versions(engine, edit_pdp)
        assert [v.kind for v in rows] == ["baseline", "published"]
        assert rows[-1].provenance == "pdpd_push"
        # The write actually landed on the pinned storefront — the read-back was real.
        assert _CLEAN_TO.split()[1] in _live(kit, edit_gid)  # "genuinely"
    else:
        clip = client.post(
            f"/stores/{store_id}/free-publish/pdps/{edit_pdp}/clipboard",
            headers={"X-CSRF-Token": csrf},
        )
        assert clip.status_code == 200 and clip.json()["blocks"] is False  # free warns, never gates
        assert clip.json()["report"]["outcome"] == "pass"
        # The merchant pastes it into their own admin — pdpd is not in this step.
        kit.adapter().write_fields(
            edit_gid,
            (
                MappedFieldWrite(
                    field=PdpField.DESCRIPTION,
                    platform_address=kit.desc_address,
                    value=clip.json()["clipboard"]["content"],
                ),
            ),
        )
        checked = client.post(
            f"/stores/{store_id}/free-publish/pdps/{edit_pdp}/check", headers={"X-CSRF-Token": csrf}
        )
        assert checked.status_code == 200 and checked.json()["status"] == "verified"
        rows = _versions(engine, edit_pdp)
        assert [v.kind for v in rows] == ["baseline", "published"]
        assert rows[-1].provenance == "verified_paste", "free reached history any other way"

    # JUDGE: the clean page was decided by tier 1 alone — ZERO model calls (the economics lens).
    assert gateway.calls == calls_before, (
        f"a clean page escalated to the model tier {gateway.calls - calls_before} time(s)"
    )
    from pdpd.db.models.judge import JudgeReport

    with build_sessionmaker(engine)() as db:
        report = db.get(JudgeReport, rows[-1].judge_report_ref)
        assert report is not None and report.tier_reached == 1 and report.outcome == "pass"

    # === STATION 6: VERSION HISTORY — append-only, one live, temporal, diff =======================
    _assert_one_live_at_every_instant(_versions(engine, edit_pdp))
    history = client.get(f"/stores/{store_id}/pdps/{edit_pdp}/versions").json()
    assert [v["kind"] for v in history] == ["published", "baseline"]
    assert [v["is_live"] for v in history] == [True, False]
    baseline_id, published_id = str(rows[0].id), str(rows[-1].id)
    diff = client.get(
        f"/stores/{store_id}/pdps/{edit_pdp}/versions/diff",
        params={"from": baseline_id, "to": published_id},
    ).json()
    assert diff["changed_fields"] == ["description"]
    at = rows[-1].live_from + _one_ms()
    live_at = client.get(
        f"/stores/{store_id}/pdps/{edit_pdp}/versions/live-at", params={"at": at.isoformat()}
    ).json()
    assert live_at["version_id"] == published_id, "the temporal query named the wrong live version"

    # === STATION 7: METRICS BASELINE — captured at the publish pre-read, and the tracker mirrors ==
    with build_sessionmaker(engine)() as db:
        baseline = db.scalar(
            select(MetricsBaseline).where(MetricsBaseline.pdp_id == uuid.UUID(edit_pdp))
        )
        assert baseline is not None, "publishing an edit must capture the pre-edit baseline"
        assert baseline.snapshot, "the baseline snapshot is empty — nothing to measure against"
    _run_metrics_ingest(engine, store_id, kit, ("30d", "90d", "365d"))
    tracker = client.get(f"/stores/{store_id}/metrics", params={"window": "30d", "limit": 200})
    assert tracker.status_code == 200
    tracked = {r["pdp_id"] for r in tracker.json()["rows"]}
    assert edit_pdp in tracked, "a page published through pdpd must always be tracked (R8)"

    st = LoopState(store_id=store_id, csrf=csrf, edit_pdp=edit_pdp, edit_gid=edit_gid)

    # === STATION 8: ONE BULK RUN WITH STAGED ROLLOUT (paid) / THE FREE BOUNDARY (free) ============
    if paid:
        _paid_bulk_station(client, engine, seams, kit, st)
    else:
        _free_bulk_boundary(client, engine, st)

    # === STATION 9: AN EXTERNAL-SOURCE WATCH — drafts and notifies, never auto-publishes ==========
    _watch_station(client, wired_app, engine, kit, st)

    # === STATION 10: A MOBILE REVERT ==============================================================
    if paid:
        _paid_mobile_revert(client, engine, seams, kit, st)
    else:
        _free_mobile_boundary(client, engine, st)

    return st


# --- STATION 8 (paid): the staged rollout ---------------------------------------------------------
def _paid_bulk_station(client, engine, seams, kit, st: LoopState) -> None:
    headers = {"X-CSRF-Token": st.csrf}
    store_id = st.store_id

    # The connect flow enqueued an ingest job; drop it so the bulk worker below claims the bulk job,
    # not a full re-ingest of the fixture catalog (M6 does the same for the same reason).
    _drop_pending_jobs(engine, store_id, kind="ingest")

    # A small, controllable corpus seeded post-ingestion, disjoint from the single-PDP edit page
    # (already in the catalog). Odd fixture ids are the default template on both platforms; the even
    # ones carry the builder/custom variant → a real review bucket.
    exemplar_gid = kit.gid(1033)
    work_ns = [n for n in range(1001, 1032, 2) if n not in (1021, 1033)]
    mismatch_gid = kit.gid(1002)
    all_gids = [exemplar_gid, *[kit.gid(n) for n in work_ns], mismatch_gid]
    pdp_ids = {gid: _seed_pdp(engine, store_id, kit, gid) for gid in all_gids}
    live_before = {gid: _live(kit, gid) for gid in all_gids}

    # The catalog rule snapshots EVERY PDP the store holds — the corpus above plus the single-PDP
    # edit page. That page is already live with pdpd's copy, so the run treats it as one more page;
    # the assertions below read the snapshot size back rather than hard-coding a count.
    total_pages = _pdp_count(engine, store_id)
    assert total_pages == len(all_gids) + 1, "the store's catalog is not the seeded corpus + edit"

    autosaved = client.put(
        f"/stores/{store_id}/bulk/autosave", json={"rule": {"kind": "catalog"}}, headers=headers
    )
    assert autosaved.status_code == 200 and autosaved.json()["snapshot_size"] == total_pages
    named = client.post(
        f"/stores/{store_id}/bulk/saved-actions", json={"label": "A5 refresh"}, headers=headers
    )
    assert named.status_code == 201, named.text
    opened = client.post(
        f"/stores/{store_id}/bulk-runs",
        json={"saved_bulk_action_id": named.json()["id"]},
        headers=headers,
    )
    assert opened.status_code == 201 and opened.json()["state"] == "pending_evidence"
    run_id = opened.json()["id"]

    # THE EVIDENCE GATE BLOCKS FAN-OUT — the server refuses, and nothing is touched.
    refused = client.post(f"/stores/{store_id}/bulk-runs/{run_id}/start", headers=headers)
    assert refused.status_code == 409, refused.text
    assert _outcomes(engine, run_id) == {}, "a run behind the evidence gate touched a page"

    # The merchant takes ONE page to the live site by hand — the run's evidence.
    exemplar_pdp = pdp_ids[exemplar_gid]
    approved_body = live_before[exemplar_gid] + "<p>Free returns for thirty days.</p>"
    _set_wip(engine, store_id, exemplar_pdp, approved_body)
    hand = client.post(f"/stores/{store_id}/publish/pdps/{exemplar_pdp}", headers=headers)
    assert hand.status_code == 200 and _live(kit, exemplar_gid) == approved_body
    evidenced = client.post(
        f"/stores/{store_id}/bulk-runs/{run_id}/evidence",
        json={"exemplar_version_id": hand.json()["version_id"], "approved": True},
        headers=headers,
    )
    assert evidenced.status_code == 200 and evidenced.json()["state"] == "approved"

    # buckets: DERIVED by pdpd; a staged rollout needs >1 stage, partitioning the set.
    derived = client.post(f"/stores/{store_id}/bulk-runs/{run_id}/buckets", headers=headers)
    assert derived.status_code == 200, derived.text
    plan = derived.json()
    assert len(plan["buckets"]) >= 2, "a staged rollout needs more than one stage"
    assert sum(b["size"] for b in plan["buckets"]) == total_pages, "buckets partition the set"

    # the forecast is the meter's own function over the plan.
    forecast = client.get(f"/stores/{store_id}/bulk-runs/{run_id}/forecast").json()
    assert forecast["evidence_page_excluded"] is True
    assert forecast["forecast_micros"] == pricing.charge_micros(
        pricing.TIER_1, forecast["billable_pages"]
    )

    # start → STOP BETWEEN BUCKETS → resume to completion.
    started = client.post(f"/stores/{store_id}/bulk-runs/{run_id}/start", headers=headers)
    assert started.status_code == 200 and started.json()["state"] == "running"
    worker = Worker(engine, seams=seams, adapter_factory=kit.build)
    assert worker.run_once() is True
    mid = client.get(f"/stores/{store_id}/bulk-runs/{run_id}").json()
    assert mid["state"] == "paused_between_buckets", "the run did not stop for the merchant's look"
    assert 0 < len(_outcomes(engine, run_id)) < total_pages, "one claim ran more than one bucket"
    for _ in range(20):
        state = client.get(f"/stores/{store_id}/bulk-runs/{run_id}").json()["state"]
        if state in ("done", "stopped_at_cap", "failed"):
            break
        assert state == "paused_between_buckets", state
        cont = client.post(f"/stores/{store_id}/bulk-runs/{run_id}/continue", headers=headers)
        assert cont.status_code == 200 and worker.run_once() is True
    assert client.get(f"/stores/{store_id}/bulk-runs/{run_id}").json()["state"] == "done"

    # EXACTLY ONE credit event per published page; append-only; nothing double-billed.
    outcomes = _outcomes(engine, run_id)
    published = [p for p, o in outcomes.items() if o.outcome == "published"]
    assert published, "the run published nothing"
    for pdp_id in published:
        assert len(_versions_of_run(engine, run_id, pdp_id)) <= 1, f"{pdp_id} published twice"
    debits = _run_debits(engine, run_id)
    assert len({d.version_id for d in debits}) == len(debits), "a version was billed twice"
    recon = client.get(f"/stores/{store_id}/bulk-runs/{run_id}/reconciliation").json()
    assert recon["agrees"] is True and recon["billed_pages"] == len(debits), recon

    # the judge escalation rate is RECORDED and under the D2 ceiling on this corpus.
    report = client.get(f"/stores/{store_id}/bulk-runs/{run_id}/report").json()
    judge = report["judge"]
    assert judge["judged"] > 0 and judge["judged"] == judge["tier1"] + judge["tier2"]
    assert judge["tier1_only_rate"] >= D2_TIER1_ONLY_FLOOR, (
        f"tier-2 escalation {1 - judge['tier1_only_rate']:.1%} over the D2 ceiling"
    )

    # the confidence sample bills nothing; the review bucket lists an untouched page with a reason.
    assert client.get(f"/stores/{store_id}/bulk-runs/{run_id}/sample").json()["billed_micros"] == 0
    review = client.get(f"/stores/{store_id}/bulk-runs/{run_id}/review").json()
    assert pdp_ids[mismatch_gid] in {p["pdp_id"] for p in review["pages"]}, "review page published"
    assert _live(kit, mismatch_gid) == live_before[mismatch_gid], "a review page was written"

    st.bulk_run_id = run_id
    st.bulk_pdp_ids = {gid: pdp_ids[gid] for gid in all_gids}


# --- STATION 8 (free): the capability boundary ----------------------------------------------------
def _free_bulk_boundary(client, engine, st: LoopState) -> None:
    """Bulk is a paid capability (issue #87). Free is refused at the run open — proven on rows.

    A free store may still build a saved action (that is not gated); the gate is on *running* one.
    The refusal must leave no ``bulk_run`` behind and nothing billed — the boundary, not a message.
    """
    headers = {"X-CSRF-Token": st.csrf}
    store_id = st.store_id
    client.put(
        f"/stores/{store_id}/bulk/autosave", json={"rule": {"kind": "catalog"}}, headers=headers
    )
    named = client.post(
        f"/stores/{store_id}/bulk/saved-actions", json={"label": "won't run"}, headers=headers
    )
    assert named.status_code == 201, named.text
    refused = client.post(
        f"/stores/{store_id}/bulk-runs",
        json={"saved_bulk_action_id": named.json()["id"]},
        headers=headers,
    )
    assert refused.status_code == 403, f"free tier was allowed to open a bulk run: {refused.text}"
    with build_sessionmaker(engine)() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(BulkRun)
                .where(BulkRun.store_id == uuid.UUID(store_id))
            )
            == 0
        ), "a refused free bulk open still left a run row"
    assert _meter_debits(engine, store_id) == [], "a refused free bulk open billed something"


# --- STATION 9: the external-source watch ---------------------------------------------------------
def _watch_station(client, wired_app, engine, kit, st: LoopState) -> None:
    """Subscribe the add-on, bind a manufacturer source, place a watch: a changed source DRAFTS and
    NOTIFIES but never auto-publishes (FR-9). Proven on rows: a draft version, a notification, and
    NO new published version on the watched PDP.
    """
    headers = {"X-CSRF-Token": st.csrf}
    store_id = st.store_id
    source_url = f"https://acme-manufacturing.example/a5-{kit.platform}-{st.edit_pdp[:8]}"
    page = (
        "<html><head>"
        '<script type="application/ld+json">'
        '{"@type":"Product","name":"Widget 3000","mpn":"AW-3000","description":"A widget.",'
        '"material":"6061 aluminium"}'
        "</script></head><body><h1>Widget 3000</h1></body></html>"
    )
    wired_app.state.source_fetcher_backing.register(source_url, page)

    # The add-on gates the group-rule surface; subscribing takes no card (M8). The watch itself is
    # the recurring-source surface — subscribe so the store holds the paid add-on end to end.
    sub = client.post(f"/stores/{store_id}/addons/external-sources/subscribe", headers=headers)
    assert sub.status_code == 200 and sub.json()["held"] is True

    ingested = client.post(
        f"/stores/{store_id}/sources",
        json={
            "kind": "url",
            "attestation": {"accepted": True, "version": _attestation_version()},
            "url": source_url,
        },
        headers=headers,
    )
    assert ingested.status_code == 200, ingested.text
    source_id = ingested.json()["source_id"]

    link = client.post(
        f"/stores/{store_id}/sources/{source_id}/pdps",
        json={"pdp_id": st.edit_pdp},
        headers=headers,
    )
    assert link.status_code == 200 and link.json()["pdp_ids"] == [st.edit_pdp]
    bind = client.post(
        f"/stores/{store_id}/sources/{source_id}/bindings",
        json={"source_key": "mpn", "pdp_field": "description"},
        headers=headers,
    )
    assert bind.status_code == 200, bind.text
    watch = client.put(
        f"/stores/{store_id}/sources/{source_id}/watch",
        json={"preset": "monthly", "day_of_month": 15},
        headers=headers,
    )
    assert watch.status_code == 200, watch.text
    watch_id = watch.json()["id"]

    rows_before = _versions(engine, st.edit_pdp)
    versions_before = len(rows_before)
    published_before = sum(1 for v in rows_before if v.kind == "published")

    # The manufacturer changed the page → "look for changes now" → a DRAFT and a NOTIFICATION.
    wired_app.state.source_fetcher_backing.register(
        source_url, page.replace("6061 aluminium", "316 stainless")
    )
    run = client.post(f"/stores/{store_id}/watches/{watch_id}/check-now", headers=headers).json()
    assert run["detections"] == 1, "the changed source produced no detection"
    assert run["entries"][0]["outcome"] == "drafted", run
    draft_version_id = run["entries"][0]["draft_version_id"]
    assert draft_version_id is not None

    inbox = client.get(f"/stores/{store_id}/notifications").json()
    assert inbox["unread"] == 1 and inbox["notifications"][0]["kind"] == "watch_digest"

    # THE GUARANTEE: the watch drafted, it did not publish. The drafted version is a `draft`, and
    # the PDP's live published version is unchanged — no new push reached the store.
    with build_sessionmaker(engine)() as db:
        draft = db.get(PdpVersion, uuid.UUID(draft_version_id))
        assert draft.kind == "draft", "a watch forked something other than a draft"
    rows = _versions(engine, st.edit_pdp)
    assert sum(1 for v in rows if v.kind == "published") == published_before, (
        "the watch changed the published history — it must draft, never publish"
    )
    assert len(rows) == versions_before + 1, "the watch forked more than the one draft"


# --- STATION 10 (paid): the mobile batch revert ---------------------------------------------------
def _paid_mobile_revert(client, engine, seams, kit, st: LoopState) -> None:
    """Revert the whole bulk run from the phone (the sole mobile write). Proven on rows: every page
    appends a `revert_of` version, zero credit debits across the batch, media pdpd added untouched.
    """
    mobile = {"X-PDPD-Surface": "mobile"}
    write = {**mobile, "X-CSRF-Token": st.csrf}
    store_id = st.store_id
    run_id = st.bulk_run_id
    assert run_id is not None, "the paid bulk station left no run to revert"

    # A media asset pdpd added on one reverted page — the fourth hard constraint says a revert must
    # not strip it. Seed it now, at the revert boundary, so the claim is precisely about the revert.
    published_gids = [
        gid
        for gid, pid in st.bulk_pdp_ids.items()
        if _versions_of_run(engine, run_id, uuid.UUID(pid))
    ]
    assert published_gids, "no run version to revert"
    media_pdp = st.bulk_pdp_ids[published_gids[0]]
    with build_sessionmaker(engine)() as db:
        item = MediaItem(
            store_id=uuid.UUID(store_id),
            pdp_id=uuid.UUID(media_pdp),
            kind="image",
            blob_ref="store/media/a5-hero.png",
            filename="a5-hero.png",
            content_type="image/png",
            added_by_pdpd=True,
            state="published",
            position=2,
        )
        db.add(item)
        db.commit()
        media_id = item.id

    # The mobile viewer reads first (the mobile scope admits these), then the sole mobile write.
    changed = client.get(f"/stores/{store_id}/changed-products", headers=mobile)
    assert changed.status_code == 200
    versions = client.get(f"/stores/{store_id}/pdps/{media_pdp}/versions", headers=mobile).json()
    assert any(v.get("bulk_run_id") == run_id for v in versions), "no run to revert on the phone"

    debits_before = len(_meter_debits(engine, store_id))
    resp = client.post(
        f"/stores/{store_id}/bulk-runs/{run_id}/revert", json={"confirm": True}, headers=write
    )
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["job_id"]
    # The enqueue itself bills nothing, and the job is visible through the mobile jobs view.
    assert len(_meter_debits(engine, store_id)) == debits_before
    jobs = client.get(f"/stores/{store_id}/jobs", headers=mobile).json()
    assert job_id in {j["id"] for j in jobs["jobs"]}

    worker = Worker(engine, seams=seams, adapter_factory=lambda _p, _b: kit.adapter())
    for _ in range(20):
        from pdpd.db.models.jobs import Job

        with build_sessionmaker(engine)() as db:
            job = db.get(Job, uuid.UUID(job_id))
            if job.state in ("succeeded", "failed"):
                break
        if not worker.run_once():
            break
    with build_sessionmaker(engine)() as db:
        from pdpd.db.models.jobs import Job

        job = db.get(Job, uuid.UUID(job_id))
        assert job.state == "succeeded", job.progress

    # THE GUARANTEES: every published page appended exactly one revert_of; zero debits; media kept.
    for gid, pid in st.bulk_pdp_ids.items():
        run_vs = _versions_of_run(engine, run_id, uuid.UUID(pid))
        if not run_vs:
            continue  # the evidence page / review page carry no run version — nothing to revert
        chain = _versions(engine, pid)
        assert chain[-1].provenance == "revert_of", f"{gid} did not append a revert_of"
        assert chain[-1].kind != "baseline", "append-only: the baseline is never mutated"
        _assert_one_live_at_every_instant(chain)
    # A revert bills nothing NEW: the batch revert added no meter debit.
    assert len(_meter_debits(engine, store_id)) == debits_before, "the batch revert billed a debit"
    with build_sessionmaker(engine)() as db:
        assert db.get(MediaItem, media_id) is not None, "the revert stripped media pdpd added"


# --- STATION 10 (free): the mobile boundary -------------------------------------------------------
def _free_mobile_boundary(client, engine, st: LoopState) -> None:
    """The mobile viewer reads over the mobile scope; a platform-write revert degrades to the
    write-consent moment (402) — free never wrote to the store, so it cannot re-push (the boundary).
    """
    mobile = {"X-PDPD-Surface": "mobile"}
    write = {**mobile, "X-CSRF-Token": st.csrf}
    store_id = st.store_id

    # The read surface works on free: the traveller can browse what pdpd changed and its versions.
    changed = client.get(f"/stores/{store_id}/changed-products", headers=mobile)
    assert changed.status_code == 200
    history = client.get(f"/stores/{store_id}/pdps/{st.edit_pdp}/versions", headers=mobile)
    assert history.status_code == 200
    published = [v for v in history.json() if v["kind"] == "published"]
    assert published, "the free verified-paste version is not in the viewer"

    versions_before = len(_versions(engine, st.edit_pdp))
    baseline_id = next(v["version_id"] for v in history.json() if v["kind"] == "baseline")
    revert = client.post(
        f"/stores/{store_id}/pdps/{st.edit_pdp}/revert",
        json={"version_id": baseline_id, "confirm": True},
        headers=write,
    )
    # 402: reverting re-pushes to the live store, which needs the write authorization free lacks
    # (D-013). The boundary is proven on rows: nothing was appended.
    assert revert.status_code == 402, f"free was allowed a platform-write revert: {revert.text}"
    assert len(_versions(engine, st.edit_pdp)) == versions_before, "a refused revert still appended"


# =================================================================================================
# tiny utilities
# =================================================================================================
def _live_url(kit, gid: str) -> str:
    return kit.adapter().read_product(gid).identifiers.url


def _sse_complete(text_body: str) -> dict:
    import json

    for block in text_body.strip().split("\n\n"):
        event = None
        data = None
        for line in block.splitlines():
            if line.startswith("event: "):
                event = line[len("event: ") :]
            elif line.startswith("data: "):
                data = json.loads(line[len("data: ") :])
        if event == "complete":
            return data
    raise AssertionError(f"no complete event in SSE stream: {text_body!r}")


def _one_ms():
    import datetime as dt

    return dt.timedelta(milliseconds=1)


def _attestation_version() -> str:
    from pdpd.sources.attestation import ATTESTATION_VERSION

    return ATTESTATION_VERSION


def _assert_single_tenant(engine, store_id: str) -> None:
    """Every row the loop wrote belongs to the one store — the tenant boundary, read back."""
    sid = uuid.UUID(store_id)
    with build_sessionmaker(engine)() as db:
        for model in (Pdp, PdpVersion, CreditLedgerEntry):
            total = db.scalar(select(func.count()).select_from(model))
            mine = db.scalar(select(func.count()).select_from(model).where(model.store_id == sid))
            assert total == mine, f"{model.__name__}: {total - mine} row(s) escaped the tenant"
