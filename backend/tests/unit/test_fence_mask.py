"""Unit: the fence-and-mask primitives (decision D-012, judge research §1-2, issue #33).

Pure, Postgres-free. These are the load-bearing safety property of the whole editor: the model
never sees a load-bearing entity, and re-injection is verified — every token back exactly once,
a valid tree. The hazard fragments here carry every class from the judge research's taxonomy.
"""

from __future__ import annotations

import pytest

from pdpd.ai.fence_mask import (
    TOKEN_RE,
    FenceMaskError,
    check_class_emission,
    extract_classes,
    extract_defined_classes,
    fence_and_mask,
    reinject,
    verify_reinjection,
)

pytestmark = pytest.mark.unit


# A fragment carrying one of every hazard class (judge research §2), shaped like a real PDP.
HAZARD = (
    '<script src="https://cdn.example.com/widget.js" async></script>'
    '<noscript><img src="https://facebook.com/tr?id=99&ev=View"></noscript>'
    '<p class="prose">Our <b>flagship</b> throw. See <a href="#specs">specs</a>.</p>'
    '<img src="https://www.facebook.com/tr?id=1" width="1" height="1">'
    "<!-- BEGIN SIZE CHART -->"
    '<div id="judgeme_product_reviews"></div>'
    '<div class="jdgm-widget jdgm-outside">churnable prose here</div>'
    '<okendo-widget data-oke-reviews-product-id="123"></okendo-widget>'
    '[size_chart id="7" theme="dark"]'
    "{{ product.metafields.specs.fabric }} and %%MERGE_TAG%%"
    '<iframe src="https://youtube.com/embed/x"></iframe>'
    '<script type="application/ld+json">'
    '{"@context":"https://schema.org","@type":"Product",'
    '"offers":{"@type":"Offer","price":"49"}}</script>'
    '<h2 id="specs">Specifications</h2>'
    "<table><tr><td>Weight</td><td>1.2kg</td></tr></table>"
)


def test_mask_extracts_every_hazard_class():
    result = fence_and_mask(HAZARD)
    m = result.manifest
    # Tier 0 executable/embedded: two scripts (widget + JSON-LD) + iframe are masked.
    assert m.scripts == 2
    assert "Product" in m.jsonld_types and "Offer" in m.jsonld_types
    # A noscript pixel and a 1x1 tracker img are recognized as trackers.
    assert m.trackers >= 2
    # Tier 1: custom element + vendor hook.
    assert "okendo-widget" in m.custom_elements
    assert any(v.startswith(("data-oke", "jdgm")) for v in m.vendor_hits)
    # Tier 2: comment, shortcode, and two template tokens ({{…}} and %%…%%).
    assert m.comments == 1
    assert m.shortcodes == 1
    assert m.template_tokens == 2
    # Obligations recorded (not masked): the anchor target and the ids.
    assert "specs" in m.reference_obligations
    assert "specs" in m.ids and "judgeme_product_reviews" in m.ids


def test_the_model_never_sees_a_load_bearing_entity():
    """The masked fragment the model sees has no scripts/iframes/pixels — only prose + tokens."""
    result = fence_and_mask(HAZARD)
    masked = result.masked.lower()
    for forbidden in ("<script", "<iframe", "<noscript", "facebook.com/tr", "okendo-widget"):
        assert forbidden not in masked, forbidden
    # Prose and a plain intra-page link survive for the model to edit.
    assert "flagship" in result.masked
    assert 'href="#specs"' in result.masked
    # Every masked entity is one token; token count matches the map.
    assert len(TOKEN_RE.findall(result.masked)) == len(result.tokens)


def test_round_trip_restores_every_entity_verbatim():
    result = fence_and_mask(HAZARD)
    check = verify_reinjection(result.masked, result.tokens)
    assert check.ok, check.reason
    restored = check.reinjected
    # Byte-exact restoration of the payloads the research demands survive byte-exact.
    assert '[size_chart id="7" theme="dark"]' in restored
    assert "{{ product.metafields.specs.fabric }}" in restored
    assert "%%MERGE_TAG%%" in restored
    assert "<!-- BEGIN SIZE CHART -->" in restored
    assert 'src="https://cdn.example.com/widget.js"' in restored
    assert '"@type":"Product"' in restored
    # No mask sentinel survives.
    assert not TOKEN_RE.search(restored)


def test_reinject_is_the_inverse_of_mask():
    result = fence_and_mask(HAZARD)
    assert (
        reinject(result.masked, result.tokens)
        == verify_reinjection(result.masked, result.tokens).reinjected
    )


def test_token_loss_is_detected():
    """A dropped token (the model deleted a widget it should have preserved) fails the check."""
    result = fence_and_mask(HAZARD)
    a_token = next(iter(result.tokens))
    mangled = result.masked.replace(a_token, "", 1)  # the model dropped it
    check = verify_reinjection(mangled, result.tokens)
    assert not check.ok
    assert "lost" in (check.reason or "")


def test_token_duplication_is_detected():
    result = fence_and_mask(HAZARD)
    a_token = next(iter(result.tokens))
    mangled = result.masked + a_token  # the model copied it
    check = verify_reinjection(mangled, result.tokens)
    assert not check.ok
    assert "times" in (check.reason or "")


def test_unknown_sentinel_is_detected():
    result = fence_and_mask(HAZARD)
    mangled = result.masked + "@@PDPD:9999@@"  # a sentinel the map does not know
    check = verify_reinjection(mangled, result.tokens)
    assert not check.ok
    assert "unexpected" in (check.reason or "")


def test_malformed_tree_is_detected():
    """A rewrite that drops a closing tag (swallows the rest of the theme's page) fails."""
    # A minimal fragment whose re-injection is a broken tree.
    masked = "<div><p>hello @@PDPD:0@@"  # unbalanced
    tokens = {"@@PDPD:0@@": "<b>x</b>"}
    check = verify_reinjection(masked, tokens)
    assert not check.ok
    assert "malformed tree" in (check.reason or "")


def test_duplicate_id_in_rewrite_is_detected():
    masked = '<div id="a"></div><section id="a">@@PDPD:0@@</section>'
    tokens = {"@@PDPD:0@@": "x"}
    check = verify_reinjection(masked, tokens)
    assert not check.ok
    assert "duplicate id" in (check.reason or "")


def test_masking_is_refused_when_fragment_already_holds_a_sentinel():
    with pytest.raises(FenceMaskError):
        fence_and_mask("<p>prices like @@PDPD:0@@ are suspicious</p>")


def test_prose_and_plain_links_are_left_editable():
    """Prose classes churn; plain links stay — only vendor hooks and executables are masked."""
    frag = '<p class="para-3">Buy the <a href="/collections/wool">wool set</a> today.</p>'
    result = fence_and_mask(frag)
    assert result.tokens == {}  # nothing load-bearing
    assert "para-3" in result.original_classes
    assert "/collections/wool" in result.manifest.links


def test_empty_mount_point_is_masked_but_text_bearing_container_is_not():
    frag = '<div id="mount"></div><div id="content"><p>real prose</p></div>'
    result = fence_and_mask(frag)
    # The empty mount is masked; the text-bearing container is left for editing.
    assert len(result.tokens) == 1
    assert "real prose" in result.masked
    assert {"mount", "content"} <= result.manifest.ids


def test_inline_script_selector_obligations_are_recorded():
    frag = (
        '<div id="reviews"></div>'
        "<script>document.getElementById('reviews'); "
        "document.querySelector('.jdgm-widget');</script>"
    )
    result = fence_and_mask(frag)
    assert "reviews" in result.manifest.selector_obligations
    assert ".jdgm-widget" in result.manifest.selector_obligations


# --- the class-emission bound (hard constraint #3) -------------------------------------------
def test_extract_defined_classes_reads_selectors_and_ignores_comments():
    css = ".prose{color:#111}.feature-box .cta{padding:1rem} /* .commented-out{} */"
    defined = extract_defined_classes(css)
    assert {"prose", "feature-box", "cta"} <= defined
    assert "commented-out" not in defined


def test_emission_bound_allows_defined_classes_and_inline_styles():
    assert check_class_emission('<p class="prose">x</p>', allowed_classes={"prose"}).ok
    assert check_class_emission('<p style="color:red">x</p>', allowed_classes=set()).ok


def test_emission_bound_flags_an_invented_class():
    check = check_class_emission('<div class="brand-new-hero">x</div>', allowed_classes={"prose"})
    assert not check.ok
    assert "brand-new-hero" in check.violating_classes


def test_emission_bound_permits_a_class_already_in_the_source():
    """A class the model did not invent (it was on the loaded page) is not a violation."""
    check = check_class_emission(
        '<span class="para-3">kept</span>',
        allowed_classes=set(),
        original_classes=frozenset({"para-3"}),
    )
    assert check.ok


def test_extract_classes_reads_a_fragment():
    assert extract_classes('<p class="a b"><span class="c">x</span></p>') == {"a", "b", "c"}
