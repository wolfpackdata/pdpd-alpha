"""THE M4 acceptance test — the milestone lens (spec 01 §10/§11; ADR 0002; issue #57).

Milestone 4 seen through one end-to-end run on the product's own isolation seam (a fresh
per-instance Postgres in a throwaway data dir — the "test instance" of spec 07), driving the real
app over HTTP against the **mock** Shopify adapter and the deterministic model-gateway **stub**.
No network egress exists anywhere in this file.

The flow issue #57 specifies, in the order a merchant lives it:

    fresh test instance + one pinned mock storefront
      → edit → publish → edit again → publish
      → the history shows the FULL chain, with **exactly one live version at any instant**
      → a diff between any two versions
      → revert to the baseline, which must produce all four guarantees at once:
          1. the live page matches the baseline, byte for byte
          2. a NEW version row is appended, carrying `revert_of` provenance
          3. ZERO credit events — the one publish path that bills nothing (FR-5)
          4. media pdpd added is still present
      → bulk revert of a run restores every page in it
      → and the temporal query answers "what was live at time T" against the seeded chain.

The load-bearing word throughout is **append**. ADR 0002 makes versions immutable and the database
triggers enforce it, so every assertion below that looks like "it went back" is really an
assertion that something new went on top: the ids that existed before a revert must still exist
after it, in the same order, with the same content hashes.

`frontend/src/versions/VersionManagerPage.acceptance.test.tsx` proves the same claims at the
surface a merchant actually touches. This one proves them against a real Postgres, the real
publish pipeline, and the real append-only triggers.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from conftest import set_store_tier
from pdpd.adapters.normalized import MappedFieldWrite, PdpField
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.identity import User
from pdpd.db.models.media import MediaItem
from pdpd.db.models.money import CreditLedgerEntry
from pdpd.db.models.usage import UsageEvent
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.workers.runtime import Worker

pytestmark = pytest.mark.acceptance

#: The page the single-PDP flow runs on, and the three the bulk run covers. All odd-numbered, so
#: all on the DEFAULT theme template — an even fixture carries the "pagefly" page-builder variant,
#: which produces a builder refusal instead of the behaviour under test.
MAIN_GID = "gid://shopify/Product/1021"
RUN_GIDS = (
    "gid://shopify/Product/1011",
    "gid://shopify/Product/1013",
    "gid://shopify/Product/1015",
)


class Storefront:
    """One pinned mock storefront every router and the worker share, exactly as M3 pins it.

    ``build_adapter`` mints a fresh adapter (and fresh fixture state) per call — correct in
    production, wrong for an acceptance run where a publish has to still be there when the revert
    goes to read it back. Pinning one transport makes every route see the single storefront a
    merchant actually has.
    """

    def __init__(self) -> None:
        self.transport = MockShopifyTransport()

    def build(self, platform: str, *, budget=None):
        assert platform == "shopify"
        return MockShopifyAdapter(budget, transport=self.transport)

    def adapter(self) -> MockShopifyAdapter:
        return MockShopifyAdapter(transport=self.transport)

    def live(self, gid: str) -> str:
        return self.adapter().read_product(gid).description_html or ""


def _pin(monkeypatch, storefront: Storefront) -> None:
    for module in ("publish", "free_publish", "revert"):
        monkeypatch.setattr(f"pdpd.app.routers.{module}.build_adapter", storefront.build)


def _signup(client: TestClient, email: str) -> str:
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return r.json()["csrf_token"]


def _connect(client: TestClient, csrf: str, engine=None) -> str:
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
    store_id = r.json()["store_id"]
    # A store is born on **free** (issue #87), and free neither publishes to the platform nor runs
    # bulk. This flow is a paid merchant's, so it buys the tier here — one line, stated, rather
    # than a store that was quietly never free.
    if engine is not None:
        set_store_tier(engine, store_id, "tier_3")
    return store_id


def _seed_pdp(engine, store_id: str, storefront: Storefront, gid: str) -> str:
    """Seed one PDP whose baseline **is** its live description — the post-ingestion state."""
    product = storefront.adapter().read_product(gid)
    live = product.description_html or ""
    sid = uuid.UUID(store_id)
    with build_sessionmaker(engine)() as db:
        pdp = Pdp(
            store_id=sid,
            platform_product_id=gid,
            sku=gid.rsplit("/", 1)[-1],
            title=product.identifiers.title,
            url=product.identifiers.url,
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
        db.commit()
        return str(pdp.id)


def _set_wip(engine, store_id: str, pdp_id: str, body: str) -> None:
    """Put the merchant's current option on the WIP side of the carousel — one "edit"."""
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


def _add_pdpd_media(engine, store_id: str, pdp_id: str) -> uuid.UUID:
    """An image pdpd put on the page. The fourth hard constraint says nothing may strip it.

    Seeded **after** the ordinary publishes and immediately before the revert, on purpose. An
    ordinary publish reconciles pdpd's published assets against what is actually on the live
    product (``reconcile_deleted_media``), so an asset marked ``published`` that the mock
    storefront has never heard of is correctly read as one the merchant deleted — that is M3
    behaviour, and letting it fire here would test the wrong thing. Placing the asset at the
    revert boundary isolates the claim #57 actually makes: the **revert** leaves media alone.
    """
    with build_sessionmaker(engine)() as db:
        item = MediaItem(
            store_id=uuid.UUID(store_id),
            pdp_id=uuid.UUID(pdp_id),
            kind="image",
            blob_ref="store/media/acceptance-hero.png",
            filename="acceptance-hero.png",
            content_type="image/png",
            added_by_pdpd=True,
            state="published",
            position=2,  # never 1: pdpd never takes the primary slot
        )
        db.add(item)
        db.commit()
        return item.id


def _versions(engine, pdp_id: str) -> list[PdpVersion]:
    """This page's chain, oldest first — the order history is reasoned about in."""
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(PdpVersion)
                .where(PdpVersion.pdp_id == uuid.UUID(pdp_id))
                .order_by(PdpVersion.live_from.asc(), PdpVersion.created_at.asc())
            )
        )


def _publish_meter_events(engine, store_id: str) -> list[UsageEvent]:
    """``usage_event`` rows of kind ``publish`` on this store — **that kind only**.

    Renamed from ``_credit_events`` and narrowed in its claim (issue #62). The old name promised
    to collect *credit* events while the query filtered ``kind == 'publish'``, so a path that
    billed under ``model_call``, ``platform_call`` or ``judge`` — or, now, under
    ``credit_ledger`` — would have satisfied a "zero credit events" assertion while charging the
    user. A helper whose name is broader than its query is how a regression ships green.

    The honest broad check is :func:`_billable_ledger`, and the revert assertions use **both**:
    this one to count the publishes that are supposed to be there, that one to prove nothing else
    moved.
    """
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(UsageEvent).where(
                    UsageEvent.store_id == uuid.UUID(store_id),
                    UsageEvent.kind == "publish",
                )
            )
        )


def _billable_ledger(engine, store_id: str) -> dict[str, int]:
    """**Everything on this store that could represent a charge**, grouped (issue #62).

    Every ``usage_event`` kind — ``model_call`` / ``platform_call`` / ``publish`` / ``judge``, the
    whole enum, counted whether or not pdpd bills on it today — plus every ``credit_ledger`` kind,
    summed in micro-USD. This is the measurement the #57 verifier took by hand and the reason the
    FR-5 guarantee was known to genuinely hold; taking it in the helper means a future path that
    starts billing a revert under *any* of them turns the suite red instead of leaving it green.
    """
    with build_sessionmaker(engine)() as db:
        store = uuid.UUID(store_id)
        usage = {
            f"usage:{kind}": int(count)
            for kind, count in db.execute(
                select(UsageEvent.kind, func.count())
                .where(UsageEvent.store_id == store)
                .group_by(UsageEvent.kind)
            ).all()
        }
        credit = {
            f"credit:{kind}": int(total or 0)
            for kind, total in db.execute(
                select(CreditLedgerEntry.kind, func.sum(CreditLedgerEntry.entry_micros))
                .where(CreditLedgerEntry.store_id == store)
                .group_by(CreditLedgerEntry.kind)
            ).all()
        }
        return {**usage, **credit}


def _assert_one_live_version_at_every_instant(rows: list[PdpVersion]) -> None:
    """The M4 invariant, checked as a property of the whole chain rather than of "now".

    "Exactly one live version at any instant" is not the same claim as "exactly one row has
    ``live_until IS NULL``" — that would pass on a chain riddled with gaps and overlaps. The
    honest test is that the validity intervals **tile** the timeline: each row closes exactly
    where the next one opens, and only the last stays open.
    """
    chain = [v for v in rows if v.kind in ("baseline", "published")]
    assert chain, "a changed page must have a chain"
    for earlier, later in zip(chain, chain[1:], strict=False):
        assert earlier.live_until is not None, (
            f"version {earlier.id} was never closed — two versions were live at once"
        )
        assert earlier.live_until == later.live_from, (
            f"gap or overlap between {earlier.id} and {later.id}: "
            f"closed {earlier.live_until}, next opened {later.live_from}"
        )
    assert chain[-1].live_until is None, "the newest version must be the live one"
    assert [v for v in chain if v.live_until is None] == [chain[-1]]


def _seed_bulk_run(engine, store_id: str, storefront: Storefront) -> tuple[uuid.UUID, dict]:
    """A completed 3-page bulk run: per page, a pre-run version then the run's version.

    Seeded directly because a bulk *rewrite* run is M5's surface — what M4 owes is that the run is
    revertable **as one unit**, which is a claim about ``bulk_run_id`` and the revert job, not
    about how the versions got written.
    """
    sid = uuid.UUID(store_id)
    bulk_run_id = uuid.uuid4()
    opened = dt.datetime.now(dt.UTC) - dt.timedelta(days=2)
    ran_at = dt.datetime.now(dt.UTC) - dt.timedelta(days=1)
    pages: dict[str, tuple[str, str, str]] = {}

    with build_sessionmaker(engine)() as db:
        user_id = db.scalar(select(User.id))
        for gid in RUN_GIDS:
            product = storefront.adapter().read_product(gid)
            pre = f"<p>The original copy for {product.identifiers.title}.</p>"
            post = pre + "<p>" + ("A long bulk-run expansion. " * 15) + "</p>"

            pdp = Pdp(
                store_id=sid,
                platform_product_id=gid,
                sku=gid.rsplit("/", 1)[-1],
                title=product.identifiers.title,
                url=product.identifiers.url,
            )
            db.add(pdp)
            db.flush()
            db.add(
                PdpVersion(
                    store_id=sid,
                    pdp_id=pdp.id,
                    content_hash=content_hash({"description": pre}),
                    fields={"description": pre},
                    kind="baseline",
                    provenance="pdpd_push",
                    live_from=opened,
                    live_until=ran_at,
                    created_by=user_id,
                )
            )
            db.add(
                PdpVersion(
                    store_id=sid,
                    pdp_id=pdp.id,
                    content_hash=content_hash({"description": post}),
                    fields={"description": post},
                    kind="published",
                    provenance="pdpd_push",
                    bulk_run_id=bulk_run_id,
                    live_from=ran_at,
                    created_by=user_id,
                )
            )
            pages[gid] = (str(pdp.id), pre, post)
            # The run's copy is what is actually on the storefront right now.
            storefront.adapter().write_fields(
                gid,
                (
                    MappedFieldWrite(
                        field=PdpField.DESCRIPTION,
                        platform_address="descriptionHtml",
                        value=post,
                    ),
                ),
            )
        db.commit()
    return bulk_run_id, pages


def test_m4_acceptance_flow(wired_app, migrated_instance, monkeypatch):
    engine = migrated_instance.engine
    storefront = Storefront()
    _pin(monkeypatch, storefront)
    client = TestClient(wired_app)

    # --- the instance under test IS a fresh test instance (spec 07 seam) ----------------------
    health = client.get("/health").json()
    assert health["instance"]["is_production_default"] is False
    assert health["database"]["connected"] is True

    csrf = _signup(client, "m4-versions@app.example")
    store_id = _connect(client, csrf, engine)
    _map_description(engine, store_id)
    granted = client.post(
        f"/stores/{store_id}/publish/consent",
        json={"consenting_email": STORE_ACCOUNT_EMAIL, "granted_scopes": ["write_products"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert granted.status_code == 201, granted.text

    baseline_body = storefront.live(MAIN_GID)
    pdp_id = _seed_pdp(engine, store_id, storefront, MAIN_GID)

    # === edit → publish → edit again → publish ================================================
    first = baseline_body.replace(
        "fits a wide range of vehicles", "fits a genuinely wide range of vehicles"
    )
    assert first != baseline_body, "the fixture changed shape — the first edit is a no-op"
    _set_wip(engine, store_id, pdp_id, first)
    p1 = client.post(f"/stores/{store_id}/publish/pdps/{pdp_id}", headers={"X-CSRF-Token": csrf})
    assert p1.status_code == 200, p1.text
    assert p1.json()["status"] == "published"

    second = first.replace("</p>", " Built to last.</p>", 1)
    assert second != first
    _set_wip(engine, store_id, pdp_id, second)
    # A HAND PUBLISH IS PAID FOR BY THE SUBSCRIPTION, NOT BY CREDITS (#77's ruling): it records
    # its ``publish`` usage event — it is usage, and the Usage dashboard reads it — and appends
    # **no** ledger debit. Measured across this publish with the same whole-ledger snapshot the
    # revert uses, so the only thing that may move is the publish count.
    # **Counterfactual, run:** drop the ``bulk_run_id is not None`` qualifier from
    # :meth:`pdpd.stores.publish.PublishIntent.charges_credits` (one line) and this fails on the
    # credit half — every hand publish would start debiting the merchant's credit ledger.
    billable_before_hand_publish = _billable_ledger(engine, store_id)
    p2 = client.post(f"/stores/{store_id}/publish/pdps/{pdp_id}", headers={"X-CSRF-Token": csrf})
    assert p2.status_code == 200, p2.text
    assert p2.json()["status"] == "published"
    billable_after_hand_publish = _billable_ledger(engine, store_id)
    assert billable_after_hand_publish["usage:publish"] == (
        billable_before_hand_publish.get("usage:publish", 0) + 1
    ), "a hand publish is usage and must be recorded as such"
    assert {k: v for k, v in billable_after_hand_publish.items() if k.startswith("credit:")} == {
        k: v for k, v in billable_before_hand_publish.items() if k.startswith("credit:")
    }, "a hand publish moved the credit ledger — it is paid for by the subscription"

    assert storefront.live(MAIN_GID) == second, "the second publish never reached the storefront"

    # === the history shows the full chain, with exactly one live version at any instant =======
    history = client.get(f"/stores/{store_id}/pdps/{pdp_id}/versions")
    assert history.status_code == 200, history.text
    listed = history.json()
    assert [v["kind"] for v in listed] == ["published", "published", "baseline"]  # newest first
    assert [v["is_live"] for v in listed] == [True, False, False]

    rows = _versions(engine, pdp_id)
    assert [v.kind for v in rows] == ["baseline", "published", "published"]
    _assert_one_live_version_at_every_instant(rows)

    # The list the Version Manager opens on carries this page, and counts only what pdpd changed.
    listing = client.get(f"/stores/{store_id}/changed-products").json()
    row = next(p for p in listing["products"] if p["pdp_id"] == pdp_id)
    assert row["change_count"] == 2, "the baseline is history, not a change pdpd made"
    assert row["live_version_id"] == str(rows[-1].id)

    # === the temporal query: what was live at time T =========================================
    def live_at(at: dt.datetime):
        r = client.get(
            f"/stores/{store_id}/pdps/{pdp_id}/versions/live-at",
            params={"at": at.isoformat()},
        )
        assert r.status_code == 200, r.text
        return r.json()

    for version in rows:
        answer = live_at(version.live_from + dt.timedelta(milliseconds=1))
        assert answer is not None, f"nothing was live just after {version.id} opened"
        assert answer["version_id"] == str(version.id)
    # Before pdpd knew the page, the honest answer is "nothing" — never a guess at the oldest row.
    assert live_at(rows[0].live_from - dt.timedelta(days=1)) is None

    # === a diff between any two versions ======================================================
    baseline_row, _first_row, latest_row = rows
    diff = client.get(
        f"/stores/{store_id}/pdps/{pdp_id}/versions/diff",
        params={"from": str(baseline_row.id), "to": str(latest_row.id)},
    )
    assert diff.status_code == 200, diff.text
    dj = diff.json()
    assert dj["changed_fields"] == ["description"]
    field = next(f for f in dj["fields"] if f["field"] == "description")
    assert field["before"] == baseline_body
    assert field["after"] == second
    assert field["unified"], "a diff between two different versions must show something"

    # === revert to the baseline — the four guarantees, together ===============================
    ids_before = [str(v.id) for v in rows]
    hashes_before = [v.content_hash for v in rows]
    credits_before = len(_publish_meter_events(engine, store_id))
    assert credits_before == 2, "the two publishes above are the metered events"
    # The WHOLE billable ledger, not only the kind we expect to move: issue #62's widening. A
    # revert that started charging under model_call / platform_call / judge / credit_ledger has to
    # fail here, and it could not fail against a publish-only count.
    billable_before = _billable_ledger(engine, store_id)

    # pdpd has an image on this page. The baseline predates it and does not reference it, which is
    # exactly the case the fourth hard constraint exists for: going back to copy written before an
    # asset existed must not take the asset with it.
    media_id = _add_pdpd_media(engine, store_id, pdp_id)

    reverted = client.post(
        f"/stores/{store_id}/pdps/{pdp_id}/revert",
        json={"version_id": str(baseline_row.id), "confirm": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert reverted.status_code == 200, reverted.text
    rv = reverted.json()
    assert rv["status"] == "published"
    assert rv["metered"] is False

    after = _versions(engine, pdp_id)

    # 1. The live page matches the baseline, byte for byte — on the storefront, not just in pdpd.
    assert storefront.live(MAIN_GID) == baseline_body
    assert after[-1].fields["description"] == baseline_body
    assert after[-1].content_hash == baseline_row.content_hash

    # 2. A NEW row was appended with revert_of provenance. Nothing rewound: every id and hash that
    #    existed before the revert is still there, in the same order, unmodified.
    assert len(after) == len(ids_before) + 1
    assert [str(v.id) for v in after][: len(ids_before)] == ids_before
    assert [v.content_hash for v in after][: len(hashes_before)] == hashes_before
    appended = after[-1]
    assert str(appended.id) == rv["version_id"] != str(baseline_row.id)
    assert appended.provenance == "revert_of"
    assert appended.revert_of_version_id == baseline_row.id
    assert appended.kind == "published"
    # ...and the invariant survived the append.
    _assert_one_live_version_at_every_instant(after)

    # 3. ZERO credit events. A revert is the one publish path that bills nothing (FR-5) — and
    #    "zero" is measured across **every** kind that could represent a charge (issue #62), not
    #    only the publish meter. Nothing on the usage ledger and nothing on the credit ledger.
    assert len(_publish_meter_events(engine, store_id)) == credits_before
    assert _billable_ledger(engine, store_id) == billable_before, (
        "the revert moved something billable — FR-5 says a revert costs nothing, of any kind"
    )

    # 4. Media pdpd added is still present, still placed. Removing an asset is its own act.
    with build_sessionmaker(engine)() as db:
        item = db.get(MediaItem, media_id)
        assert item is not None, "the revert stripped media pdpd added"
        assert item.added_by_pdpd is True
        assert item.state == "published"
        assert item.position == 2

    # Reverting to what is already live is a reported no-op, not a second append.
    again = client.post(
        f"/stores/{store_id}/pdps/{pdp_id}/revert",
        json={"version_id": str(baseline_row.id), "confirm": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert again.status_code == 200, again.text
    assert again.json()["status"] == "already_reverted"
    assert len(_versions(engine, pdp_id)) == len(after)

    # === bulk revert: a run is one revertable unit ============================================
    bulk_run_id, pages = _seed_bulk_run(engine, store_id, storefront)

    # The run is visible as a group before anything is undone — design 05's bulk-run grouping.
    group = client.get(f"/stores/{store_id}/bulk-runs/{bulk_run_id}/versions")
    assert group.status_code == 200, group.text
    assert group.json()["pdp_count"] == 3

    # Confirmation is mandatory: an unconfirmed bulk revert never starts a job.
    unconfirmed = client.post(
        f"/stores/{store_id}/bulk-runs/{bulk_run_id}/revert",
        json={"confirm": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert unconfirmed.status_code == 400, unconfirmed.text

    queued = client.post(
        f"/stores/{store_id}/bulk-runs/{bulk_run_id}/revert",
        json={"confirm": True},
        headers={"X-CSRF-Token": csrf},
    )
    # 202 + job id (spec 06 §3): the work is accepted, not done. A 200 here would be a lie about
    # three live pages that have not been written yet.
    assert queued.status_code == 202, queued.text
    assert queued.json()["state"] in ("pending", "running")

    credits_before_bulk = len(_publish_meter_events(engine, store_id))
    billable_before_bulk = _billable_ledger(engine, store_id)
    worker = Worker(
        engine,
        seams=migrated_instance.seams,
        adapter_factory=lambda platform, budget: storefront.adapter(),
    )

    # Drain the queue rather than assuming the revert is the only job on it: connecting the store
    # enqueued an ingest, so a single `run_once` would claim that instead and prove nothing.
    def bulk_job() -> dict:
        r = client.get(f"/stores/{store_id}/bulk-runs/{bulk_run_id}/revert")
        assert r.status_code == 200, r.text
        return r.json()

    for _ in range(20):
        if bulk_job()["state"] in ("succeeded", "failed"):
            break
        if not worker.run_once():
            break
    pj = bulk_job()
    assert pj["state"] == "succeeded", pj
    assert pj["pages"] == 3
    assert pj["reverted"] == 3
    assert pj["failed"] == 0
    assert len(pj["items"]) == 3, "a bulk revert reports per page, not merely a count"

    # Every page in the run is back — by an append on each, never a rewind.
    for gid, (run_pdp_id, pre, post) in pages.items():
        assert storefront.live(gid) == pre, f"{gid} did not go back"
        chain = _versions(engine, run_pdp_id)
        assert len(chain) == 3, f"{gid} got more than one appended revert"
        assert chain[-1].provenance == "revert_of"
        assert chain[-1].fields["description"] == pre
        assert chain[-1].revert_of_version_id == chain[0].id
        # The run's own version is still in history — a bulk revert deletes nothing either.
        assert chain[1].bulk_run_id == bulk_run_id
        assert chain[1].fields["description"] == post
        _assert_one_live_version_at_every_instant(chain)

    # Still free, however many pages it touched — across every billable kind (issue #62).
    assert len(_publish_meter_events(engine, store_id)) == credits_before_bulk
    assert _billable_ledger(engine, store_id) == billable_before_bulk, (
        "a bulk revert moved something billable — a run revert is free, of any kind"
    )

    # === merchant-native copy, across every surface this run produced =========================
    surfaces = [rv["message"], again.json()["message"], *(i["message"] for i in pj["items"])]
    for text in surfaces:
        low = text.lower()
        for banned in ("judge", "agent", "commit", "deploy"):
            assert banned not in low, f"{banned!r} leaked into merchant copy: {text!r}"
