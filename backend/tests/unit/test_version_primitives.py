"""Unit: the version store's pure pieces — spill round-trip, the diff artifact, tag names (#55).

No database here. These are the primitives every version-store path shares, so a bug in one of
them is a bug in history, diff, revert and the metrics baseline at once.
"""

from __future__ import annotations

import pytest

from pdpd.db.version_store import (
    BODY_FIELD,
    SPILL_THRESHOLD_BYTES,
    content_hash,
    load_fields,
    maybe_spill,
    store_fields,
    unified_diff_text,
)
from pdpd.seams.blobstore import FilesystemBlobStore, content_digest
from pdpd.stores import versions as version_service
from pdpd.stores.publish import make_diff

pytestmark = pytest.mark.unit


@pytest.fixture
def blobs(tmp_path):
    return FilesystemBlobStore(tmp_path / "blobs")


def _big_body(size: int) -> str:
    """A body of exactly ``size`` ASCII bytes (so byte length and character length agree)."""
    return "x" * size


# --- the spill seam --------------------------------------------------------------------------
def test_a_small_body_stays_inline_and_no_blob_is_written(blobs, tmp_path):
    fields = {BODY_FIELD: "<p>short</p>", "tags": ["a", "b"]}

    stored, ref, digest = store_fields(fields, blobs)

    assert ref is None
    assert stored[BODY_FIELD] == "<p>short</p>"
    assert digest == content_hash(fields)
    assert not list((tmp_path / "blobs").rglob("*")), "nothing should have spilled"


def test_a_body_over_the_threshold_spills_and_the_row_keeps_only_the_pointer(blobs):
    body = _big_body(SPILL_THRESHOLD_BYTES + 1)
    fields = {BODY_FIELD: body, "tags": ["a"]}

    stored, ref, _digest = store_fields(fields, blobs)

    assert ref == content_digest(body.encode("utf-8"))
    assert BODY_FIELD not in stored, "the spilled body must not also sit on the row"
    assert stored["tags"] == ["a"], "unspilled fields stay inline"
    assert blobs.get(ref).decode("utf-8") == body


def test_the_threshold_is_inclusive_at_the_boundary(blobs):
    """Exactly at the threshold stays inline; one byte over spills. Pins the boundary itself."""
    at_threshold, _ = maybe_spill(b"x" * SPILL_THRESHOLD_BYTES, blobs)
    over, over_ref = maybe_spill(b"x" * (SPILL_THRESHOLD_BYTES + 1), blobs)

    assert at_threshold is not None
    assert over is None and over_ref is not None


def test_reads_rehydrate_transparently_so_the_threshold_is_invisible(blobs):
    """The whole point of the seam: the logical fields survive a spill unchanged."""
    body = _big_body(SPILL_THRESHOLD_BYTES + 500)
    fields = {BODY_FIELD: body, "seo_description": "hello"}

    stored, ref, _ = store_fields(fields, blobs)
    assert load_fields(stored, ref, blobs) == fields


def test_the_content_hash_does_not_depend_on_where_the_body_landed(blobs):
    """Content addressing is over the *logical* content — storage location must never change it.

    If the hash moved with the spill decision, an identical body would dedupe differently either
    side of the threshold and the store would silently stop being content-addressed.
    """
    body = _big_body(SPILL_THRESHOLD_BYTES + 1)
    fields = {BODY_FIELD: body}

    _stored, _ref, digest = store_fields(fields, blobs)

    assert digest == content_hash(fields)


def test_identical_spilled_bodies_dedupe_to_one_blob(blobs, tmp_path):
    body = _big_body(SPILL_THRESHOLD_BYTES + 42)

    _s1, ref1, _ = store_fields({BODY_FIELD: body}, blobs)
    _s2, ref2, _ = store_fields({BODY_FIELD: body, "tags": ["other"]}, blobs)

    assert ref1 == ref2
    written = [p for p in (tmp_path / "blobs").rglob("*") if p.is_file()]
    assert len(written) == 1, "content addressing must store identical bodies once"


# --- the diff artifact -----------------------------------------------------------------------
def test_the_version_pair_diff_uses_the_same_primitive_publish_files():
    """`make_diff` is the publish artifact; both must be the same bytes, not merely similar."""
    old, new = "line one\nline two", "line one\nline two changed"

    assert make_diff(old, new) == unified_diff_text(old, new)


def test_an_unchanged_body_produces_an_empty_diff():
    assert unified_diff_text("same", "same") == ""


def test_the_diff_labels_the_sides_predecessor_and_published():
    out = unified_diff_text("a", "b")

    assert "--- predecessor" in out
    assert "+++ published" in out


def test_a_missing_side_diffs_against_empty_rather_than_crashing():
    assert "+new" in unified_diff_text("", "new")


# --- field rendering for the diff --------------------------------------------------------------
def test_list_valued_fields_diff_one_item_per_line():
    """Tags are a list; diffing them as one blob would report the whole field as changed."""
    rendered = version_service._as_text(["red", "wool", "throw"])

    assert rendered == "red\nwool\nthrow"


def test_none_renders_as_empty_not_the_string_none():
    assert version_service._as_text(None) == ""


# --- tag names -------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["v1", "v1.0.0", "pre-sale", "Holiday copy", "a" * 64])
def test_accepted_tag_names(name):
    assert version_service._validate_tag_name(name) == name


@pytest.mark.parametrize(
    "name",
    [
        "",
        "   ",
        "-leading-dash",
        ".leading-dot",
        "has/slash",
        "has:colon",
        "a" * 65,
    ],
)
def test_rejected_tag_names(name):
    with pytest.raises(version_service.InvalidTagNameError):
        version_service._validate_tag_name(name)


def test_tag_names_are_trimmed_not_rejected_for_surrounding_space():
    assert version_service._validate_tag_name("  v1  ") == "v1"
