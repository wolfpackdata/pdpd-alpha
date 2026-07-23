"""Component: the watch path end to end — detect, draft, digest, never publish (issue #98).

The issue's acceptance, as observable behaviour over a real cluster, the real ingest path, and the
recording fetch seam (no network egress anywhere):

* an **unchanged** source at a watch tick produces **no draft and no notification** — the clock is
  driven, and zero new versions are asserted;
* a **changed** source produces a **WIP draft + a digest entry** and **zero live publishes** — the
  live page on the mock storefront is byte-identical afterwards, and the version chain's live row
  is the same row it was;
* a **supersession** edits only the part-number line and adds the previous-numbers line, and M4's
  revert restores the prior version **at no credit cost**;
* a **detection writes no meter debit** — a detection is not a publish (M6).

Counterfactuals (each recorded in the build report, each verified by reverting the behaviour and
watching the named test fail):

* Seeding ``last_content_hash`` as ``None`` instead of the source's hash makes
  ``test_an_unchanged_source_drafts_nothing_and_notifies_nobody`` fail (the first tick "detects").
* Emitting a notification when ``entries`` is empty makes the same test fail on the digest count.
* Writing one notification per digest entry instead of one per run makes
  ``test_a_changed_source_drafts_and_digests_without_publishing`` fail on the one-digest assertion.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

import pytest
from seed import seed_connected_store
from sqlalchemy import select

from pdpd.adapters.normalized import MappedFieldWrite, PdpField
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.catalog import css as css_mod
from pdpd.db.models.binding import SourceFieldBinding
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.identity import StoreConnection
from pdpd.db.models.money import CreditLedgerEntry
from pdpd.db.models.notifications import Notification
from pdpd.db.models.sources import ExternalSource
from pdpd.db.models.versions import PdpVersion
from pdpd.db.models.watch import SourcePdpLink, SourceWatch, WatchRun
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.sources import watch as watch_service
from pdpd.sources.attestation import ATTESTATION_VERSION, Attestation
from pdpd.sources.binding import confirm_binding
from pdpd.sources.fetcher import RecordingMockFetcher
from pdpd.sources.ingest import ingest_source
from pdpd.sources.interface import SourceKind
from pdpd.sources.schedule import WatchPreset
from pdpd.sources.supersession import DEFAULT_PREVIOUS_LABEL
from pdpd.sources.web import parse_web_source
from pdpd.stores import editing as editing_service
from pdpd.stores import revert as rev
from pdpd.workers import queue
from pdpd.workers.watch import run_watch_job

pytestmark = pytest.mark.component

_GID = "gid://shopify/Product/1001"
_SOURCE_URL = "https://acme-manufacturing.example/products/widget-3000"
_STYLESHEET = ".prose{color:#111}.feature{padding:1rem}"

# The live page: prose that names the part number twice, plus load-bearing markup that must
# survive every path (the review widget and the shortcode).
_LIVE_BODY = (
    '<p class="prose">Acme Widget AW-3000 — a steady, honest widget. Part AW-3000.</p>'
    '[size_chart id="7"]'
    '<div class="jdgm-widget"></div>'
)


def _page(*, mpn: str, material: str) -> str:
    """The manufacturer's product page, as the fetch seam will serve it."""
    return (
        "<html><head>"
        '<script type="application/ld+json">'
        f'{{"@type":"Product","name":"Widget 3000","mpn":"{mpn}",'
        f'"description":"A widget.","material":"{material}"}}'
        "</script></head><body><h1>Widget 3000</h1></body></html>"
    )


@dataclass(frozen=True)
class Fixture:
    store_id: uuid.UUID
    user_id: uuid.UUID
    pdp_id: uuid.UUID
    source_id: uuid.UUID
    watch_id: uuid.UUID
    fetcher: RecordingMockFetcher
    baseline_id: uuid.UUID


def _seed(engine, seams, *, mpn: str = "AW-3000", material: str = "6061 aluminium") -> Fixture:
    """A connected store with a live page, an ingested URL source, a binding, a link, a watch."""
    seeded = seed_connected_store(engine, email=STORE_ACCOUNT_EMAIL)
    fetcher = RecordingMockFetcher()
    fetcher.register(_SOURCE_URL, _page(mpn=mpn, material=material))
    # The PDP's URL is the mock storefront's own, so a publish's read-back can find the page.
    product_url = MockShopifyAdapter().read_product(_GID).identifiers.url

    with build_sessionmaker(engine)() as db:
        pdp = Pdp(store_id=seeded.store_id, platform_product_id=_GID, url=product_url)
        db.add(pdp)
        db.flush()
        db.add(
            FieldMapping(
                store_id=seeded.store_id,
                pdp_field="description",
                platform_address="descriptionHtml",
                mapped_by=seeded.user_id,
            )
        )
        baseline = PdpVersion(
            store_id=seeded.store_id,
            pdp_id=pdp.id,
            content_hash=content_hash({"description": _LIVE_BODY}),
            fields={"description": _LIVE_BODY},
            kind="baseline",
            provenance="pdpd_push",
        )
        db.add(baseline)
        css_mod.ingest_uploaded_css(db, seeded.store_id, seams.blobs, [_STYLESHEET])
        db.flush()

        ingested = ingest_source(
            db,
            store_id=seeded.store_id,
            user_id=seeded.user_id,
            kind=SourceKind.URL,
            attestation=Attestation(accepted=True, version=ATTESTATION_VERSION),
            gateway=seams.model,
            fetcher=fetcher,
            url=_SOURCE_URL,
        )
        assert ingested.source_id is not None, ingested.result
        confirm_binding(
            db,
            store_id=seeded.store_id,
            source_id=ingested.source_id,
            source_key="mpn",
            pdp_field="description",
            user_id=seeded.user_id,
        )
        watch_service.link_source_to_pdp(
            db,
            store_id=seeded.store_id,
            source_id=ingested.source_id,
            pdp_id=pdp.id,
            user_id=seeded.user_id,
        )
        watch = watch_service.create_watch(
            db,
            store_id=seeded.store_id,
            source_id=ingested.source_id,
            user_id=seeded.user_id,
            preset=WatchPreset.MONTHLY.value,
            day_of_month=15,
            anchor_month=1,
            now=dt.datetime(2026, 3, 1, tzinfo=dt.UTC),
        )
        db.commit()
        return Fixture(
            store_id=seeded.store_id,
            user_id=seeded.user_id,
            pdp_id=pdp.id,
            source_id=ingested.source_id,
            watch_id=watch.id,
            fetcher=fetcher,
            baseline_id=baseline.id,
        )


def _tick(engine, seams, fx: Fixture, *, now: dt.datetime):
    """Run one scheduled watch job with the clock injected through the payload."""
    with build_sessionmaker(engine)() as db:
        job = queue.enqueue(
            db,
            store_id=fx.store_id,
            kind="watch",
            payload={"trigger": "scheduled", "now": now.isoformat()},
        )
        db.commit()
        job_id = job.id
    with build_sessionmaker(engine)() as db:
        job = db.get(type(job), job_id)
        seams_with_fetcher = _seams_with(seams, fx.fetcher)
        return run_watch_job(db, job, None, seams_with_fetcher)


def _seams_with(seams, fetcher):
    """The instance's seams with this test's staged fetcher (the seam swap, per test)."""
    import dataclasses

    return dataclasses.replace(seams, fetcher=fetcher)


def _versions(engine, pdp_id: uuid.UUID) -> list[PdpVersion]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(PdpVersion)
                .where(PdpVersion.pdp_id == pdp_id)
                .order_by(PdpVersion.created_at.asc())
            )
        )


def _notifications(engine, store_id: uuid.UUID) -> list[Notification]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(Notification)
                .where(Notification.store_id == store_id)
                .order_by(Notification.created_at.asc())
            )
        )


def _link_second_pdp(engine, fx: Fixture) -> uuid.UUID:
    """A second page the same source speaks for — so "one digest per run" is a real claim."""
    with build_sessionmaker(engine)() as db:
        pdp = Pdp(
            store_id=fx.store_id, platform_product_id="prod-2", url="https://seed.example/p/2"
        )
        db.add(pdp)
        db.flush()
        db.add(
            PdpVersion(
                store_id=fx.store_id,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": _LIVE_BODY}),
                fields={"description": _LIVE_BODY},
                kind="baseline",
                provenance="pdpd_push",
            )
        )
        watch_service.link_source_to_pdp(
            db,
            store_id=fx.store_id,
            source_id=fx.source_id,
            pdp_id=pdp.id,
            user_id=fx.user_id,
        )
        db.commit()
        return pdp.id


def _restage(fx: Fixture, *, mpn: str, material: str) -> None:
    """The manufacturer changed their page — the next fetch sees the new body."""
    fx.fetcher.register(_SOURCE_URL, _page(mpn=mpn, material=material))


# --- unchanged: silence ---------------------------------------------------------------------
def test_an_unchanged_source_drafts_nothing_and_notifies_nobody(migrated_instance):
    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)
    before = _versions(engine, fx.pdp_id)

    outcome = _tick(engine, seams, fx, now=dt.datetime(2026, 3, 15, tzinfo=dt.UTC))

    assert outcome.checked == 1, "the watch was due on the 15th and was re-read"
    assert outcome.detections == 0
    assert outcome.drafts == 0
    assert outcome.notification_id is None
    assert _versions(engine, fx.pdp_id) == [] or len(_versions(engine, fx.pdp_id)) == len(before)
    assert _notifications(engine, fx.store_id) == []
    # Exactly one fetch: the ingest's, plus this tick's — never a crawl.
    assert fx.fetcher.request_log == (_SOURCE_URL, _SOURCE_URL)


def test_a_watch_is_not_checked_before_its_placed_day(migrated_instance):
    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)

    outcome = _tick(engine, seams, fx, now=dt.datetime(2026, 3, 14, 23, tzinfo=dt.UTC))

    assert outcome.checked == 0, "the 15th has not arrived"
    # No fetch was made at all — the second entry in the log would be this tick's.
    assert fx.fetcher.request_log == (_SOURCE_URL,)


# --- changed: draft + digest, never publish ---------------------------------------------------
def test_a_changed_source_drafts_and_digests_without_publishing(migrated_instance):
    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)
    second_pdp = _link_second_pdp(engine, fx)  # the source speaks for two pages
    adapter = MockShopifyAdapter()
    adapter.write_fields(
        _GID,
        (
            MappedFieldWrite(
                field=PdpField.DESCRIPTION, platform_address="descriptionHtml", value=_LIVE_BODY
            ),
        ),
    )
    live_before = adapter.read_product(_GID).description_html

    _restage(fx, mpn="AW-3000", material="316 stainless")
    outcome = _tick(engine, seams, fx, now=dt.datetime(2026, 3, 15, tzinfo=dt.UTC))

    assert outcome.detections == 1, "one source changed"
    assert outcome.drafts == 2, "both pages the source speaks for got a draft"

    versions = _versions(engine, fx.pdp_id)
    drafts = [v for v in versions if v.kind == "draft"]
    assert len(drafts) == 1, "the detection produced exactly one WIP draft for this page"
    assert drafts[0].judge_report_ref is not None, "M3 judged it, and the verdict is attached"
    assert [v.kind for v in _versions(engine, second_pdp)] == ["baseline", "draft"]

    # Nothing was published: the live row is the same baseline row, still open.
    live_rows = [v for v in versions if v.kind != "draft" and v.live_until is None]
    assert [v.id for v in live_rows] == [fx.baseline_id]

    # The storefront is byte-identical — nothing on the watch path can reach it.
    assert adapter.read_product(_GID).description_html == live_before

    # Exactly one digest for the run, carrying one entry per affected page.
    notes = _notifications(engine, fx.store_id)
    assert len(notes) == 1, "one digest per watch-run, never one per page"
    assert notes[0].kind == "watch_digest"
    entries = notes[0].payload["entries"]
    assert len(entries) == 2, "two pages, two entries — inside the one digest"
    assert {e["pdp_id"] for e in entries} == {str(fx.pdp_id), str(second_pdp)}
    mine = next(e for e in entries if e["pdp_id"] == str(fx.pdp_id))
    assert mine["outcome"] == "drafted"
    assert mine["mode"] == "flesh_out"
    assert mine["draft_version_id"] == str(drafts[0].id)

    with build_sessionmaker(engine)() as db:
        run = db.scalar(select(WatchRun).where(WatchRun.store_id == fx.store_id))
        assert run is not None
        assert run.notification_id == notes[0].id
        assert run.detections == 1


def test_a_detection_writes_no_meter_debit(migrated_instance):
    """A detection is not a publish (M6): the credit ledger stays empty."""
    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)
    _restage(fx, mpn="AW-3000", material="316 stainless")
    _tick(engine, seams, fx, now=dt.datetime(2026, 3, 15, tzinfo=dt.UTC))

    with build_sessionmaker(engine)() as db:
        entries = list(
            db.scalars(select(CreditLedgerEntry).where(CreditLedgerEntry.store_id == fx.store_id))
        )
    assert entries == []


def test_a_second_tick_on_the_same_content_detects_nothing_again(migrated_instance):
    """Content-hash detection is stateful: the change is drafted once, not every month."""
    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)
    _restage(fx, mpn="AW-3000", material="316 stainless")

    first = _tick(engine, seams, fx, now=dt.datetime(2026, 3, 15, tzinfo=dt.UTC))
    second = _tick(engine, seams, fx, now=dt.datetime(2026, 4, 15, tzinfo=dt.UTC))

    assert first.detections == 1
    assert second.checked == 1 and second.detections == 0
    assert len(_notifications(engine, fx.store_id)) == 1


# --- supersession -------------------------------------------------------------------------------
def test_a_superseded_part_number_is_swapped_in_place_and_recorded(migrated_instance):
    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)

    _restage(fx, mpn="AW-3100", material="6061 aluminium")
    outcome = _tick(engine, seams, fx, now=dt.datetime(2026, 3, 15, tzinfo=dt.UTC))

    assert outcome.detections == 1
    notes = _notifications(engine, fx.store_id)
    entry = notes[0].payload["entries"][0]
    assert entry["mode"] == "supersession"
    assert entry["part_number_from"] == "AW-3000"
    assert entry["part_number_to"] == "AW-3100"

    draft = [v for v in _versions(engine, fx.pdp_id) if v.kind == "draft"][0]
    body = draft.fields["description"]

    # Surgical: strip the appended line, map the new number back, and the live body returns.
    marker = f"<p>{DEFAULT_PREVIOUS_LABEL}:"
    assert marker in body
    core = body[: body.index(marker)]
    assert core.replace("AW-3100", "AW-3000") == _LIVE_BODY
    assert "Previous part numbers: AW-3000" in body
    # Load-bearing markup survived the surgical edit.
    assert '[size_chart id="7"]' in body
    assert '<div class="jdgm-widget"></div>' in body


def test_an_unbound_identifier_change_is_not_a_supersession(migrated_instance):
    """pdpd swaps a part number into a merchant's copy only for a fact they bound.

    The source's own identifier changing is not, by itself, permission to rewrite the page — the
    same rule unit 2 enforces on writes, applied to the recurring path.
    """
    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)
    with build_sessionmaker(engine)() as db:
        # Drop the one confirmed binding: the source still carries `mpn`, pdpd just was not told
        # it matters.
        db.execute(
            SourceFieldBinding.__table__.delete().where(SourceFieldBinding.store_id == fx.store_id)
        )
        db.commit()

    _restage(fx, mpn="AW-3100", material="6061 aluminium")
    outcome = _tick(engine, seams, fx, now=dt.datetime(2026, 3, 15, tzinfo=dt.UTC))

    assert outcome.detections == 1, "the source did change — the merchant is told that much"
    assert outcome.drafts == 0
    entry = _notifications(engine, fx.store_id)[0].payload["entries"][0]
    assert entry["mode"] != "supersession", "an unbound part number is not swapped into the copy"
    assert entry["outcome"] == "no_change_to_body"
    assert entry["part_number_from"] is None and entry["part_number_to"] is None
    assert [v for v in _versions(engine, fx.pdp_id) if v.kind == "draft"] == []


def test_a_supersession_draft_reverts_to_the_prior_version_at_no_credit_cost(migrated_instance):
    """The draft can be published by a person, and M4's revert then restores the prior version."""
    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)
    adapter = MockShopifyAdapter()
    adapter.write_fields(
        _GID,
        (
            MappedFieldWrite(
                field=PdpField.DESCRIPTION, platform_address="descriptionHtml", value=_LIVE_BODY
            ),
        ),
    )

    _restage(fx, mpn="AW-3100", material="6061 aluminium")
    _tick(engine, seams, fx, now=dt.datetime(2026, 3, 15, tzinfo=dt.UTC))
    draft = [v for v in _versions(engine, fx.pdp_id) if v.kind == "draft"][0]
    superseded_body = draft.fields["description"]

    # A person publishes the draft: the write connection and the push are theirs, not the watch's.
    with build_sessionmaker(engine)() as db:
        db.add(
            StoreConnection(
                store_id=fx.store_id,
                scope="write",
                platform_identity_email=STORE_ACCOUNT_EMAIL,
                token_ref=f"store/{fx.store_id}/connection/write/token",
                granted_by=fx.user_id,
                status="active",
            )
        )
        db.commit()

    from pdpd.stores import publish as pub

    with build_sessionmaker(engine)() as db:
        published = pub.publish_pdp(
            db,
            store_id=fx.store_id,
            pdp_id=fx.pdp_id,
            user_id=fx.user_id,
            adapter=adapter,
            blobs=seams.blobs,
            gateway=seams.model,
            candidate_fields={"description": superseded_body},
        )
        db.commit()
    assert published.status == pub.PUBLISHED, published.message
    assert adapter.read_product(_GID).description_html == superseded_body

    with build_sessionmaker(engine)() as db:
        credits_after_publish = len(
            list(
                db.scalars(
                    select(CreditLedgerEntry).where(
                        CreditLedgerEntry.store_id == fx.store_id,
                        CreditLedgerEntry.kind == "meter_debit",
                    )
                )
            )
        )

    # M4 revert: back to the baseline, and the revert itself bills nothing.
    with build_sessionmaker(engine)() as db:
        outcome = rev.revert_pdp_to_version(
            db,
            store_id=fx.store_id,
            version_id=fx.baseline_id,
            user_id=fx.user_id,
            adapter=adapter,
            blobs=seams.blobs,
            gateway=seams.model,
            confirmed=True,
        )
        db.commit()
    assert outcome.status == pub.PUBLISHED, outcome.message
    assert adapter.read_product(_GID).description_html == _LIVE_BODY

    with build_sessionmaker(engine)() as db:
        credits_after_revert = len(
            list(
                db.scalars(
                    select(CreditLedgerEntry).where(
                        CreditLedgerEntry.store_id == fx.store_id,
                        CreditLedgerEntry.kind == "meter_debit",
                    )
                )
            )
        )
    assert credits_after_revert == credits_after_publish, "a revert emits no billable event"


# --- on-demand ----------------------------------------------------------------------------------
def test_the_on_demand_check_ignores_placement_but_not_the_content_hash(migrated_instance):
    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)

    # The 2nd is nowhere near the placed 15th, but a person asked.
    with build_sessionmaker(engine)() as db:
        watch = db.get(SourceWatch, fx.watch_id)
        unchanged = watch_service.run_watches(
            db,
            store_id=fx.store_id,
            watches=(watch,),
            now=dt.datetime(2026, 3, 2, tzinfo=dt.UTC),
            gateway=seams.model,
            blobs=seams.blobs,
            fetcher=fx.fetcher,
            trigger="on_demand",
        )
        db.commit()
    assert unchanged.checked == 1 and unchanged.detections == 0
    assert unchanged.notification_id is None

    _restage(fx, mpn="AW-3000", material="316 stainless")
    with build_sessionmaker(engine)() as db:
        watch = db.get(SourceWatch, fx.watch_id)
        changed = watch_service.run_watches(
            db,
            store_id=fx.store_id,
            watches=(watch,),
            now=dt.datetime(2026, 3, 3, tzinfo=dt.UTC),
            gateway=seams.model,
            blobs=seams.blobs,
            fetcher=fx.fetcher,
            trigger="on_demand",
        )
        db.commit()
    assert changed.detections == 1
    assert changed.notification_id is not None


def test_a_paused_watch_is_never_due(migrated_instance):
    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)
    with build_sessionmaker(engine)() as db:
        watch_service.set_watch_enabled(
            db, store_id=fx.store_id, watch_id=fx.watch_id, enabled=False
        )
        db.commit()

    _restage(fx, mpn="AW-3100", material="316 stainless")
    outcome = _tick(engine, seams, fx, now=dt.datetime(2026, 3, 15, tzinfo=dt.UTC))

    assert outcome.checked == 0 and outcome.detections == 0
    assert _notifications(engine, fx.store_id) == []


def test_detection_compares_the_watchs_own_memory_not_the_refreshed_source_row(
    migrated_instance,
):
    """The state that decides "changed" is the watch's memory, not the source row's hash.

    The source row is refreshed whenever the watch adopts a new extract, so comparing a fresh read
    against that row would be comparing it with itself. Here the row is put *ahead* of the watch —
    it already carries the new content — and the tick must still report a change, because the
    **watch** has never seen it.
    """
    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)

    new_page = _page(mpn="AW-3000", material="316 stainless")
    fx.fetcher.register(_SOURCE_URL, new_page)
    with build_sessionmaker(engine)() as db:
        fresh = parse_web_source(_SOURCE_URL, fx.fetcher)
        source = db.get(ExternalSource, fx.source_id)
        source.content_hash = fresh.content_hash  # the row is already up to date…
        watch = db.get(SourceWatch, fx.watch_id)
        assert watch.last_content_hash != fresh.content_hash  # …but the watch is not
        db.commit()

    outcome = _tick(engine, seams, fx, now=dt.datetime(2026, 3, 15, tzinfo=dt.UTC))
    assert outcome.detections == 1, "the watch had never seen this content"


# --- the queue actually carries this kind ---------------------------------------------------------
def test_a_worker_claims_and_runs_a_watch_job(migrated_instance):
    """The tick is a real queue job: a worker built for this instance claims and drives it."""
    from pdpd.workers.runtime import Worker

    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)
    _restage(fx, mpn="AW-3000", material="316 stainless")

    with build_sessionmaker(engine)() as db:
        job = queue.enqueue(
            db,
            store_id=fx.store_id,
            kind="watch",
            payload={
                "trigger": "on_demand",
                "watch_ids": [str(fx.watch_id)],
                "now": dt.datetime(2026, 3, 3, tzinfo=dt.UTC).isoformat(),
            },
        )
        db.commit()
        job_id = job.id

    worker = Worker(engine, seams=_seams_with(seams, fx.fetcher))
    assert "watch" in worker.kinds
    assert worker.run_once() is True

    with build_sessionmaker(engine)() as db:
        done = db.get(type(job), job_id)
        assert done.state == "succeeded", done.progress
        assert done.progress["detections"] == 1
        assert done.progress["drafts"] == 1
    assert len(_notifications(engine, fx.store_id)) == 1


# --- an uploaded source has no remote to re-read ------------------------------------------------
def test_a_spreadsheet_source_reports_that_it_cannot_be_re_read(migrated_instance):
    """Honesty: pdpd holds the merchant's bytes, so it says so rather than implying a check."""
    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)
    with build_sessionmaker(engine)() as db:
        source = ingest_source(
            db,
            store_id=fx.store_id,
            user_id=fx.user_id,
            kind=SourceKind.SPREADSHEET,
            attestation=Attestation(accepted=True, version=ATTESTATION_VERSION),
            gateway=seams.model,
            fetcher=fx.fetcher,
            raw=b"Name,MPN\nWidget,AW-3000\n",
            filename="parts.csv",
        )
        assert source.source_id is not None
        watch = watch_service.create_watch(
            db,
            store_id=fx.store_id,
            source_id=source.source_id,
            user_id=fx.user_id,
            preset=WatchPreset.MONTHLY.value,
            day_of_month=1,
            now=dt.datetime(2026, 3, 1, tzinfo=dt.UTC),
        )
        outcome = watch_service.run_watches(
            db,
            store_id=fx.store_id,
            watches=(watch,),
            now=dt.datetime(2026, 4, 1, tzinfo=dt.UTC),
            gateway=seams.model,
            blobs=seams.blobs,
            fetcher=fx.fetcher,
            trigger="scheduled",
        )
        db.commit()

    assert outcome.detections == 0
    assert outcome.checks[0].outcome is watch_service.CheckOutcome.NOT_REMOTELY_CHECKABLE


# --- ADR 0004: the re-read clears the same gates the first ingest did ----------------------------
_BLOCKLISTED_URL = "https://www.amazon.com/dp/B00WIDGET3000"


def test_a_source_blocklisted_since_ingest_stops_the_next_tick_without_fetching(migrated_instance):
    """The blocklist / no-crawl gate runs again on every scheduled re-read (ADR 0004).

    The gate is what stops a watch placed before a host joined the blocklist from re-fetching that
    host every month forever. The refused URL is **staged in the fetch seam**, so a fetch would have
    *succeeded* — the empty request log is the gate refusing, not a fetch that had nowhere to go.

    Counterfactual (run): neutering ``refusal = pre_fetch_url_refusal(source.origin)`` in
    :func:`~pdpd.sources.watch.recheck_source` fails this test with the outcome back as
    ``CheckOutcome.CHANGED``, carrying a digest entry with ``part_number_from='AW-3000',
    part_number_to='AW-3100'`` — the blocklisted host really was fetched and drafted from.
    """
    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)
    fx.fetcher.register(_BLOCKLISTED_URL, _page(mpn="AW-3100", material="316 stainless"))
    with build_sessionmaker(engine)() as db:
        # The host was fine at ingest; it is on the blocklist now.
        db.get(ExternalSource, fx.source_id).origin = _BLOCKLISTED_URL
        db.commit()
    log_before = fx.fetcher.request_log

    with build_sessionmaker(engine)() as db:
        watch = db.get(SourceWatch, fx.watch_id)
        outcome = watch_service.run_watches(
            db,
            store_id=fx.store_id,
            watches=(watch,),
            now=dt.datetime(2026, 3, 15, tzinfo=dt.UTC),
            gateway=seams.model,
            blobs=seams.blobs,
            fetcher=fx.fetcher,
            trigger="scheduled",
        )
        db.commit()

    assert outcome.checked == 1, "the watch ran — it was the gate that stopped it, not placement"
    assert outcome.checks[0].outcome is watch_service.CheckOutcome.RECHECK_REFUSED
    assert outcome.checks[0].detail == "blocklisted_marketplace"
    assert fx.fetcher.request_log == log_before, "zero outbound attempts on a refused re-read"
    assert outcome.detections == 0
    assert outcome.entries == []
    assert outcome.notification_id is None
    assert _notifications(engine, fx.store_id) == []
    assert [v for v in _versions(engine, fx.pdp_id) if v.kind == "draft"] == []


# --- the draft cap the watch path must not push a store past -------------------------------------
def test_a_detection_at_the_draft_cap_reports_it_and_discards_nothing(migrated_instance):
    """At 10 drafts the watch reports ``draft_cap_reached`` — it never evicts someone's draft.

    The cap is the same one :mod:`pdpd.stores.editing` enforces on every human-initiated draft
    (spec 01 §4.3), and discarding is a human act. Counterfactual (run): removing the
    ``_draft_count(...) >= DRAFT_CAP`` guard from :func:`~pdpd.sources.watch._draft_for_pdp` fails
    this test with ``WatchJobOutcome(..., drafts=1, ...)`` — an eleventh draft on a capped page.
    """
    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)
    with build_sessionmaker(engine)() as db:
        for n in range(editing_service.DRAFT_CAP):
            body = f'<p class="prose">draft {n}</p>'
            db.add(
                PdpVersion(
                    store_id=fx.store_id,
                    pdp_id=fx.pdp_id,
                    content_hash=content_hash({"description": body}),
                    fields={"description": body},
                    kind="draft",
                    provenance="pdpd_push",
                )
            )
        db.commit()
    drafts_before = {v.id for v in _versions(engine, fx.pdp_id) if v.kind == "draft"}
    assert len(drafts_before) == editing_service.DRAFT_CAP

    _restage(fx, mpn="AW-3100", material="316 stainless")
    outcome = _tick(engine, seams, fx, now=dt.datetime(2026, 3, 15, tzinfo=dt.UTC))

    assert outcome.detections == 1, "the source did change — the merchant is still told"
    assert outcome.drafts == 0, "nothing was drafted over the cap"

    drafts_after = {v.id for v in _versions(engine, fx.pdp_id) if v.kind == "draft"}
    assert drafts_after == drafts_before, "not one existing draft was discarded or replaced"

    entries = _notifications(engine, fx.store_id)[0].payload["entries"]
    assert len(entries) == 1
    assert entries[0]["outcome"] == "draft_cap_reached"
    assert entries[0]["draft_version_id"] is None


# --- tenancy: the store is the boundary on BOTH ends of a link ----------------------------------
_VICTIM_BODY = '<p class="prose">VICTIM STORE COPY. Part AW-3000.</p>'


def _seed_victim_pdp(engine) -> tuple[uuid.UUID, uuid.UUID]:
    """A second real store with a live page whose body no other store may ever read."""
    victim = seed_connected_store(engine, email="victim@other-store.example")
    with build_sessionmaker(engine)() as db:
        pdp = Pdp(
            store_id=victim.store_id,
            platform_product_id="gid://shopify/Product/9999",
            url="https://victim.example/p/9999",
        )
        db.add(pdp)
        db.flush()
        db.add(
            PdpVersion(
                store_id=victim.store_id,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": _VICTIM_BODY}),
                fields={"description": _VICTIM_BODY},
                kind="baseline",
                provenance="pdpd_push",
            )
        )
        db.commit()
        return victim.store_id, pdp.id


def test_a_pdp_of_another_store_cannot_be_linked_to_this_stores_source(migrated_instance):
    """Both ends of a link are checked. Validating only the source lets a member of store A attach
    their source to store B's page — after which the watch reads B's body and writes a version row
    against B's page. The refusal is the already-declared ``pdp_not_found`` code (D-023)."""
    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)
    victim_store_id, victim_pdp_id = _seed_victim_pdp(engine)
    assert victim_store_id != fx.store_id

    with build_sessionmaker(engine)() as db:
        with pytest.raises(watch_service.WatchError) as exc:
            watch_service.link_source_to_pdp(
                db,
                store_id=fx.store_id,
                source_id=fx.source_id,
                pdp_id=victim_pdp_id,
                user_id=fx.user_id,
            )
        assert exc.value.reason is watch_service.WatchReason.PDP_NOT_FOUND
        db.rollback()

    with build_sessionmaker(engine)() as db:
        links = list(db.scalars(select(SourcePdpLink).where(SourcePdpLink.pdp_id == victim_pdp_id)))
    assert links == [], "no attachment to another store's page survives the refusal"


def test_a_forged_link_still_reads_no_other_stores_body_and_writes_no_row(migrated_instance):
    """Defence in depth, below the link guard: the version read is store-scoped too.

    The link row here is inserted **directly**, bypassing :func:`link_source_to_pdp` entirely — so
    this asserts what happens if any future caller reaches ``_draft_for_pdp`` with a foreign
    ``pdp_id``. ``loadable_version`` filters on the owning store, so the run reports
    ``no_loadable_version`` and the victim's page gains no row and leaks no body.
    """
    engine, seams = migrated_instance.engine, migrated_instance.seams
    fx = _seed(engine, seams)
    _victim_store_id, victim_pdp_id = _seed_victim_pdp(engine)

    with build_sessionmaker(engine)() as db:
        db.add(
            SourcePdpLink(
                store_id=fx.store_id,
                source_id=fx.source_id,
                pdp_id=victim_pdp_id,
                linked_by=fx.user_id,
            )
        )
        db.commit()

    _restage(fx, mpn="AW-3100", material="316 stainless")
    with build_sessionmaker(engine)() as db:
        watch = db.get(SourceWatch, fx.watch_id)
        outcome = watch_service.run_watches(
            db,
            store_id=fx.store_id,
            watches=(watch,),
            now=dt.datetime(2026, 3, 15, tzinfo=dt.UTC),
            gateway=seams.model,
            blobs=seams.blobs,
            fetcher=fx.fetcher,
            trigger="scheduled",
        )
        db.commit()

    assert outcome.detections == 1, "the source did change — the refusal is about the page, not it"
    foreign = [e for e in outcome.entries if e.pdp_id == victim_pdp_id]
    assert len(foreign) == 1
    assert foreign[0].outcome is watch_service.DetectionOutcome.NO_LOADABLE_VERSION
    assert foreign[0].draft_version_id is None

    victim_versions = _versions(engine, victim_pdp_id)
    assert [v.kind for v in victim_versions] == ["baseline"], "no row was written against the page"
    assert all(v.store_id != fx.store_id for v in victim_versions)

    # And nothing anywhere in this store carries the other store's copy.
    with build_sessionmaker(engine)() as db:
        mine = list(db.scalars(select(PdpVersion).where(PdpVersion.store_id == fx.store_id)))
    assert all(_VICTIM_BODY not in str(v.fields) for v in mine)
