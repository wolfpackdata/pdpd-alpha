"""Unit: the deterministic tier-1 preservation judge (spec 01 §6, research §1-7, issue #40).

Pure, Postgres-free. The judge is an inventory, not a diff: it proves the load-bearing entities of
the original survive in the candidate, that references still resolve, that the tree still parses,
and that nothing executable was gained — the deterministic publish veto (a model can never pass a
page). These tests pin the subset assertion, the obligation resolution, the three heuristics, the
soft/hard split, and the Preservation Report shape.
"""

from __future__ import annotations

import pytest

from pdpd.judge import build_report, extract_manifest, judge_tier1
from pdpd.judge.manifest import ManifestError
from pdpd.judge.report import HARD_FAIL, PASS, SOFT_FAIL

pytestmark = pytest.mark.unit


# A hazard-shaped original with one of every load-bearing class, well-formed.
ORIGINAL = (
    '<script src="https://cdn.example.com/reviews.js" async="async"></script>'
    '<noscript><img src="https://facebook.com/tr?id=1&ev=View" width="1" height="1"/>'
    "</noscript>"
    '<div class="jdgm-widget"></div>'
    '<my-widget data-x="1"></my-widget>'
    '<div id="reviews"></div>'
    '<script>document.getElementById("reviews");document.querySelector(".jdgm-widget");</script>'
    '[size_chart id="7"]'
    "{{ product.metafields.specs.fabric }}"
    '<script type="application/ld+json">'
    '{"@type":"Product","offers":{"@type":"Offer"}}</script>'
    '<h2 id="specs">Specs</h2>'
    '<p class="prose">A warm throw. See the <a href="#specs">specs</a> and our '
    '<a href="https://ex.com/go?utm_source=a&tag=x">deal</a> plus '
    '<a href="/collections/wool">wool</a>.</p>'
    '<img src="/cdn/throw.jpg" alt="throw"/>'
    "<table><tr><td>Weight</td><td>1.2kg</td></tr></table>"
)


def _safe(original: str) -> str:
    return original.replace("A warm throw.", "A wonderfully warm and cosy throw, honestly made.")


def test_a_prose_only_rewrite_passes():
    verdict = judge_tier1(ORIGINAL, _safe(ORIGINAL))
    assert verdict.outcome == PASS, [(f.kind, f.detail) for f in verdict.findings]
    assert verdict.tier_reached == 1
    assert build_report(verdict).blocks_publish is False


@pytest.mark.parametrize(
    "marker,expect_kind",
    [
        ('<script src="https://cdn.example.com/reviews.js" async="async"></script>', "script"),
        ('<div class="jdgm-widget"></div>', "vendor_hook"),
        ('<my-widget data-x="1"></my-widget>', "custom_element"),
        ('[size_chart id="7"]', "shortcode"),
        ("{{ product.metafields.specs.fabric }}", "template_token"),
    ],
)
def test_dropping_a_load_bearing_entity_hard_fails(marker, expect_kind):
    candidate = ORIGINAL.replace(marker, "", 1)
    verdict = judge_tier1(ORIGINAL, candidate)
    assert verdict.outcome == HARD_FAIL
    assert expect_kind in {f.kind for f in verdict.hard_findings}


def test_dropping_a_noscript_tracking_pixel_hard_fails():
    """The classic trivially-deleted, human-invisible tracking-pixel fallback (research Tier 0)."""
    candidate = ORIGINAL.replace(
        '<noscript><img src="https://facebook.com/tr?id=1&ev=View" width="1" height="1"/>'
        "</noscript>",
        "",
        1,
    )
    verdict = judge_tier1(ORIGINAL, candidate)
    assert verdict.outcome == HARD_FAIL
    assert "noscript" in {f.kind for f in verdict.hard_findings}


def test_losing_a_jsonld_type_hard_fails():
    """Dropping the JSON-LD block loses its @type set — a silent SERP regression (Tier 3)."""
    candidate = ORIGINAL.replace(
        '<script type="application/ld+json">'
        '{"@type":"Product","offers":{"@type":"Offer"}}</script>',
        "",
        1,
    )
    verdict = judge_tier1(ORIGINAL, candidate)
    assert verdict.outcome == HARD_FAIL
    lost = {f.detail for f in verdict.hard_findings if f.kind == "jsonld_type"}
    assert {"Product", "Offer"} <= lost


def test_unresolved_selector_obligation_hard_fails():
    """An id an inline script looks up must still resolve — the app's JS finds its mount."""
    # Keep the inline script's getElementById('reviews') but remove the #reviews mount.
    candidate = ORIGINAL.replace('<div id="reviews"></div>', "", 1)
    verdict = judge_tier1(ORIGINAL, candidate)
    assert verdict.outcome == HARD_FAIL
    kinds = {f.kind for f in verdict.hard_findings}
    assert "selector_obligation" in kinds or "mount_point" in kinds


def test_unresolved_anchor_reference_hard_fails():
    """A ``href="#specs"`` that no longer resolves is a broken on-page reference obligation."""
    candidate = ORIGINAL.replace('<h2 id="specs">Specs</h2>', "<h2>Specs</h2>", 1)
    verdict = judge_tier1(ORIGINAL, candidate)
    assert verdict.outcome == HARD_FAIL
    assert "reference_obligation" in {f.kind for f in verdict.hard_findings}


def test_dropping_an_affiliate_link_hard_fails_but_a_plain_link_soft_fails():
    hard = judge_tier1(
        ORIGINAL, ORIGINAL.replace('<a href="https://ex.com/go?utm_source=a&tag=x">deal</a>', "", 1)
    )
    assert hard.outcome == HARD_FAIL
    assert "affiliate_link" in {f.kind for f in hard.hard_findings}

    soft = judge_tier1(ORIGINAL, ORIGINAL.replace('<a href="/collections/wool">wool</a>', "", 1))
    assert soft.outcome == SOFT_FAIL
    assert all(not f.hard for f in soft.findings)
    assert "hyperlink" in {f.kind for f in soft.findings}


def test_removing_an_image_or_a_table_soft_fails():
    img = judge_tier1(ORIGINAL, ORIGINAL.replace('<img src="/cdn/throw.jpg" alt="throw"/>', "", 1))
    assert img.outcome == SOFT_FAIL and "media_link" in {f.kind for f in img.findings}

    tbl = judge_tier1(
        ORIGINAL, ORIGINAL.replace("<table><tr><td>Weight</td><td>1.2kg</td></tr></table>", "", 1)
    )
    assert tbl.outcome == SOFT_FAIL and "table" in {f.kind for f in tbl.findings}


def test_blank_destination_hard_fails():
    verdict = judge_tier1(ORIGINAL, "<p></p>")
    assert verdict.outcome == HARD_FAIL
    assert "blank_destination" in {f.kind for f in verdict.hard_findings}


def test_length_more_than_doubled_soft_fails():
    original = "<p>short original prose</p>"
    candidate = "<p>" + ("many more words added here " * 40) + "</p>"
    verdict = judge_tier1(original, candidate)
    assert verdict.outcome == SOFT_FAIL
    assert "length_2x" in {f.kind for f in verdict.findings}


def test_a_malformed_tree_hard_fails_but_an_unescaped_ampersand_does_not():
    # A dropped closing tag swallows the rest of the theme's page — a site-breaker.
    broken = judge_tier1("<div><p>hi</p></div>", "<div><p>hi</p>")
    assert broken.outcome == HARD_FAIL
    assert "malformed_tree" in {f.kind for f in broken.hard_findings}

    # An unescaped & in a URL is benign tokenizer noise, not malformed — must not spuriously fail.
    benign_original = '<p>see <a href="/go?a=1&b=2">this</a> item here</p>'
    ok = judge_tier1(benign_original, benign_original.replace("this", "that"))
    assert ok.outcome == PASS, [f.kind for f in ok.findings]


def test_injecting_a_script_hard_fails_the_gained_direction():
    """Nothing executable *gained* — the both-directions check (BigCommerce unescaped output)."""
    verdict = judge_tier1(
        "<p>clean prose here</p>", "<p>clean prose here</p><script>evil()</script>"
    )
    assert verdict.outcome == HARD_FAIL
    gained = [f for f in verdict.findings if f.direction == "gained"]
    assert gained and gained[0].kind == "executable_gained"


def test_a_body_that_cannot_be_analysed_fails_closed():
    """A candidate carrying a raw mask sentinel cannot be inventoried → hard fail, never pass."""
    verdict = judge_tier1("<p>ok prose</p>", "<p>ok prose @@PDPD:0@@</p>")
    assert verdict.outcome == HARD_FAIL


def test_extract_manifest_rejects_a_raw_sentinel():
    with pytest.raises(ManifestError):
        extract_manifest("<p>@@PDPD:3@@</p>")


def test_report_groups_by_cause_and_names_the_business_consequence():
    """The Preservation Report groups by cause (one fix per cluster) and speaks merchant English."""
    candidate = ORIGINAL.replace('<div class="jdgm-widget"></div>', "", 1)
    report = build_report(judge_tier1(ORIGINAL, candidate))
    assert report.outcome == HARD_FAIL
    widget_group = next(g for g in report.groups if g.cause.startswith("widget:"))
    assert "Judge.me" in widget_group.consequence
    assert widget_group.severity == "hard"
    # Actions the research rules for a hard fail: fix / edit / skip, and the hostile per-product
    # "publish anyway" — never a default, never bulk.
    assert report.actions == ("fix", "edit", "skip")
    assert report.allow_publish_anyway is True


def test_manifest_delta_is_serialisable_and_grouped():
    verdict = judge_tier1(ORIGINAL, ORIGINAL.replace('[size_chart id="7"]', "", 1))
    delta = verdict.manifest_delta()
    assert "lost" in delta and "gained" in delta
    assert any(item["kind"] == "shortcode" for item in delta["lost"])
    # Round-trips through JSON (it is persisted as JSONB).
    import json

    assert json.loads(json.dumps(delta)) == delta
