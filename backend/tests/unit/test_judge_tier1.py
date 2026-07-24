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


# --- issue #54: owner-scoped manifest keys catch entity mis-attachment ------------------------
# Two vendor widgets, each masked as an atomic wrapper, each owning a distinct nested script.
_MISATTACH_ORIGINAL = (
    '<review-widget-a><script src="https://cdn.example/a.js"></script></review-widget-a>'
    '<review-widget-b><script src="https://cdn.example/b.js"></script></review-widget-b>'
)
# The two config scripts are *swapped* between owners — nothing is lost from the page, so the plain
# subset (every key still present) is satisfied; only the owner→entity pairing changed.
_MISATTACH_SWAPPED = (
    '<review-widget-a><script src="https://cdn.example/b.js"></script></review-widget-a>'
    '<review-widget-b><script src="https://cdn.example/a.js"></script></review-widget-b>'
)


def test_owner_scoping_adds_keys_without_dropping_the_plain_ones():
    """Owner-scoping is additive (issue #54): the plain keys the existing subset asserts are still
    there, and an ``owned:<owner>::<entity>`` key is added for each inside-a-wrapper entity."""
    manifest = extract_manifest(_MISATTACH_ORIGINAL)
    # The plain keys the existing subset assertion relies on are untouched.
    assert "script:src:https://cdn.example/a.js" in manifest.entities
    assert "script:src:https://cdn.example/b.js" in manifest.entities
    # ...and each nested script also carries an owner-scoped key.
    assert "owned:custom:review-widget-a::script:src:https://cdn.example/a.js" in manifest.entities
    assert "owned:custom:review-widget-b::script:src:https://cdn.example/b.js" in manifest.entities


def test_swapping_nested_entities_between_owners_hard_fails():
    """A config swapped between two owners is detected as (loss at old owner, addition at new).

    **Counterfactual (D-025):** remove the owner-scoping in ``_entities_for_token`` and this swap
    passes — every plain key is still present, which is exactly the mis-attachment blind spot #54
    closes. With owner-scoping the original's ``owned:...-a::...a.js`` / ``owned:...-b::...b.js``
    keys are absent from the candidate, so the subset fails hard.
    """
    verdict = judge_tier1(_MISATTACH_ORIGINAL, _MISATTACH_SWAPPED)
    assert verdict.outcome == HARD_FAIL, [(f.kind, f.detail) for f in verdict.findings]


def test_owner_scoping_does_not_flag_an_honest_preservation():
    """No false positive: keeping each widget verbatim (an edit elsewhere) still passes."""
    honest = _MISATTACH_ORIGINAL + "<p>Freshly written prose that owns no widget.</p>"
    verdict = judge_tier1(_MISATTACH_ORIGINAL, honest)
    assert verdict.outcome == PASS, [(f.kind, f.detail) for f in verdict.findings]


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


# --- issue #51: losses nested inside a masked mount wrapper -----------------------------------
# ``fence_and_mask`` masks an empty hook element together with its whole subtree, so keying the
# resulting token on the hook alone made everything inside it invisible to the subset assertion.
# The manifest now recurses into masked tokens and manifests their attribute values, so the loss
# is caught at any depth — and, critically, **without** the candidate having to come through
# fence-and-mask at all (M4's revert judges stored versions, not freshly fenced proposals).

_MOUNT_PROSE = "<p>A low oak stool, hand-shaped and oiled and steady enough to stand on.</p>"


@pytest.mark.parametrize(
    "case,nested,expect_kind",
    [
        ("script", '<script src="https://cdn.example/w.js"></script>', "script"),
        ("iframe", '<iframe src="https://player.example/v/1"></iframe>', "iframe"),
        ("vendor", '<div class="yotpo-main-widget" data-yotpo-pid="55"></div>', "vendor_hook"),
        ("custom_element", "<okendo-widget></okendo-widget>", "custom_element"),
        ("comment", "<!-- BEGIN SIZE CHART -->", "comment"),
        (
            "tracker",
            '<img src="https://facebook.com/tr?id=9" width="1" height="1"/>',
            "tracker_pixel",
        ),
    ],
)
def test_entity_nested_in_a_mount_wrapper_cannot_be_dropped_silently(case, nested, expect_kind):
    """Dropping a load-bearing entity from inside a masked wrapper is a hard fail, not a pass."""
    original = f'{_MOUNT_PROSE}<div id="app-root">{nested}</div>'
    candidate = f'{_MOUNT_PROSE}<div id="app-root"></div>'
    verdict = judge_tier1(original, candidate)
    assert verdict.outcome == HARD_FAIL, f"{case}: nested loss returned {verdict.outcome}"
    # The mount's hook survived, so this can only have been caught by the nested manifest members
    # — and it must name the entity's own class, not merely "some attribute changed".
    hard_kinds = {f.kind for f in verdict.hard_findings}
    assert expect_kind in hard_kinds, f"{case}: hard findings were {sorted(hard_kinds)}"


def test_emptying_a_mounts_own_attribute_value_is_a_hard_fail():
    """The hook resolves, the tree parses, every obligation passes — only the *value* is gone."""
    original = f'{_MOUNT_PROSE}<div id="app" data-config="prod-123"></div>'
    candidate = f'{_MOUNT_PROSE}<div id="app" data-config=""></div>'
    verdict = judge_tier1(original, candidate)
    assert verdict.outcome == HARD_FAIL
    attr = [f for f in verdict.hard_findings if f.kind == "attr_value"]
    assert attr, [f.kind for f in verdict.findings]
    assert "data-config" in attr[0].detail
    assert attr[0].cause == "attribute:data-config"


def test_nested_entities_are_first_class_manifest_members():
    """The nested entity is keyed exactly as it would be at top level (identity, not position)."""
    nested = extract_manifest(
        '<div id="app"><script src="https://cdn.example/w.js"></script></div>'
    )
    top_level = extract_manifest('<script src="https://cdn.example/w.js"></script>')
    key = "script:src:https://cdn.example/w.js"
    assert key in nested.entities
    assert key in top_level.entities
    assert nested.entities[key].kind == top_level.entities[key].kind == "script"


def test_a_mount_heavy_page_still_passes_an_ordinary_prose_rewrite():
    """The false-positive guard: recursion must not fail a clean edit on a wrapper-heavy page."""
    body = (
        '<div id="reviews" data-app="okendo" data-config="prod-123">'
        '<script src="https://cdn.example/w.js"></script>'
        '<div class="yotpo-main-widget" data-yotpo-pid="55"></div>'
        "</div>"
        "<p>A low oak stool, hand-shaped and oiled, steady enough to stand on for years.</p>"
    )
    candidate = body.replace(
        "A low oak stool, hand-shaped and oiled, steady enough to stand on for years.",
        "A low, hand-shaped oak stool — oiled, and steady enough to stand on for years.",
    )
    assert judge_tier1(body, candidate).outcome == PASS


# --- issue #51, independent-verification round 1: three surviving silent passes ----------------
#
# Each of these returned ``pass`` with an *empty* finding list after the first fix — an affirmative
# proof of safety on a page that would ship broken, which is precisely what #51 exists to kill.


@pytest.mark.parametrize(
    ("case", "original_template", "emptied_template"),
    [
        (
            "nested in a mount",
            '<div id="pdp-app" data-config="prod-123">'
            '<template id="row-tpl"><li>{{ product.title }}</li></template></div>',
            '<div id="pdp-app" data-config="prod-123"><template id="row-tpl"></template></div>',
        ),
        (
            "top level",
            '<template id="size-tpl"><span>{{ variant.size }}</span></template>',
            '<template id="size-tpl"></template>',
        ),
    ],
)
def test_emptying_a_template_body_is_a_hard_fail(case, original_template, emptied_template):
    """``<template>`` is where Liquid/Handlebars row templates live — its body is load-bearing.

    It is in the mask's own ``_ATOMIC_TAGS``, so the whole element is swallowed as one token keyed
    on its hook. Skipping text under ``<template>`` (right for ``script``/``style``, backwards
    here) made emptying it invisible at *any* depth, not only the nested case.
    """
    original = f"{_MOUNT_PROSE}{original_template}"
    candidate = f"{_MOUNT_PROSE}{emptied_template}"
    verdict = judge_tier1(original, candidate)
    assert verdict.outcome == HARD_FAIL, f"{case}: returned {verdict.outcome}"
    hard_kinds = {f.kind for f in verdict.hard_findings}
    assert "template_token" in hard_kinds, f"{case}: hard findings were {sorted(hard_kinds)}"


def test_dropping_an_attributeless_child_of_a_hooked_wrapper_is_a_hard_fail():
    """A ``mount:<hook>`` key is content-insensitive, so the subtree needs a structural floor.

    ``<circle/>`` is neither atomic nor attribute-bearing nor a text payload: before the floor,
    deleting it left every manifest key intact.
    """
    original = (
        f'{_MOUNT_PROSE}<div id="badge"><svg id="ico"><circle/><title>Rated</title></svg></div>'
    )
    candidate = f'{_MOUNT_PROSE}<div id="badge"><svg id="ico"><title>Rated</title></svg></div>'
    verdict = judge_tier1(original, candidate)
    assert verdict.outcome == HARD_FAIL
    hard_kinds = {f.kind for f in verdict.hard_findings}
    assert "nested_element" in hard_kinds, sorted(hard_kinds)


def test_one_of_two_mounts_sharing_an_attribute_value_cannot_be_emptied_silently():
    """Identical keys must not collapse: the surviving twin used to keep the lost key alive.

    Two widget mounts sharing one vendor's config value is an ordinary PDP shape, and it was the
    single case the ``attr_value`` rule was written for.
    """
    original = (
        f'{_MOUNT_PROSE}<div id="reviews-mount" data-app="acme-widgets"></div>'
        '<div id="sizing-mount" data-app="acme-widgets"></div>'
    )
    candidate = (
        f'{_MOUNT_PROSE}<div id="reviews-mount" data-app=""></div>'
        '<div id="sizing-mount" data-app="acme-widgets"></div>'
    )
    verdict = judge_tier1(original, candidate)
    assert verdict.outcome == HARD_FAIL
    attr = [f for f in verdict.hard_findings if f.kind == "attr_value"]
    assert attr, [f.kind for f in verdict.findings]
    assert "data-app" in attr[0].detail


def test_the_manifest_counts_repeated_entity_occurrences():
    """The multiplicity that makes the collision visible is recorded on the manifest itself."""
    manifest = extract_manifest(
        '<div id="a" data-app="acme"></div><div id="b" data-app="acme"></div>'
    )
    assert manifest.counts["attrval:data-app=acme"] == 2
    assert manifest.counts["mount:a"] == 1


def test_adding_content_inside_a_masked_subtree_still_passes():
    """The floor asserts *loss*, not sameness — enriching a widget's own markup is not a loss."""
    original = f'{_MOUNT_PROSE}<div id="badge"><svg id="ico"><circle/></svg></div>'
    candidate = f'{_MOUNT_PROSE}<div id="badge"><svg id="ico"><circle/><rect/></svg></div>'
    assert judge_tier1(original, candidate).outcome == PASS


# --- issue #53: entities in prose-bearing wrappers -------------------------------------------
#
# ``fence_and_mask`` masks a hooked element only when it carries **no visible prose** (a wrapper
# holding prose is prose, and its contents are the rewriter's to edit). That boundary is correct,
# but it left the wrapper itself keyed on nothing: zero mask tokens, nothing in the manifest. And
# unlike every #51 face — which lived inside a token the editing agent never saw — this one is
# *editable*, so an ordinary NL turn could drop it and the judge returned ``pass``.

_PROSE_WRAPPER = '<div data-widget="reviews" data-shop="acme">Customer reviews load here.</div>'


def test_a_prose_bearing_wrapper_produces_no_mask_tokens():
    """The premise of the bug, pinned: this is *not* a masking failure, it is a keying gap.

    If this ever starts masking, the fix below becomes redundant rather than wrong — but the
    editing agent would also lose the ability to rewrite the copy, which is why #53 was fixed in
    the manifest and not by widening ``is_atomic``.
    """
    from pdpd.ai.fence_mask import fence_and_mask

    assert fence_and_mask(_PROSE_WRAPPER).tokens == {}


@pytest.mark.parametrize(
    "case,candidate_wrapper",
    [
        ("whole wrapper dropped", ""),
        ("hooks stripped, copy kept", "<div>Customer reviews load here.</div>"),
        (
            "hook value emptied",
            '<div data-widget="reviews" data-shop="">Customer reviews load here.</div>',
        ),
        (
            "one of two hooks dropped",
            '<div data-widget="reviews">Customer reviews load here.</div>',
        ),
    ],
)
def test_losing_a_hook_on_a_prose_bearing_wrapper_is_a_hard_fail(case, candidate_wrapper):
    original = f"{_MOUNT_PROSE}{_PROSE_WRAPPER}"
    verdict = judge_tier1(original, f"{_MOUNT_PROSE}{candidate_wrapper}")
    assert verdict.outcome == HARD_FAIL, f"{case}: returned {verdict.outcome}"
    hard_kinds = {f.kind for f in verdict.hard_findings}
    assert "hooked_wrapper" in hard_kinds, f"{case}: hard findings were {sorted(hard_kinds)}"


@pytest.mark.parametrize(
    "case,original_wrapper,candidate_wrapper",
    [
        (
            "boolean hook stripped, copy kept",
            "<div data-reviews>Customer reviews load here.</div>",
            "<div>Customer reviews load here.</div>",
        ),
        (
            "boolean-hooked wrapper dropped whole",
            "<div data-reviews>Customer reviews load here.</div>",
            "",
        ),
        (
            "whitespace-only hook value stripped",
            '<div data-reviews="   ">Customer reviews load here.</div>',
            "<div>Customer reviews load here.</div>",
        ),
        (
            "Dawn-style boolean hooks stripped",
            "<details data-collapsible data-section-id><p>Ships in 2 days.</p></details>",
            "<details><p>Ships in 2 days.</p></details>",
        ),
        (
            "one of two boolean hooks dropped",
            "<div data-reviews data-shop>Customer reviews load here.</div>",
            "<div data-reviews>Customer reviews load here.</div>",
        ),
    ],
)
def test_losing_a_valueless_hook_on_a_prose_bearing_wrapper_is_a_hard_fail(
    case, original_wrapper, candidate_wrapper
):
    """A presence-only mount hook is keyed on its presence, not on a value it never had.

    ``[data-reviews]`` presence selectors and boolean theme attributes mount apps without a value.
    Skipping empty values keyed these wrappers on *nothing*, so the #53 hole stayed open on
    exactly this shape — and inconsistently: the identical hook on a **prose-free** wrapper
    hard-fails through ``mount_point`` (pinned below), because that wrapper is masked. The
    protection must not depend on whether the wrapper happens to carry copy.
    """
    original = f"{_MOUNT_PROSE}{original_wrapper}"
    verdict = judge_tier1(original, f"{_MOUNT_PROSE}{candidate_wrapper}")
    assert verdict.outcome == HARD_FAIL, f"{case}: returned {verdict.outcome}"
    hard_kinds = {f.kind for f in verdict.hard_findings}
    assert "hooked_wrapper" in hard_kinds, f"{case}: hard findings were {sorted(hard_kinds)}"


def test_a_valueless_hook_is_keyed_on_presence_and_is_prose_insensitive():
    """The complement of the hard fails: the key is presence, and the contents stay editable."""
    manifest = extract_manifest(f"{_MOUNT_PROSE}<div data-reviews>Reviews load here.</div>")
    assert "hook:data-reviews=<present>" in manifest.entities

    # Rewriting the copy inside it is an ordinary edit and must still pass.
    original = f"{_MOUNT_PROSE}<div data-reviews><p>Reviews load here.</p></div>"
    rewritten = f"{_MOUNT_PROSE}<div data-reviews><p>Read what buyers think.</p></div>"
    assert judge_tier1(original, rewritten).outcome == PASS

    # Giving a valueless hook a value changes the key, so it fails closed — the safe direction.
    valued = f'{_MOUNT_PROSE}<div data-reviews="acme"><p>Reviews load here.</p></div>'
    assert judge_tier1(original, valued).outcome == HARD_FAIL

    # The consistency pin: the *same* presence-only hook on a prose-FREE wrapper is masked, so it
    # hard-fails through ``mount_point``. Both wrappers must be protected — the asymmetry between
    # them was the bug.
    bare = f"{_MOUNT_PROSE}<div data-reviews></div>"
    bare_verdict = judge_tier1(bare, _MOUNT_PROSE)
    assert bare_verdict.outcome == HARD_FAIL
    assert "mount_point" in {f.kind for f in bare_verdict.hard_findings}


def test_an_aria_wired_prose_wrapper_is_keyed_but_a_human_label_is_not():
    """``aria-labelledby`` wires one element to another; ``aria-label`` is copy.

    Keying the human-readable label would fail an ordinary rewrite, so the rule takes the wiring
    attributes only — the narrowest cut that still catches the wiring loss.
    """
    wired = f'{_MOUNT_PROSE}<div aria-labelledby="hd" data-app="care">Care</div><h2 id="hd">C</h2>'
    dropped = f'{_MOUNT_PROSE}<h2 id="hd">C</h2>'
    assert judge_tier1(wired, dropped).outcome == HARD_FAIL

    labelled = f'{_MOUNT_PROSE}<div aria-label="Size chart" data-app="sz">See below.</div>'
    relabelled = f'{_MOUNT_PROSE}<div aria-label="Size guide" data-app="sz">See below.</div>'
    assert judge_tier1(labelled, relabelled).outcome == PASS


def test_rewriting_the_prose_inside_a_hooked_wrapper_still_passes():
    """The anti-over-protection boundary: the rule keys the hooks, never the contents.

    This wrapper is editable — it is the whole reason #53 was reachable — so the rewriter must
    keep every ordinary freedom inside it: rephrasing, merging paragraphs, adding copy. A rule
    that floored the wrapper's subtree structurally would catch more faces, but it hard-fails
    merging two paragraphs, which is the most ordinary copy edit there is.
    """
    original = f'{_MOUNT_PROSE}<div data-section="desc"><p>Runs small.</p><p>Size up.</p></div>'
    for candidate in (
        # rephrased
        f'{_MOUNT_PROSE}<div data-section="desc"><p>Fits snug.</p><p>Order larger.</p></div>',
        # two paragraphs merged into one
        f'{_MOUNT_PROSE}<div data-section="desc"><p>Runs small, so size up.</p></div>',
        # copy added
        f'{_MOUNT_PROSE}<div data-section="desc"><p>Runs small.</p><p>Size up.</p>'
        "<p>Pre-shrunk.</p></div>",
        # attributes reordered, a class added
        f'{_MOUNT_PROSE}<div class="rte" data-section="desc"><p>Runs small.</p>'
        "<p>Size up.</p></div>",
    ):
        assert judge_tier1(original, candidate).outcome == PASS, candidate


def test_two_wrappers_sharing_a_hook_value_are_two_obligations():
    """Multiplicity, as for ``attrval:`` — the surviving twin must not keep the lost key alive."""
    original = (
        f'{_MOUNT_PROSE}<div data-app="acme">Reviews here.</div>'
        '<div data-app="acme">Sizing here.</div>'
    )
    candidate = f'{_MOUNT_PROSE}<div data-app="acme">Reviews here.</div><div>Sizing here.</div>'
    verdict = judge_tier1(original, candidate)
    assert verdict.outcome == HARD_FAIL
    assert "hooked_wrapper" in {f.kind for f in verdict.hard_findings}
    assert extract_manifest(original).counts["hook:data-app=acme"] == 2


def test_a_hook_inside_a_masked_subtree_is_not_double_keyed():
    """The #53 walk is the exact complement of the #51 token walk — no key emitted twice."""
    manifest = extract_manifest(
        f'{_MOUNT_PROSE}<div id="mount" data-app="acme"><span data-inner="x"></span></div>'
    )
    # The wrapper is prose-free, so it is masked: hooks are keyed ``attrval:``, never ``hook:``.
    assert "attrval:data-app=acme" in manifest.entities
    assert "hook:data-app=acme" not in manifest.entities
    assert "hook:data-inner=x" not in manifest.entities
