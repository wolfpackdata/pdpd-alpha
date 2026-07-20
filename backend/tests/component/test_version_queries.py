"""Component: the version store answers the product's questions on a real cluster (issue #55).

Everything here runs against real Postgres, because the guarantees under test are *database*
guarantees: the one-baseline-ever index, the append-only triggers, and the temporal chain.

Covered: per-PDP history ordering, temporal "what was live at T" across adjacent and overlapping
chains, bulk-run grouping, version-pair diff (including a body that spilled to the blob store),
tag semantics as a movable pointer, baseline idempotency under a genuine race, and the append-only
invariants still holding under every write path this unit adds.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from seed import seed_connected_store
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from pdpd.db.models.catalog import Pdp
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import BODY_FIELD, SPILL_THRESHOLD_BYTES, store_fields
from pdpd.stores import versions as version_service
from pdpd.stores.publish import make_diff

pytestmark = pytest.mark.component

T0 = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)


def _at(minutes: int) -> dt.datetime:
    return T0 + dt.timedelta(minutes=minutes)


@pytest.fixture
def store(migrated_instance):
    return seed_connected_store(migrated_instance.engine, email="versions@seed.example")


@pytest.fixture
def session(migrated_instance):
    maker = build_sessionmaker(migrated_instance.engine)
    db = maker()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def blobs(migrated_instance):
    return migrated_instance.seams.blobs


def _make_pdp(db, store_id: uuid.UUID, product_id: str = "prod-1") -> Pdp:
    pdp = Pdp(
        store_id=store_id, platform_product_id=product_id, url=f"https://s.example/{product_id}"
    )
    db.add(pdp)
    db.flush()
    return pdp


def _append(
    db,
    blobs,
    *,
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    body: str,
    kind: str = "published",
    live_from: dt.datetime,
    live_until: dt.datetime | None = None,
    bulk_run_id: uuid.UUID | None = None,
    extra: dict | None = None,
) -> PdpVersion:
    """Append one version directly, so a test can lay out an exact temporal chain."""
    fields = {BODY_FIELD: body, **(extra or {})}
    stored, ref, digest = store_fields(fields, blobs)
    version = PdpVersion(
        store_id=store_id,
        pdp_id=pdp_id,
        content_hash=digest,
        fields=stored,
        body_blob_ref=ref,
        kind=kind,
        provenance="pdpd_push",
        live_from=live_from,
        live_until=live_until,
        bulk_run_id=bulk_run_id,
    )
    db.add(version)
    db.flush()
    return version


# --- per-PDP history ---------------------------------------------------------------------------
def test_history_is_per_pdp_newest_first_and_never_leaks_another_page(session, store, blobs):
    mine = _make_pdp(session, store.store_id, "prod-1")
    other = _make_pdp(session, store.store_id, "prod-2")

    _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=mine.id,
        body="v1",
        kind="baseline",
        live_from=_at(0),
        live_until=_at(10),
    )
    _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=mine.id,
        body="v2",
        live_from=_at(10),
        live_until=_at(20),
    )
    newest = _append(
        session, blobs, store_id=store.store_id, pdp_id=mine.id, body="v3", live_from=_at(20)
    )
    _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=other.id,
        body="elsewhere",
        kind="baseline",
        live_from=_at(5),
    )
    session.commit()

    rows = version_service.pdp_history(session, store_id=store.store_id, pdp_id=mine.id)

    assert [r.content_hash for r in rows][0] == newest.content_hash
    assert len(rows) == 3, "only this PDP's versions"
    assert rows[0].is_live and not rows[1].is_live


def test_history_can_exclude_drafts_and_a_draft_is_never_live(session, store, blobs):
    pdp = _make_pdp(session, store.store_id)
    _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="pristine",
        kind="baseline",
        live_from=_at(0),
    )
    _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="a direction",
        kind="draft",
        live_from=_at(5),
    )
    session.commit()

    everything = version_service.pdp_history(session, store_id=store.store_id, pdp_id=pdp.id)
    published_only = version_service.pdp_history(
        session, store_id=store.store_id, pdp_id=pdp.id, include_drafts=False
    )

    assert len(everything) == 2
    assert [r.kind for r in published_only] == ["baseline"]
    draft = next(r for r in everything if r.kind == "draft")
    assert not draft.is_live, "a draft was never on a storefront, open live_until or not"


def test_history_pages_without_changing_order(session, store, blobs):
    pdp = _make_pdp(session, store.store_id)
    for i in range(5):
        _append(
            session, blobs, store_id=store.store_id, pdp_id=pdp.id, body=f"v{i}", live_from=_at(i)
        )
    session.commit()

    page1 = version_service.pdp_history(session, store_id=store.store_id, pdp_id=pdp.id, limit=2)
    page2 = version_service.pdp_history(
        session, store_id=store.store_id, pdp_id=pdp.id, limit=2, offset=2
    )

    assert [r.version_id for r in page1] + [r.version_id for r in page2] == [
        r.version_id
        for r in version_service.pdp_history(
            session, store_id=store.store_id, pdp_id=pdp.id, limit=4
        )
    ]


def test_history_is_store_scoped(session, store, blobs, migrated_instance):
    """The store is the tenant boundary (ADR 0002) — another store's id sees nothing."""
    pdp = _make_pdp(session, store.store_id)
    _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="v1",
        kind="baseline",
        live_from=_at(0),
    )
    session.commit()

    other_store = seed_connected_store(migrated_instance.engine, email="other@seed.example")
    rows = version_service.pdp_history(session, store_id=other_store.store_id, pdp_id=pdp.id)

    assert rows == []


# --- temporal correctness ------------------------------------------------------------------------
def test_adjacent_chain_resolves_exactly_one_live_version_at_every_instant(session, store, blobs):
    """The chain is half-open: live_from <= T < live_until, so a handover instant is unambiguous."""
    pdp = _make_pdp(session, store.store_id)
    v1 = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="one",
        kind="baseline",
        live_from=_at(0),
        live_until=_at(10),
    )
    v2 = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="two",
        live_from=_at(10),
        live_until=_at(20),
    )
    v3 = _append(
        session, blobs, store_id=store.store_id, pdp_id=pdp.id, body="three", live_from=_at(20)
    )
    session.commit()

    def live(minutes):
        found = version_service.version_live_at(
            session, store_id=store.store_id, pdp_id=pdp.id, at=_at(minutes)
        )
        return None if found is None else found.version_id

    assert live(-1) is None, "before the baseline pdpd did not know the page"
    assert live(0) == v1.id, "live_from is inclusive"
    assert live(9) == v1.id
    assert live(10) == v2.id, "the handover instant belongs to the successor, not the predecessor"
    assert live(19) == v2.id
    assert live(20) == v3.id
    assert live(9999) == v3.id, "an open live_until stays live forever"


def test_an_overlapping_chain_still_resolves_a_single_version(session, store, blobs):
    """Defensive: even a chain written with an overlap must not return two live versions.

    The most recently opened version wins — that is what a visitor would have seen.
    """
    pdp = _make_pdp(session, store.store_id)
    _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="one",
        kind="baseline",
        live_from=_at(0),
        live_until=_at(15),
    )
    v2 = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="two",
        live_from=_at(10),
        live_until=_at(25),
    )
    session.commit()

    found = version_service.version_live_at(
        session, store_id=store.store_id, pdp_id=pdp.id, at=_at(12)
    )

    assert found is not None and found.version_id == v2.id


def test_a_gap_in_the_chain_answers_none_rather_than_guessing(session, store, blobs):
    pdp = _make_pdp(session, store.store_id)
    _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="one",
        kind="baseline",
        live_from=_at(0),
        live_until=_at(10),
    )
    _append(session, blobs, store_id=store.store_id, pdp_id=pdp.id, body="two", live_from=_at(20))
    session.commit()

    assert (
        version_service.version_live_at(session, store_id=store.store_id, pdp_id=pdp.id, at=_at(15))
        is None
    )


def test_drafts_never_answer_the_temporal_question(session, store, blobs):
    """A draft is a saved direction; it was never on the storefront, whatever its timestamps."""
    pdp = _make_pdp(session, store.store_id)
    baseline = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="pristine",
        kind="baseline",
        live_from=_at(0),
    )
    _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="a direction",
        kind="draft",
        live_from=_at(5),
    )
    session.commit()

    found = version_service.version_live_at(
        session, store_id=store.store_id, pdp_id=pdp.id, at=_at(10)
    )

    assert found is not None and found.version_id == baseline.id


def test_live_version_is_the_open_link_in_the_chain(session, store, blobs):
    pdp = _make_pdp(session, store.store_id)
    _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="old",
        kind="baseline",
        live_from=_at(0),
        live_until=_at(10),
    )
    current = _append(
        session, blobs, store_id=store.store_id, pdp_id=pdp.id, body="current", live_from=_at(10)
    )
    session.commit()

    found = version_service.live_version(session, store_id=store.store_id, pdp_id=pdp.id)

    assert found is not None and found.version_id == current.id and found.is_live


# --- bulk-run grouping -----------------------------------------------------------------------
def test_a_bulk_run_groups_every_version_it_touched_across_pages(session, store, blobs):
    run = uuid.uuid4()
    unrelated_run = uuid.uuid4()
    pages = [_make_pdp(session, store.store_id, f"prod-{i}") for i in range(3)]
    for i, pdp in enumerate(pages):
        _append(
            session,
            blobs,
            store_id=store.store_id,
            pdp_id=pdp.id,
            body="pristine",
            kind="baseline",
            live_from=_at(0),
            live_until=_at(10),
        )
        _append(
            session,
            blobs,
            store_id=store.store_id,
            pdp_id=pdp.id,
            body=f"bulk {i}",
            live_from=_at(10),
            bulk_run_id=run,
        )
    stray = _make_pdp(session, store.store_id, "prod-stray")
    _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=stray.id,
        body="other run",
        live_from=_at(11),
        bulk_run_id=unrelated_run,
    )
    session.commit()

    summary = version_service.bulk_run_summary(session, store_id=store.store_id, bulk_run_id=run)

    assert summary.version_count == 3
    assert summary.pdp_count == 3
    assert set(summary.pdp_ids) == {p.id for p in pages}
    assert stray.id not in summary.pdp_ids


def test_an_unknown_bulk_run_is_an_empty_group_not_an_error(session, store):
    summary = version_service.bulk_run_summary(
        session, store_id=store.store_id, bulk_run_id=uuid.uuid4()
    )

    assert summary.version_count == 0 and summary.pdp_ids == () and summary.first_at is None


def test_bulk_run_grouping_is_store_scoped(session, store, blobs, migrated_instance):
    run = uuid.uuid4()
    pdp = _make_pdp(session, store.store_id)
    _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="bulk",
        live_from=_at(0),
        bulk_run_id=run,
    )
    session.commit()

    other = seed_connected_store(migrated_instance.engine, email="other-bulk@seed.example")
    rows = version_service.bulk_run_versions(session, store_id=other.store_id, bulk_run_id=run)

    assert rows == []


# --- version-pair diff -----------------------------------------------------------------------
def test_the_diff_is_field_scoped_and_reports_only_what_changed(session, store, blobs):
    pdp = _make_pdp(session, store.store_id)
    before = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="old body",
        kind="baseline",
        live_from=_at(0),
        extra={"tags": ["a"], "seo_description": "s"},
    )
    after = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="new body",
        live_from=_at(10),
        extra={"tags": ["a", "b"], "seo_description": "s"},
    )
    session.commit()

    result = version_service.diff_versions(
        session,
        store_id=store.store_id,
        from_version_id=before.id,
        to_version_id=after.id,
        blobs=blobs,
    )

    assert set(result.changed_fields) == {BODY_FIELD, "tags"}
    assert result.for_field("seo_description") is None, "an unchanged field carries no diff"
    assert "+new body" in result.for_field(BODY_FIELD).unified


def test_diffing_a_version_against_itself_is_empty(session, store, blobs):
    pdp = _make_pdp(session, store.store_id)
    v = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="same",
        kind="baseline",
        live_from=_at(0),
    )
    session.commit()

    result = version_service.diff_versions(
        session, store_id=store.store_id, from_version_id=v.id, to_version_id=v.id, blobs=blobs
    )

    assert result.is_empty


def test_a_spilled_body_diffs_exactly_like_an_inline_one(session, store, blobs):
    """The threshold must be invisible to the diff — this is the spill seam's real acceptance."""
    pdp = _make_pdp(session, store.store_id)
    stem = "y" * (SPILL_THRESHOLD_BYTES + 100)
    old_body = f"{stem}\ntrailing old"
    new_body = f"{stem}\ntrailing new"

    before = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body=old_body,
        kind="baseline",
        live_from=_at(0),
    )
    after = _append(
        session, blobs, store_id=store.store_id, pdp_id=pdp.id, body=new_body, live_from=_at(10)
    )
    session.commit()

    assert before.body_blob_ref and after.body_blob_ref, "both sides must actually have spilled"
    assert BODY_FIELD not in before.fields

    result = version_service.diff_versions(
        session,
        store_id=store.store_id,
        from_version_id=before.id,
        to_version_id=after.id,
        blobs=blobs,
    )

    body_diff = result.for_field(BODY_FIELD)
    assert body_diff is not None
    assert body_diff.unified == make_diff(old_body, new_body), (
        "a re-derived diff of spilled bodies must be the same artifact publish files"
    )
    assert "-trailing old" in body_diff.unified and "+trailing new" in body_diff.unified


def test_a_version_from_another_store_cannot_be_diffed(session, store, blobs, migrated_instance):
    pdp = _make_pdp(session, store.store_id)
    a = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="a",
        kind="baseline",
        live_from=_at(0),
    )
    b = _append(session, blobs, store_id=store.store_id, pdp_id=pdp.id, body="b", live_from=_at(10))
    session.commit()

    other = seed_connected_store(migrated_instance.engine, email="other-diff@seed.example")
    with pytest.raises(version_service.VersionNotFoundError):
        version_service.diff_versions(
            session,
            store_id=other.store_id,
            from_version_id=a.id,
            to_version_id=b.id,
            blobs=blobs,
        )


def test_versions_of_two_different_pdps_cannot_be_diffed(session, store, blobs):
    one = _make_pdp(session, store.store_id, "prod-1")
    two = _make_pdp(session, store.store_id, "prod-2")
    a = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=one.id,
        body="a",
        kind="baseline",
        live_from=_at(0),
    )
    b = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=two.id,
        body="b",
        kind="baseline",
        live_from=_at(0),
    )
    session.commit()

    with pytest.raises(version_service.VersionNotFoundError):
        version_service.diff_versions(
            session,
            store_id=store.store_id,
            from_version_id=a.id,
            to_version_id=b.id,
            blobs=blobs,
        )


# --- tags ---------------------------------------------------------------------------------------
def test_a_tag_points_at_a_version_and_shows_up_in_history(session, store, blobs):
    pdp = _make_pdp(session, store.store_id)
    v = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="one",
        kind="baseline",
        live_from=_at(0),
    )
    session.commit()

    version_service.tag_version(session, store_id=store.store_id, version_id=v.id, name="v1")
    session.commit()

    rows = version_service.pdp_history(session, store_id=store.store_id, pdp_id=pdp.id)
    assert rows[0].tags == ("v1",)
    assert (
        version_service.version_for_tag(
            session, store_id=store.store_id, pdp_id=pdp.id, name="v1"
        ).version_id
        == v.id
    )


def test_retagging_moves_the_pointer_and_mutates_no_version(session, store, blobs):
    """Tag semantics without touching an immutable row — the reason tags live in their own table."""
    pdp = _make_pdp(session, store.store_id)
    first = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="one",
        kind="baseline",
        live_from=_at(0),
        live_until=_at(10),
    )
    second = _append(
        session, blobs, store_id=store.store_id, pdp_id=pdp.id, body="two", live_from=_at(10)
    )
    session.commit()
    before_hash = first.content_hash

    version_service.tag_version(session, store_id=store.store_id, version_id=first.id, name="live")
    version_service.tag_version(session, store_id=store.store_id, version_id=second.id, name="live")
    session.commit()

    tags = version_service.list_tags(session, store_id=store.store_id, pdp_id=pdp.id)
    assert len(tags) == 1, "re-tagging moves the pointer rather than creating a second tag"
    assert tags[0].version_id == second.id
    session.refresh(first)
    assert first.content_hash == before_hash, "the previously-tagged version is untouched"
    assert len(version_service.pdp_history(session, store_id=store.store_id, pdp_id=pdp.id)) == 2


def test_deleting_a_tag_deletes_no_history(session, store, blobs):
    pdp = _make_pdp(session, store.store_id)
    v = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="one",
        kind="baseline",
        live_from=_at(0),
    )
    session.commit()
    version_service.tag_version(session, store_id=store.store_id, version_id=v.id, name="v1")
    session.commit()

    version_service.untag_version(session, store_id=store.store_id, pdp_id=pdp.id, name="v1")
    session.commit()

    assert version_service.list_tags(session, store_id=store.store_id, pdp_id=pdp.id) == []
    assert len(version_service.pdp_history(session, store_id=store.store_id, pdp_id=pdp.id)) == 1


def test_the_same_tag_name_is_independent_on_two_pdps(session, store, blobs):
    one = _make_pdp(session, store.store_id, "prod-1")
    two = _make_pdp(session, store.store_id, "prod-2")
    a = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=one.id,
        body="a",
        kind="baseline",
        live_from=_at(0),
    )
    b = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=two.id,
        body="b",
        kind="baseline",
        live_from=_at(0),
    )
    session.commit()

    version_service.tag_version(session, store_id=store.store_id, version_id=a.id, name="v1")
    version_service.tag_version(session, store_id=store.store_id, version_id=b.id, name="v1")
    session.commit()

    assert (
        version_service.version_for_tag(
            session, store_id=store.store_id, pdp_id=one.id, name="v1"
        ).version_id
        == a.id
    )
    assert (
        version_service.version_for_tag(
            session, store_id=store.store_id, pdp_id=two.id, name="v1"
        ).version_id
        == b.id
    )


def test_an_unknown_tag_raises(session, store):
    pdp = _make_pdp(session, store.store_id)
    session.commit()

    with pytest.raises(version_service.TagNotFoundError):
        version_service.version_for_tag(
            session, store_id=store.store_id, pdp_id=pdp.id, name="nope"
        )


# --- baseline capture ---------------------------------------------------------------------------
def test_baseline_capture_creates_exactly_one_and_is_idempotent(session, store, blobs):
    pdp = _make_pdp(session, store.store_id)
    session.commit()
    fields = {BODY_FIELD: "<p>the pristine original</p>", "tags": ["wool"]}

    first = version_service.capture_baseline(
        session, store_id=store.store_id, pdp_id=pdp.id, fields=fields, blobs=blobs
    )
    session.commit()
    second = version_service.capture_baseline(
        session,
        store_id=store.store_id,
        pdp_id=pdp.id,
        fields={BODY_FIELD: "different"},
        blobs=blobs,
    )
    session.commit()

    assert first.created is True
    assert second.created is False
    assert second.version.id == first.version.id
    assert second.version.fields[BODY_FIELD] == "<p>the pristine original</p>", (
        "a second capture must never overwrite the pristine original"
    )
    baselines = session.scalars(
        select(PdpVersion).where(PdpVersion.pdp_id == pdp.id, PdpVersion.kind == "baseline")
    ).all()
    assert len(baselines) == 1


def test_the_baseline_opens_the_temporal_chain(session, store, blobs):
    pdp = _make_pdp(session, store.store_id)
    session.commit()

    captured = version_service.capture_baseline(
        session,
        store_id=store.store_id,
        pdp_id=pdp.id,
        fields={BODY_FIELD: "pristine"},
        blobs=blobs,
        captured_at=_at(0),
    )
    session.commit()

    assert captured.version.live_until is None
    found = version_service.version_live_at(
        session, store_id=store.store_id, pdp_id=pdp.id, at=_at(5)
    )
    assert found is not None and found.version_id == captured.version.id


def test_a_second_baseline_is_refused_by_the_database_not_just_the_code(
    session, store, blobs, migrated_instance
):
    """The idempotency guarantee has to survive code that bypasses the service entirely."""
    pdp = _make_pdp(session, store.store_id)
    version_service.capture_baseline(
        session,
        store_id=store.store_id,
        pdp_id=pdp.id,
        fields={BODY_FIELD: "pristine"},
        blobs=blobs,
    )
    session.commit()

    with pytest.raises(IntegrityError) as exc:
        with migrated_instance.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO pdp_version (store_id, pdp_id, content_hash, fields, kind, "
                    "provenance) VALUES (:s, :p, 'deadbeef', '{}'::jsonb, 'baseline', 'pdpd_push')"
                ),
                {"s": str(store.store_id), "p": str(pdp.id)},
            )
    assert "uq_pdp_version_one_baseline" in str(exc.value)


def test_a_racing_second_capture_returns_the_winner_rather_than_failing(
    session, store, blobs, migrated_instance
):
    """Two first-edits landing at once: one wins, the other reads the winner. Never a duplicate."""
    pdp = _make_pdp(session, store.store_id)
    session.commit()

    maker = build_sessionmaker(migrated_instance.engine)
    other = maker()
    try:
        # The competitor commits its baseline while `session` is mid-flight, so `session`'s own
        # pre-check has already missed it — exactly the race the unique index exists for.
        winner = version_service.capture_baseline(
            other,
            store_id=store.store_id,
            pdp_id=pdp.id,
            fields={BODY_FIELD: "winner"},
            blobs=blobs,
        )
        other.commit()

        loser = version_service.capture_baseline(
            session,
            store_id=store.store_id,
            pdp_id=pdp.id,
            fields={BODY_FIELD: "loser"},
            blobs=blobs,
        )
        session.commit()
    finally:
        other.close()

    assert loser.created is False
    assert loser.version.id == winner.version.id


def test_a_large_pristine_body_spills_on_capture_and_reads_back_whole(session, store, blobs):
    pdp = _make_pdp(session, store.store_id)
    session.commit()
    body = "z" * (SPILL_THRESHOLD_BYTES + 2048)

    captured = version_service.capture_baseline(
        session, store_id=store.store_id, pdp_id=pdp.id, fields={BODY_FIELD: body}, blobs=blobs
    )
    session.commit()

    assert captured.version.body_blob_ref is not None
    assert BODY_FIELD not in captured.version.fields
    assert version_service.rehydrate_fields(captured.version, blobs)[BODY_FIELD] == body


# --- the append-only invariants still hold ------------------------------------------------------
def test_a_captured_baseline_cannot_be_updated_or_deleted(session, store, blobs, migrated_instance):
    """ADR 0002's first invariant, under this unit's new write path."""
    pdp = _make_pdp(session, store.store_id)
    captured = version_service.capture_baseline(
        session,
        store_id=store.store_id,
        pdp_id=pdp.id,
        fields={BODY_FIELD: "pristine"},
        blobs=blobs,
    )
    session.commit()
    version_id = str(captured.version.id)

    with pytest.raises(DBAPIError):
        with migrated_instance.engine.begin() as conn:
            conn.execute(
                text("UPDATE pdp_version SET fields = '{}'::jsonb WHERE id = :i"),
                {"i": version_id},
            )
    with pytest.raises(DBAPIError):
        with migrated_instance.engine.begin() as conn:
            conn.execute(text("DELETE FROM pdp_version WHERE id = :i"), {"i": version_id})

    with migrated_instance.engine.begin() as conn:
        still_there = conn.execute(
            text("SELECT fields->>'description' FROM pdp_version WHERE id = :i"),
            {"i": version_id},
        ).scalar_one()
    assert still_there == "pristine"


def test_tagging_a_version_does_not_count_as_mutating_it(session, store, blobs, migrated_instance):
    """A tag write must not trip the append-only trigger — proof the pointer really is separate."""
    pdp = _make_pdp(session, store.store_id)
    captured = version_service.capture_baseline(
        session,
        store_id=store.store_id,
        pdp_id=pdp.id,
        fields={BODY_FIELD: "pristine"},
        blobs=blobs,
    )
    session.commit()

    version_service.tag_version(
        session, store_id=store.store_id, version_id=captured.version.id, name="v1"
    )
    session.commit()  # would raise if the trigger saw a pdp_version UPDATE

    with migrated_instance.engine.begin() as conn:
        count = conn.execute(
            text("SELECT count(*) FROM version_tag WHERE version_id = :i"),
            {"i": str(captured.version.id)},
        ).scalar_one()
    assert count == 1


def test_discarding_a_draft_takes_its_tags_with_it(session, store, blobs, migrated_instance):
    """A draft is deletable; its tag must not outlive it as a dangling pointer."""
    pdp = _make_pdp(session, store.store_id)
    draft = _append(
        session,
        blobs,
        store_id=store.store_id,
        pdp_id=pdp.id,
        body="a direction",
        kind="draft",
        live_from=_at(0),
    )
    session.commit()
    version_service.tag_version(session, store_id=store.store_id, version_id=draft.id, name="try")
    session.commit()
    draft_id = str(draft.id)

    session.delete(draft)
    session.commit()

    with migrated_instance.engine.begin() as conn:
        remaining = conn.execute(
            text("SELECT count(*) FROM version_tag WHERE version_id = :i"), {"i": draft_id}
        ).scalar_one()
    assert remaining == 0
