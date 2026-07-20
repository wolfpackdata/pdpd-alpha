"""Unit: a **stored** version is judged with full manifest coverage (#56's #53 dependency).

Every other judged body in pdpd arrives from the editor, where ``fence_and_mask`` has already
walked it and pinned the atomic entities behind mask tokens. **Revert's candidate has not.** It is
a body lifted straight out of ``pdp_version`` — content the store wrote weeks ago, rehydrated from
JSONB or a blob and pushed back at a live page. Nothing fenced it, and nothing will.

So the protection on this path has to come entirely from the *manifest* keying each load-bearing
entity on its own identity. That is exactly the hole issue #53 closed: a hooked wrapper that
carries visible prose is deliberately **not** masked (its copy is the rewriter's to edit), which
left it keyed on nothing at all. These tests pin that the non-fenced candidate path is genuinely
protected — including for entities nested *inside* prose-bearing wrappers — because that is the
path every revert takes.
"""

from __future__ import annotations

import pytest

from pdpd.ai.fence_mask import fence_and_mask
from pdpd.judge import judge_tier1
from pdpd.judge.manifest import extract_manifest
from pdpd.judge.report import HARD_FAIL, PASS

pytestmark = pytest.mark.unit


#: A realistic stored version body: prose-bearing wrappers (unmaskable by design), a **nested**
#: hooked child inside one of them, an aria-wired wrapper, a presence-only boolean hook, plus the
#: entity classes that *are* masked in the editor — JSON-LD, an affiliate link, a tracking pixel.
#: A revert pushes this whole thing back verbatim.
STORED_BODY = (
    "<p>A low oak stool, hand-shaped and oiled, steady enough to stand on for years.</p>"
    # A prose-bearing wrapper: visible copy *and* two mount hooks.
    '<div data-widget="reviews" data-shop="acme">Customer reviews load here.</div>'
    # A hooked child nested inside a prose-bearing wrapper — neither is masked, so before #53
    # this entire subtree was invisible to the subset assertion.
    '<div data-section="sizing"><p>Runs small; size up.</p>'
    '<span data-fit="true">Order one size up.</span></div>'
    # aria-labelledby names another element: losing it breaks the wiring like losing a data-* hook.
    '<div aria-labelledby="care-hd" data-care-app="tee">Care instructions load here.</div>'
    # A presence-only (valueless) hook — the [data-reviews] idiom; keyed on presence, not a value.
    "<div data-reviews>Verified buyer reviews load here.</div>"
    '<h2 id="care-hd">Care</h2>'
    '<script type="application/ld+json">{"@type":"Product","name":"Oak stool"}</script>'
    '<p>See our <a href="https://partner.example.com/go?tag=acme-20">recommended oil</a>.</p>'
    '<img src="https://px.example.com/pixel.gif?id=7" width="1" height="1" alt="">'
)

#: Each load-bearing fragment of the stored body, with the mangling that loses it. Every one is a
#: shape an ordinary "tidy this up" rewrite produces, and every one must hard-fail.
LOSSES = [
    (
        "prose wrapper dropped whole",
        '<div data-widget="reviews" data-shop="acme">Customer reviews load here.</div>',
        "",
    ),
    (
        "prose wrapper hooks stripped, copy kept",
        '<div data-widget="reviews" data-shop="acme">Customer reviews load here.</div>',
        "<div>Customer reviews load here.</div>",
    ),
    ("nested hooked child dropped", '<span data-fit="true">Order one size up.</span>', ""),
    (
        "nested hooked child's hook stripped",
        '<span data-fit="true">Order one size up.</span>',
        "<span>Order one size up.</span>",
    ),
    (
        "aria-wired wrapper dropped",
        '<div aria-labelledby="care-hd" data-care-app="tee">Care instructions load here.</div>',
        "",
    ),
    (
        "boolean hook stripped, copy kept",
        "<div data-reviews>Verified buyer reviews load here.</div>",
        "<div>Verified buyer reviews load here.</div>",
    ),
]


def test_the_stored_body_carries_no_mask_tokens():
    """The premise: nothing in these wrappers is masked, so masking cannot be what protects them.

    If this ever starts producing tokens for the prose-bearing wrappers, the manifest keying below
    becomes belt-and-braces rather than wrong — but the editing agent would also lose the ability
    to rewrite their copy, which is why #53 was fixed in the manifest and not by widening
    ``is_atomic``.
    """
    tokens = fence_and_mask(STORED_BODY).tokens
    assert not any("data-widget" in v or "data-fit" in v for v in tokens.values())


def test_every_load_bearing_entity_in_a_stored_version_is_keyed():
    """Full manifest coverage: each hook, nested or not, has an identity of its own."""
    manifest = extract_manifest(STORED_BODY)
    keys = set(manifest.entities)
    for expected in (
        "hook:data-widget=reviews",
        "hook:data-shop=acme",
        "hook:data-section=sizing",
        "hook:data-fit=true",  # the *nested* child — the #53 face
        "hook:aria-labelledby=care-hd",
        "hook:data-care-app=tee",
        "hook:data-reviews=<present>",  # presence-only, keyed on presence
    ):
        assert expected in keys, f"{expected} unkeyed; manifest had {sorted(keys)}"
    # The masked-in-the-editor classes are keyed here too, off the raw body.
    assert "Product" in manifest.jsonld_types
    assert any("partner.example.com" in link for link in manifest.hyperlinks)


@pytest.mark.parametrize("case,fragment,replacement", LOSSES, ids=[c[0] for c in LOSSES])
def test_losing_an_entity_from_a_stored_version_is_a_hard_fail(case, fragment, replacement):
    """The deterministic veto reaches a body that was never fenced — on every nesting depth."""
    assert fragment in STORED_BODY, f"fixture drift: {fragment!r} not in the stored body"
    mangled = STORED_BODY.replace(fragment, replacement, 1)
    verdict = judge_tier1(STORED_BODY, mangled)
    assert verdict.outcome == HARD_FAIL, f"{case}: returned {verdict.outcome}"


def test_a_stored_version_pushed_back_verbatim_passes():
    """The ordinary revert: byte-identical content is not a loss, so nothing blocks it.

    This is the control for the parametrization above — without it, a judge that hard-failed
    *everything* would satisfy those cases and block every revert in the product.
    """
    assert judge_tier1(STORED_BODY, STORED_BODY).outcome == PASS
