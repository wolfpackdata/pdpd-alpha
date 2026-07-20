"""Unit: the free path's clipboard package (spec 01 §8b; issue #44).

The central claim of the free path is that what pdpd puts on the clipboard **carries everything
the safety check promises to preserve**. These tests hold that claim to the same machinery the
safety check uses — the manifest's identity keys — rather than to a hand-written list, and prove
the contrast that makes it load-bearing: a rich-text hand-off of the same description loses the
entities outright.
"""

from __future__ import annotations

import pytest

from pdpd.clipboard import (
    CHECK_LABEL,
    GREYED_HEADLINE,
    HTML_SOURCE,
    KEEP_WORKING_LABEL,
    build_clipboard_package,
    editor_for,
    package_losses,
    rich_text_only,
)

pytestmark = pytest.mark.unit

# A description carrying one of every class the merchant would notice losing.
HAZARD_BODY = (
    '<script src="https://cdn.judge.me/widget.js"></script>'
    '<div class="jdgm-widget" id="reviews"></div>'
    '<p class="prose">Nordic wool throw. See the <a href="#care">care guide</a> '
    'and our <a href="https://partner.example.com/?ref=abc">partner</a>.</p>'
    '[size_chart id="7"]'
    '<div id="care"><p>Hand wash cold.</p></div>'
    '<img src="https://cdn.example.com/detail.jpg" alt="detail">'
    '<script type="application/ld+json">{"@type":"Product","name":"Throw"}</script>'
)


def test_package_is_html_source_pasted_as_plain_text():
    """HTML source, handed over as text/plain — never a rich-text clipboard write.

    The mime type is the whole safety argument: written as ``text/html`` the browser and the
    admin's editor would re-render it and drop the script, the shortcode and the structured data.
    """
    pkg = build_clipboard_package(platform="shopify", body_html=HAZARD_BODY)
    assert pkg.format == HTML_SOURCE
    assert pkg.mime == "text/plain"
    assert pkg.content == HAZARD_BODY


def test_package_carries_every_entity_the_safety_check_protects():
    pkg = build_clipboard_package(platform="shopify", body_html=HAZARD_BODY)
    assert pkg.losses == ()
    assert pkg.lossless is True
    # And it is not vacuous — the package genuinely inventories the load-bearing entities.
    carried = " ".join(pkg.carries)
    assert "judge.me/widget.js" in carried  # the review widget's script
    assert any(c.startswith("jsonld:") for c in pkg.carries)  # structured data
    assert any("partner.example.com" in c for c in pkg.carries)  # the affiliate link


def test_rich_text_only_would_lose_what_the_package_keeps():
    """The contrast that makes 'never rich-text-only' a rule rather than a preference."""
    lossy = rich_text_only(HAZARD_BODY)
    lost = package_losses(HAZARD_BODY, lossy)
    assert lost, "a rich-text copy should lose load-bearing entities"
    joined = " ".join(lost)
    assert "judge.me/widget.js" in joined
    assert any(k.startswith("jsonld:") for k in lost)
    # The HTML-source package loses none of the same things.
    assert package_losses(HAZARD_BODY, HAZARD_BODY) == ()


def test_instructions_are_platform_specific_and_end_at_the_check():
    pkg = build_clipboard_package(platform="shopify", body_html=HAZARD_BODY)
    joined = " ".join(pkg.instructions)
    assert "Shopify admin" in joined
    assert "< >" in joined  # the control that switches the Description box to HTML
    assert CHECK_LABEL in joined  # the last step routes back to the verification
    assert pkg.field_label == "Description"


def test_unknown_platform_falls_back_to_generic_source_view_wording():
    pkg = build_clipboard_package(platform="woocommerce", body_html="<p>hi</p>")
    assert editor_for("woocommerce").platform == "generic"
    assert "HTML (source) view" in " ".join(pkg.instructions)


def test_merchant_native_copy_has_no_jargon():
    """Design 01 §4: no "judge", no "agent", no "commit", no "deploy" in anything shown."""
    pkg = build_clipboard_package(platform="shopify", body_html=HAZARD_BODY)
    surfaces = [GREYED_HEADLINE, KEEP_WORKING_LABEL, CHECK_LABEL, *pkg.instructions]
    for text in surfaces:
        low = text.lower()
        for banned in ("judge", "agent", "commit", "deploy"):
            assert banned not in low, f"{banned!r} leaked into merchant copy: {text!r}"


def test_greyed_copy_is_the_spec_wording():
    assert GREYED_HEADLINE == (
        "Description copied to clipboard, ready to paste into your admin. "
        "Upgrade to a paid subscription to enable publishing from pdpd."
    )
    assert KEEP_WORKING_LABEL == "Keep working on this option"
    assert CHECK_LABEL == "I pasted and launched, now check"
