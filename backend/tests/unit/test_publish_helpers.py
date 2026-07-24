"""Unit: the pure helpers of the publish pipeline (spec 01 §8a, spec 04 §5). No Postgres.

The conflict-detection signals, the diff, the write-payload scoping (mapped writable fields
only — never the title, never media), and the merchant-deleted-media reconciliation are pure
functions; this pins them without standing up a cluster.
"""

from __future__ import annotations

import pytest

from pdpd.adapters.normalized import (
    CatalogItem,
    NormalizedProduct,
    PdpField,
)
from pdpd.db.models.media import MediaItem
from pdpd.stores import publish

pytestmark = pytest.mark.unit


# --- conflict detection (the your-page-changed event) --------------------------------------
def test_conflict_clear_when_live_matches_last_known() -> None:
    body = "<p>The rotor fits many vehicles.</p><ul><li>OEM-grade</li></ul>"
    assert (
        publish.detect_conflict(last_known_desc=body, live_desc=body, candidate_desc=body + "!")
        is None
    )


def test_conflict_live_no_longer_matches_last_known() -> None:
    reason = publish.detect_conflict(
        last_known_desc="<p>Original body pdpd last saw.</p>",
        live_desc="<p>Something the merchant changed underneath us entirely.</p>",
        candidate_desc="<p>Our proposed new body for the page.</p>",
    )
    assert reason is not None and "changed since pdpd last read it" in reason


def test_conflict_blank_destination() -> None:
    reason = publish.detect_conflict(
        last_known_desc="",
        live_desc="   ",
        candidate_desc="<p>A real proposed description with content.</p>",
    )
    assert reason is not None and "blank" in reason.lower()


def test_conflict_destination_more_than_twice_the_proposal() -> None:
    big = "<p>" + ("word " * 200) + "</p>"
    reason = publish.detect_conflict(
        last_known_desc=big, live_desc=big, candidate_desc="<p>short proposal</p>"
    )
    assert reason is not None and "longer" in reason.lower()


def test_conflict_more_links_in_destination() -> None:
    live = '<p>Body</p><a href="/x">one</a><a href="/y">two</a>'
    reason = publish.detect_conflict(
        last_known_desc=live, live_desc=live, candidate_desc="<p>Body with no links at all</p>"
    )
    assert reason is not None and "links" in reason.lower()


def test_link_count_counts_hrefs_only() -> None:
    assert publish.link_count('<a href="/a">x</a><a>no-href</a><a href="/b">y</a>') == 2


# --- diff ----------------------------------------------------------------------------------
def test_make_diff_shows_the_change() -> None:
    diff = publish.make_diff("line one\nline two", "line one\nline TWO")
    assert "-line two" in diff and "+line TWO" in diff


# --- write payload scoping -----------------------------------------------------------------
def test_write_payloads_only_mapped_writable_never_title_never_media() -> None:
    mapped = {
        PdpField.TITLE_READONLY.value: "title_field",  # never written
        PdpField.DESCRIPTION.value: "descriptionHtml",
        PdpField.SEO_DESCRIPTION.value: "seo.description",
        PdpField.MEDIA.value: "images",  # additive path, not a field write
    }
    candidate = {
        "title_readonly": "New Title The User Typed",
        "description": "<p>new body</p>",
        "seo_description": "new meta",
        "media": "ignored",
    }
    payloads = publish._write_payloads(mapped, candidate)
    fields = {p.field for p in payloads}
    assert PdpField.TITLE_READONLY not in fields  # the title is never a write target
    assert PdpField.MEDIA not in fields  # media has its own additive path
    assert fields == {PdpField.DESCRIPTION, PdpField.SEO_DESCRIPTION}
    # Description leads so a rollback restores the load-bearing field first.
    assert payloads[0].field is PdpField.DESCRIPTION


def test_write_payloads_skips_unmapped_fields_present_in_candidate() -> None:
    # tags carries a candidate value but is unmapped → it must never be written.
    mapped = {PdpField.DESCRIPTION.value: "descriptionHtml"}
    candidate = {"description": "<p>body</p>", "tags": "a,b,c", "seo_description": "meta"}
    payloads = publish._write_payloads(mapped, candidate)
    assert {p.field for p in payloads} == {PdpField.DESCRIPTION}


def test_write_payloads_empty_when_nothing_mapped_has_a_value() -> None:
    assert publish._write_payloads({PdpField.DESCRIPTION.value: "descriptionHtml"}, {}) == []


# --- field originals (rollback / auto-revert capture) --------------------------------------
def _product(**over: object) -> NormalizedProduct:
    base = dict(
        platform_product_id="gid://shopify/Product/1",
        identifiers=CatalogItem(
            platform_product_id="gid://shopify/Product/1",
            platform_variant_id=None,
            sku=None,
            upc=None,
            parent_id=None,
            title="T",
            url="https://x/p",
        ),
        description_html="<p>original body</p>",
        seo_title="orig title",
        seo_description="orig meta",
        tags=("red", "blue"),
        product_type=None,
        vendor=None,
        template_signal=None,
        media=(),
        discovered_metafields=(),
    )
    base.update(over)
    return NormalizedProduct(**base)  # type: ignore[arg-type]


def test_field_originals_captures_native_values() -> None:
    from pdpd.adapters.normalized import MappedFieldWrite
    from pdpd.adapters.shopify.transport import NATIVE_ADDRESSES

    payloads = [
        MappedFieldWrite(field=PdpField.DESCRIPTION, platform_address="descriptionHtml", value="x"),
        MappedFieldWrite(
            field=PdpField.SEO_DESCRIPTION, platform_address="seo.description", value="y"
        ),
        MappedFieldWrite(field=PdpField.TAGS, platform_address="tags", value="z"),
    ]
    originals = publish._field_originals(_product(), payloads, NATIVE_ADDRESSES)
    assert originals["descriptionHtml"] == "<p>original body</p>"
    assert originals["seo.description"] == "orig meta"
    assert originals["tags"] == "red, blue"


def test_field_originals_captures_bigcommerce_native_addresses() -> None:
    """Capture is driven off the adapter's *declared* native addresses, not Shopify's strings.

    D-025 pin (issue #106): BigCommerce's native write addresses are ``meta_description`` /
    ``search_keywords`` — different strings from Shopify's ``seo.description`` / ``tags`` but the
    same normalized fields. Auto-revert must capture (and therefore restore) them; keying off
    hardcoded Shopify address strings left a BigCommerce SEO/tags write un-restored on read-back
    failure while committing nothing — the live store diverging from pdpd's record (spec 04 §5).
    """
    from pdpd.adapters.bigcommerce.transport import NATIVE_ADDRESSES
    from pdpd.adapters.normalized import MappedFieldWrite

    payloads = [
        MappedFieldWrite(field=PdpField.DESCRIPTION, platform_address="description", value="x"),
        MappedFieldWrite(
            field=PdpField.SEO_DESCRIPTION, platform_address="meta_description", value="y"
        ),
        MappedFieldWrite(field=PdpField.TAGS, platform_address="search_keywords", value="z"),
    ]
    originals = publish._field_originals(_product(), payloads, NATIVE_ADDRESSES)
    # Every native field pdpd wrote is captured — so _restore rolls each back, not just description.
    assert originals["description"] == "<p>original body</p>"
    assert originals["meta_description"] == "orig meta"
    assert originals["search_keywords"] == "red, blue"


def test_field_originals_skips_a_metafield_address_not_in_native_addresses() -> None:
    """A designated metafield address is absent from ``native_addresses`` → not captured (D-016).

    The read doesn't carry a metafield's current value, so there is nothing to restore it *to*;
    the field-driven capture must still return nothing for it rather than fabricate the field's
    native value.
    """
    from pdpd.adapters.bigcommerce.transport import NATIVE_ADDRESSES
    from pdpd.adapters.normalized import MappedFieldWrite

    payloads = [
        MappedFieldWrite(field=PdpField.DESCRIPTION, platform_address="description", value="x"),
        # seo_description DESIGNATED to a metafield, not the native meta_description address.
        MappedFieldWrite(field=PdpField.SEO_DESCRIPTION, platform_address="custom.meta", value="y"),
    ]
    originals = publish._field_originals(_product(), payloads, NATIVE_ADDRESSES)
    assert set(originals) == {"description"}  # the metafield write is not restorable


def test_field_originals_is_the_only_gate_on_what_restore_writes_back() -> None:
    """Capture and restore are the same list — the invariant behind the auto-revert promise.

    Regression: a second hand-maintained allowlist once decided what ``_restore`` wrote back and
    had drifted, so a captured ``tags`` original was silently skipped. Every captured address
    must be restorable, and an address the read cannot expose (a metafield, D-016) must be
    absent from the capture rather than restored to a fabricated empty value.
    """
    from pdpd.adapters.normalized import MappedFieldWrite
    from pdpd.adapters.shopify.transport import NATIVE_ADDRESSES

    payloads = [
        MappedFieldWrite(field=PdpField.DESCRIPTION, platform_address="descriptionHtml", value="x"),
        MappedFieldWrite(field=PdpField.TAGS, platform_address="tags", value="z"),
        MappedFieldWrite(
            field=PdpField.BULLETS, platform_address="custom.bullets", value="metafield"
        ),
    ]
    originals = publish._field_originals(_product(), payloads, NATIVE_ADDRESSES)
    assert set(originals) == {"descriptionHtml", "tags"}

    written: list[MappedFieldWrite] = []

    class _Recorder:
        def write_fields(self, _pid, payloads_):
            written.extend(payloads_)

    publish._restore(_Recorder(), "gid://shopify/Product/1", payloads, originals)
    # Exactly the captured addresses, restored to their captured values, in reverse write order.
    assert [(p.platform_address, p.value) for p in written] == [
        ("tags", "red, blue"),
        ("descriptionHtml", "<p>original body</p>"),
    ]


# --- the "publish anyway" override (spec 01 §6, research §7) -------------------------------
def test_a_valid_override_passes_validation() -> None:
    publish.PublishOverride(
        reason="the widget was retired last week",
        typed_confirmation=publish.OVERRIDE_CONFIRMATION,
    ).validate()
    # Surrounding whitespace is forgiven; the phrase itself is not.
    publish.PublishOverride(
        reason="  a reason  ", typed_confirmation=f"  {publish.OVERRIDE_CONFIRMATION}  "
    ).validate()


@pytest.mark.parametrize(
    ("reason", "confirmation"),
    [
        ("", ""),
        ("", "PUBLISH ANYWAY"),
        ("   ", "PUBLISH ANYWAY"),
        ("a reason", ""),
        ("a reason", "   "),
        ("a reason", "publish anyway"),
        ("a reason", "Publish Anyway"),
        ("a reason", "PUBLISH ANYWAY PLEASE"),
        ("a reason", "yes"),
    ],
)
def test_a_malformed_override_is_refused(reason: str, confirmation: str) -> None:
    with pytest.raises(publish.InvalidOverrideError):
        publish.PublishOverride(reason=reason, typed_confirmation=confirmation).validate()


# --- media reconciliation ------------------------------------------------------------------
def _media(state: str, blob_ref: str) -> MediaItem:
    return MediaItem(
        store_id=None,
        pdp_id=None,
        kind="image",
        blob_ref=blob_ref,
        added_by_pdpd=True,
        state=state,
        position=1,
    )


def test_reconcile_greys_media_absent_from_the_live_page() -> None:
    present = _media("published", "hash-present")
    gone = _media("published", "hash-gone")
    live_urls = {"shopify-cdn://hash-present"}
    greyed = publish.reconcile_deleted_media([present, gone], live_urls)
    assert greyed == [gone]
    assert gone.state == "greyed_out"
    assert present.state == "published"  # still on the page → untouched
