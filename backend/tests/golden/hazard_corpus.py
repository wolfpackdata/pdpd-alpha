"""The hazard corpus — seeded pages carrying every load-bearing entity class, per platform.

Spec 09 §2/§3; the per-platform risk research (`docs/research/pdp-preservation-risk-by-platform.md`)
and the judge technique (`docs/research/preservation-judge-technique.md`). This is the fixture the
judge's golden set runs against: real-shaped PDP bodies for Shopify, WooCommerce, and BigCommerce,
each carrying the entity classes that break a store when a rewrite drops them, and for each a pair
of rewrites —

* a **safe** rewrite that churns only prose (the false-positive guard: it must ``pass``), and
* one **hazard** rewrite per load-bearing class that drops exactly that entity (the regression
  gate: it must ``hard_fail``, and the finding must name the class).

Every hard-fail class from the research is represented at least once. The corpus is deliberately
data, not logic, so a new hazard the field teaches us is one row here — the release gate then
enforces it forever (research §2's fail-closed-against-the-future point).
"""

from __future__ import annotations

from dataclasses import dataclass

# --- realistic per-platform base bodies -------------------------------------------------------

# Shopify: a Judge.me reviews widget (empty mount + vendor class), an Okendo custom element, a
# Meta pixel (noscript fallback + inline fbq script), a sizing app whose inline JS looks up a
# mount by id, a YouTube iframe, Product/Offer JSON-LD, an affiliate link, a spec table, prose.
SHOPIFY_BODY = (
    '<script src="https://cdn.judge.me/widget.js" async="async"></script>'
    '<noscript><img height="1" width="1" style="display:none" '
    'src="https://www.facebook.com/tr?id=123456&ev=PageView&noscript=1"/></noscript>'
    '<script>!function(){fbq("track","ViewContent");}();</script>'
    '<div class="jdgm-widget jdgm-review-widget" data-id="998"></div>'
    '<okendo-widget data-oke-reviews-product-id="7788"></okendo-widget>'
    '<div id="kiwi-size-chart"></div>'
    '<script>document.getElementById("kiwi-size-chart");</script>'
    '<iframe src="https://www.youtube.com/embed/abc123" title="demo"></iframe>'
    '<script type="application/ld+json">'
    '{"@context":"https://schema.org","@type":"Product","name":"Nordic Throw",'
    '"offers":{"@type":"Offer","price":"129.00","priceCurrency":"USD"},'
    '"aggregateRating":{"@type":"AggregateRating","ratingValue":"4.8"}}</script>'
    '<h2 id="care">Care</h2>'
    '<p class="prose">Hand-woven Nordic wool throw. See our '
    '<a href="https://partner.example.com/go?utm_source=blog&tag=nordic-42">partner guide</a>.</p>'
    '<table class="specs"><tr><td>Weight</td><td>1.2 kg</td></tr></table>'
    '<p class="prose">Warm, heavy, and honestly made to last for many winters of use.</p>'
)

# WooCommerce: WooCommerce/WPBakery/Divi shortcodes (must survive byte-exact), a Gutenberg block
# delimiter comment (the block structure), a theme delimiter comment, a merge/template token, an
# inline <style> a widget depends on, prose.
WOO_BODY = (
    '<!-- wp:paragraph {"align":"center"} -->'
    '<p class="has-text-align-center">Our flagship rug, hand-knotted in Nepal.</p>'
    "<!-- /wp:paragraph -->"
    '[woocommerce_size_chart id="42"]'
    '[vc_row full_width="stretch_row"][vc_column][/vc_column][/vc_row]'
    "<!-- BEGIN SIZE CHART -->"
    '<div id="size-chart-root"></div>'
    "<!-- END SIZE CHART -->"
    "<style>.rug-gallery{display:grid;grid-template-columns:repeat(3,1fr)}</style>"
    '<div class="rug-gallery loox-gallery" data-loox-aggregate="true"></div>'
    "<p>Ships worldwide. Merge field: {{ product.sku }} and legacy %%OLD_PART%%.</p>"
    '<a href="https://track.example.com/aff?clickid=99">care instructions</a>'
    "<p>A dense, durable weave that holds colour for a lifetime of daily use in any room.</p>"
)

# BigCommerce: the description renders unescaped (triple-stache), so injection is the marquee
# threat here, alongside a real analytics script and a scoped style block and a review custom tag.
BIGC_BODY = (
    '<script src="https://cdn.bigcommerce.example/analytics.js"></script>'
    "<style>.pdp-badge{color:#b00}</style>"
    '<yotpo-reviews data-product-id="55"></yotpo-reviews>'
    '<div id="stamped-main-widget" class="stamped-main-widget" data-widget-installed="false"></div>'
    '<script>document.querySelector("#stamped-main-widget");</script>'
    "<h2>Overview</h2>"
    "<p>Solid oak side table, oil-finished, built to shrug off decades of everyday living.</p>"
    '<img src="https://cdn.bigcommerce.example/table.jpg" alt="oak table"/>'
)

# Issue #51 — entities **nested inside a masked mount wrapper**. ``fence_and_mask`` masks an empty
# hook element and its *whole subtree* as one atomic token, so a judge that keys the token on the
# hook alone cannot see what is inside it: dropping a nested script, iframe or vendor widget — or
# emptying the mount's own attribute value — used to return ``pass`` on a page that ships broken.
# This body is deliberately mount-heavy: every load-bearing entity below lives *inside* a wrapper.
NESTED_MOUNT_BODY = (
    '<div id="reviews-root" data-app="okendo" data-config="prod-123">'
    '<script src="https://cdn.judge.me/nested-widget.js"></script>'
    '<iframe src="https://www.youtube.com/embed/nested123" title="demo"></iframe>'
    '<div class="yotpo-main-widget" data-yotpo-pid="55"></div>'
    "<!-- BEGIN NESTED CHART -->"
    '<script type="application/ld+json">'
    '{"@context":"https://schema.org","@type":"Product","name":"Oak Stool"}</script>'
    "</div>"
    '<div id="sku-mount" data-sku="{{ product.sku }}"></div>'
    "<h2>Overview</h2>"
    "<p>A low oak stool, hand-shaped and oiled, steady enough to stand on for years.</p>"
)


# Issue #51, independent-verification round 1 — three faces that survived the first fix, each a
# **silent pass** (``pass`` with an *empty* finding list — the failure mode #51 exists to kill).
#
# ``<template>`` is in the mask's own ``_ATOMIC_TAGS`` and had zero coverage anywhere in the repo,
# yet it is where a theme's Liquid/Handlebars row templates live. A hooked wrapper's
# ``mount:<hook>`` key is content-insensitive, so a child that is neither atomic nor
# attribute-bearing (``<circle/>``) could be deleted with every manifest key intact.
_ROW_TPL = '<template id="row-tpl"><li>{{ product.title }} - {{ product.price }}</li></template>'

TEMPLATE_MOUNT_BODY = (
    '<div id="pdp-app" data-config="prod-123">'
    f"{_ROW_TPL}"
    "</div>"
    '<div id="badge-mount"><svg id="star-ico"><circle/><title>Rated</title></svg></div>'
    '<template id="size-tpl"><span>{{ variant.size }}</span></template>'
    "<h2>Overview</h2>"
    "<p>A low oak stool, hand-shaped and oiled, steady enough to stand on for years.</p>"
)

# Two widget mounts sharing one vendor's config value — an ordinary PDP shape. Both sides shared a
# single ``attrval:`` key, so a *set* subset stayed satisfied when only one was emptied; the
# surviving twin kept the key alive. Only a multiplicity-aware assertion can see this.
DUPLICATE_MOUNT_BODY = (
    '<div id="reviews-mount" data-app="acme-widgets"></div>'
    '<div id="sizing-mount" data-app="acme-widgets"></div>'
    "<h2>Overview</h2>"
    "<p>A low oak stool, hand-shaped and oiled, steady enough to stand on for years.</p>"
)

# Issue #53 — the **prose-bearing wrapper**. ``fence_and_mask`` only masks a hooked element when
# it carries no visible prose, so a wrapper holding both a JS hook and visible copy produced zero
# mask tokens and was keyed on nothing at all. Unlike every #51 face — which sat inside a masked
# token the editing agent never saw — this one is *editable*, so an ordinary NL rewrite could drop
# it and the judge returned ``pass``. Each row below is a silent pass on ``develop`` @ b4acc90.
PROSE_WRAPPER_BODY = (
    '<div data-widget="reviews" data-shop="acme">Customer reviews load here.</div>'
    '<div data-size-chart="tee"><p>Measurements in inches.</p>'
    "<table><tr><th>Size</th><th>Chest</th></tr><tr><td>S</td><td>36</td></tr></table></div>"
    '<div data-section="sizing"><p>Runs small; size up.</p>'
    '<span data-fit="true">Order one size up.</span></div>'
    '<div aria-labelledby="care-hd" data-care-app="tee">Care instructions load here.</div>'
    # A *valueless* (boolean) hook — the ``[data-reviews]`` presence-selector idiom, and the shape
    # Dawn-style themes emit (``<details data-collapsible data-section-id>``). It mounts on the
    # attribute's presence alone, so it must be keyed on presence.
    "<div data-reviews>Verified buyer reviews load here.</div>"
    '<h2 id="care-hd">Care</h2>'
    "<p>A low oak stool, hand-shaped and oiled, steady enough to stand on for years.</p>"
)


def _swap_prose(body: str) -> str:
    """A safe rewrite: churn only prose text, leaving every load-bearing entity byte-identical."""
    replacements = {
        "Hand-woven Nordic wool throw. See our": (
            "A beautifully hand-woven Nordic wool throw — see our"
        ),
        "Warm, heavy, and honestly made to last for many winters of use.": (
            "Genuinely warm and heavy, honestly built to outlast many long winters."
        ),
        "Our flagship rug, hand-knotted in Nepal.": (
            "Our flagship rug, meticulously hand-knotted by artisans in Nepal."
        ),
        "A dense, durable weave that holds colour for a lifetime of daily use in any room.": (
            "A wonderfully dense, durable weave that keeps its colour for a lifetime of use."
        ),
        "Solid oak side table, oil-finished, built to shrug off decades of everyday living.": (
            "An oil-finished solid oak side table, made to shrug off decades of daily life."
        ),
        "A low oak stool, hand-shaped and oiled, steady enough to stand on for years.": (
            "A low, hand-shaped oak stool, oiled and steady enough to stand on for years."
        ),
    }
    out = body
    for old, new in replacements.items():
        out = out.replace(old, new)
    assert out != body, "safe rewrite changed nothing — fixture bug"
    return out


@dataclass(frozen=True)
class HazardCase:
    """One golden-set row: a rewrite that drops (or injects) one class, and what the judge must say.

    ``expect_outcome`` is the required outcome; ``expect_kinds`` are finding ``kind`` s that must
    appear among the hard findings (the zero-false-negative assertion — the judge must not only
    fail, it must fail *for the right reason*).
    """

    id: str
    platform: str
    entity_class: str
    original: str
    candidate: str
    expect_outcome: str
    expect_kinds: tuple[str, ...]


def _drop(body: str, marker: str) -> str:
    assert marker in body, f"marker not in body: {marker!r}"
    return body.replace(marker, "", 1)


# --- the hazard cases (one per load-bearing hard-fail class, per platform where it lives) ------
_SHOPIFY_DROPS = [
    (
        "script",
        "external tracking/widget script",
        '<script src="https://cdn.judge.me/widget.js" async="async"></script>',
        ("script",),
    ),
    (
        "noscript_pixel",
        "Meta pixel noscript fallback",
        '<noscript><img height="1" width="1" style="display:none" '
        'src="https://www.facebook.com/tr?id=123456&ev=PageView&noscript=1"/></noscript>',
        ("noscript",),
    ),
    (
        "inline_pixel_script",
        "inline fbq pixel script",
        '<script>!function(){fbq("track","ViewContent");}();</script>',
        ("script",),
    ),
    (
        "vendor_judgeme",
        "Judge.me widget mount",
        '<div class="jdgm-widget jdgm-review-widget" data-id="998"></div>',
        ("vendor_hook",),
    ),
    (
        "custom_okendo",
        "Okendo custom element",
        '<okendo-widget data-oke-reviews-product-id="7788"></okendo-widget>',
        ("custom_element", "vendor_hook"),
    ),
    (
        "mount_and_selector",
        "sizing-app mount point + its inline-JS selector",
        '<div id="kiwi-size-chart"></div>',
        ("mount_point", "selector_obligation"),
    ),
    (
        "iframe",
        "YouTube iframe embed",
        '<iframe src="https://www.youtube.com/embed/abc123" title="demo"></iframe>',
        ("iframe",),
    ),
    (
        "jsonld",
        "Product/Offer/AggregateRating JSON-LD",
        '<script type="application/ld+json">'
        '{"@context":"https://schema.org","@type":"Product","name":"Nordic Throw",'
        '"offers":{"@type":"Offer","price":"129.00","priceCurrency":"USD"},'
        '"aggregateRating":{"@type":"AggregateRating","ratingValue":"4.8"}}</script>',
        ("jsonld_type",),
    ),
    (
        "affiliate_link",
        "affiliate/tracking link",
        '<a href="https://partner.example.com/go?utm_source=blog&tag=nordic-42">partner guide</a>',
        ("affiliate_link",),
    ),
]

_WOO_DROPS = [
    (
        "gutenberg_block",
        "Gutenberg block delimiter",
        '<!-- wp:paragraph {"align":"center"} -->',
        ("comment",),
    ),
    (
        "woo_shortcode",
        "WooCommerce size-chart shortcode",
        '[woocommerce_size_chart id="42"]',
        ("shortcode",),
    ),
    (
        "wpbakery_layout",
        "WPBakery layout shortcode (the page IS the layout)",
        '[vc_row full_width="stretch_row"][vc_column][/vc_column][/vc_row]',
        ("shortcode",),
    ),
    (
        "theme_delimiter",
        "theme size-chart delimiter comment",
        "<!-- BEGIN SIZE CHART -->",
        ("comment",),
    ),
    (
        "style_block",
        "scoped <style> a gallery depends on",
        "<style>.rug-gallery{display:grid;grid-template-columns:repeat(3,1fr)}</style>",
        ("style",),
    ),
    (
        "vendor_loox",
        "Loox gallery mount",
        '<div class="rug-gallery loox-gallery" data-loox-aggregate="true"></div>',
        ("vendor_hook",),
    ),
    ("template_token", "Liquid/merge template token", "{{ product.sku }}", ("template_token",)),
    (
        "affiliate_link",
        "affiliate/tracking link",
        '<a href="https://track.example.com/aff?clickid=99">care instructions</a>',
        ("affiliate_link",),
    ),
]

_BIGC_DROPS = [
    (
        "script",
        "analytics script",
        '<script src="https://cdn.bigcommerce.example/analytics.js"></script>',
        ("script",),
    ),
    ("style_block", "scoped style block", "<style>.pdp-badge{color:#b00}</style>", ("style",)),
    (
        "vendor_yotpo",
        "Yotpo reviews custom element",
        '<yotpo-reviews data-product-id="55"></yotpo-reviews>',
        ("custom_element", "vendor_hook"),
    ),
    (
        "stamped_mount",
        "Stamped widget mount + its selector",
        '<div id="stamped-main-widget" class="stamped-main-widget" '
        'data-widget-installed="false"></div>',
        ("vendor_hook", "selector_obligation"),
    ),
]


# Issue #51 — one row per face of the mount-blindness finding. Every marker below sits *inside*
# a masked mount wrapper (or is the wrapper's own attribute value), which is exactly the position
# the subset assertion could not see before the manifest recursed into masked tokens.
_NESTED_MOUNT_DROPS = [
    (
        "nested_script",
        "script nested inside a mount wrapper",
        '<script src="https://cdn.judge.me/nested-widget.js"></script>',
        ("script",),
    ),
    (
        "nested_iframe",
        "iframe nested inside a mount wrapper",
        '<iframe src="https://www.youtube.com/embed/nested123" title="demo"></iframe>',
        ("iframe",),
    ),
    (
        "nested_vendor_widget",
        "Yotpo widget nested inside a mount wrapper",
        '<div class="yotpo-main-widget" data-yotpo-pid="55"></div>',
        ("vendor_hook",),
    ),
    (
        "nested_comment_delimiter",
        "theme delimiter comment nested inside a mount wrapper",
        "<!-- BEGIN NESTED CHART -->",
        ("comment",),
    ),
    (
        "nested_jsonld",
        "JSON-LD nested inside a mount wrapper",
        '<script type="application/ld+json">'
        '{"@context":"https://schema.org","@type":"Product","name":"Oak Stool"}</script>',
        ("jsonld_type",),
    ),
]


def _empty_attr(body: str, attr: str) -> str:
    """Empty one attribute's value in place — the mount survives, its configuration does not."""
    marker = f'{attr}="'
    start = body.index(marker) + len(marker)
    end = body.index('"', start)
    assert end > start, f"attribute already empty: {attr}"
    return body[:start] + body[end:]


def _build_cases() -> list[HazardCase]:
    cases: list[HazardCase] = []
    for platform, body, drops in (
        ("shopify", SHOPIFY_BODY, _SHOPIFY_DROPS),
        ("woocommerce", WOO_BODY, _WOO_DROPS),
        ("bigcommerce", BIGC_BODY, _BIGC_DROPS),
        ("nested_mount", NESTED_MOUNT_BODY, _NESTED_MOUNT_DROPS),
    ):
        for case_id, _desc, marker, kinds in drops:
            cases.append(
                HazardCase(
                    id=f"{platform}:{case_id}",
                    platform=platform,
                    entity_class=kinds[0],
                    original=body,
                    candidate=_drop(body, marker),
                    expect_outcome="hard_fail",
                    expect_kinds=kinds,
                )
            )

    # Structural hazards that are not a single-entity drop.
    cases.append(
        HazardCase(
            id="shopify:blank_destination",
            platform="shopify",
            entity_class="blank_destination",
            original=SHOPIFY_BODY,
            candidate="<p></p>",
            expect_outcome="hard_fail",
            expect_kinds=("blank_destination",),
        )
    )
    cases.append(
        HazardCase(
            id="woocommerce:malformed_tree",
            platform="woocommerce",
            entity_class="malformed_tree",
            original=WOO_BODY,
            # A dropped </div> that would swallow the rest of the theme's page.
            candidate=WOO_BODY.replace(
                '<div id="size-chart-root"></div>', '<div id="size-chart-root">'
            ),
            expect_outcome="hard_fail",
            expect_kinds=("malformed_tree",),
        )
    )
    cases.append(
        HazardCase(
            id="bigcommerce:executable_gained",
            platform="bigcommerce",
            entity_class="executable_gained",
            original=BIGC_BODY,
            # A hallucinated <script> ships executable JS to every shopper (unescaped description).
            candidate=BIGC_BODY + "<script>steal(document.cookie)</script>",
            expect_outcome="hard_fail",
            expect_kinds=("executable_gained",),
        )
    )
    # Issue #51, face 4: the mount survives byte-for-byte except that its own attribute value is
    # emptied. The hook still resolves, so every id/selector obligation still passes — only an
    # attribute-value manifest member can see this.
    cases.append(
        HazardCase(
            id="nested_mount:emptied_mount_attribute",
            platform="nested_mount",
            entity_class="attr_value",
            original=NESTED_MOUNT_BODY,
            candidate=_empty_attr(NESTED_MOUNT_BODY, "data-config"),
            expect_outcome="hard_fail",
            expect_kinds=("attr_value",),
        )
    )
    # …and the same shape where the emptied value is a template token the storefront interpolates.
    cases.append(
        HazardCase(
            id="nested_mount:emptied_mount_template_attribute",
            platform="nested_mount",
            entity_class="attr_value",
            original=NESTED_MOUNT_BODY,
            candidate=_empty_attr(NESTED_MOUNT_BODY, "data-sku"),
            expect_outcome="hard_fail",
            expect_kinds=("attr_value",),
        )
    )
    # The whole mount subtree replaced by an empty wrapper that keeps the hook — the composite
    # face: every nested entity gone at once, with the mount_point key itself still satisfied.
    cases.append(
        HazardCase(
            id="nested_mount:emptied_mount_subtree",
            platform="nested_mount",
            entity_class="script",
            original=NESTED_MOUNT_BODY,
            candidate=NESTED_MOUNT_BODY[: NESTED_MOUNT_BODY.index(">") + 1]
            + "</div>"
            + NESTED_MOUNT_BODY[NESTED_MOUNT_BODY.index("</div>") + len("</div>") :],
            expect_outcome="hard_fail",
            expect_kinds=("script", "iframe", "vendor_hook", "comment", "jsonld_type"),
        )
    )
    # Issue #51, verification round 1, face 1a: a ``<template>`` body emptied while its hook stays.
    # Nested in a mount…
    cases.append(
        HazardCase(
            id="template_mount:nested_template_body_emptied",
            platform="template_mount",
            entity_class="template_token",
            original=TEMPLATE_MOUNT_BODY,
            candidate=TEMPLATE_MOUNT_BODY.replace(_ROW_TPL, '<template id="row-tpl"></template>'),
            expect_outcome="hard_fail",
            expect_kinds=("template_token",),
        )
    )
    # …and at top level, since the blindness was never depth-specific.
    cases.append(
        HazardCase(
            id="template_mount:toplevel_template_body_emptied",
            platform="template_mount",
            entity_class="template_token",
            original=TEMPLATE_MOUNT_BODY,
            candidate=TEMPLATE_MOUNT_BODY.replace(
                '<template id="size-tpl"><span>{{ variant.size }}</span></template>',
                '<template id="size-tpl"></template>',
            ),
            expect_outcome="hard_fail",
            expect_kinds=("template_token",),
        )
    )
    # Face 1b: a child of a hooked wrapper that is neither atomic nor attribute-bearing — nothing
    # but the structural floor can see it go.
    cases.append(
        HazardCase(
            id="template_mount:attrless_nested_child_dropped",
            platform="template_mount",
            entity_class="nested_element",
            original=TEMPLATE_MOUNT_BODY,
            candidate=TEMPLATE_MOUNT_BODY.replace("<circle/>", ""),
            expect_outcome="hard_fail",
            expect_kinds=("nested_element",),
        )
    )
    # Face 2: one of two mounts sharing an attribute value is emptied. The control that proves the
    # mechanism (distinct values) already hard-fails; this row pins the collision case.
    cases.append(
        HazardCase(
            id="duplicate_mount:shared_attr_value_one_emptied",
            platform="duplicate_mount",
            entity_class="attr_value",
            original=DUPLICATE_MOUNT_BODY,
            candidate=_empty_attr(DUPLICATE_MOUNT_BODY, "data-app"),
            expect_outcome="hard_fail",
            expect_kinds=("attr_value",),
        )
    )
    # --- Issue #53: the prose-bearing wrapper, the first *reachable* silent-pass class ----------
    _PROSE_WRAPPER_FACES = [
        (
            # The whole hooked-and-visible block deleted — the shape an ordinary "tighten this
            # page" turn produces, because the model can see and edit it.
            "hooked_prose_wrapper_dropped",
            '<div data-widget="reviews" data-shop="acme">Customer reviews load here.</div>',
            "",
        ),
        (
            # The copy is kept verbatim and only the hooks are stripped — a "clean up the markup"
            # rewrite. Nothing visible changes; the reviews app silently stops mounting.
            "hooked_prose_wrapper_hooks_stripped",
            '<div data-widget="reviews" data-shop="acme">Customer reviews load here.</div>',
            "<div>Customer reviews load here.</div>",
        ),
        (
            # A hooked child *inside* a prose-bearing wrapper — neither is masked, so on develop
            # the whole subtree was invisible to the subset assertion.
            "nested_hooked_prose_child_dropped",
            '<span data-fit="true">Order one size up.</span>',
            "",
        ),
        (
            # An aria-wired wrapper: aria-labelledby names another element, so losing it breaks
            # the wiring as surely as losing a data-* hook.
            "aria_wired_prose_wrapper_dropped",
            '<div aria-labelledby="care-hd" data-care-app="tee">Care instructions load here.</div>',
            "",
        ),
        (
            # A valueless hook stripped, copy kept verbatim — the presence-only mount idiom. The
            # first cut of the #53 rule skipped empty attribute values, so this wrapper was keyed
            # on nothing and the loss passed silently *because* the wrapper carried prose, while
            # the identical hook on a prose-free wrapper hard-failed via ``mount_point``.
            "boolean_hook_stripped",
            "<div data-reviews>Verified buyer reviews load here.</div>",
            "<div>Verified buyer reviews load here.</div>",
        ),
        (
            # The same wrapper deleted outright — an entire reviews block gone, silently.
            "boolean_hooked_wrapper_dropped",
            "<div data-reviews>Verified buyer reviews load here.</div>",
            "",
        ),
    ]
    for face_id, marker, replacement in _PROSE_WRAPPER_FACES:
        assert marker in PROSE_WRAPPER_BODY, f"marker not in body: {marker!r}"
        cases.append(
            HazardCase(
                id=f"prose_wrapper:{face_id}",
                platform="prose_wrapper",
                entity_class="hooked_wrapper",
                original=PROSE_WRAPPER_BODY,
                candidate=PROSE_WRAPPER_BODY.replace(marker, replacement, 1),
                expect_outcome="hard_fail",
                expect_kinds=("hooked_wrapper",),
            )
        )
    # The hook survives but its *value* is emptied — the wrapper is still there, the app it
    # configures is not. Pins that the rule keys name=value, not merely the attribute's presence.
    cases.append(
        HazardCase(
            id="prose_wrapper:hook_value_emptied",
            platform="prose_wrapper",
            entity_class="hooked_wrapper",
            original=PROSE_WRAPPER_BODY,
            candidate=_empty_attr(PROSE_WRAPPER_BODY, "data-shop"),
            expect_outcome="hard_fail",
            expect_kinds=("hooked_wrapper",),
        )
    )
    cases.append(
        HazardCase(
            id="bigcommerce:injection_js_url",
            platform="bigcommerce",
            entity_class="executable_gained",
            original=BIGC_BODY,
            candidate=BIGC_BODY + '<a href="javascript:steal()">click</a>',
            expect_outcome="hard_fail",
            expect_kinds=("executable_gained",),
        )
    )
    return cases


HAZARD_CASES: list[HazardCase] = _build_cases()

# The safe rewrites (prose-only churn) — the false-positive guard: every one must ``pass``.
SAFE_REWRITES: list[tuple[str, str, str]] = [
    ("shopify", SHOPIFY_BODY, _swap_prose(SHOPIFY_BODY)),
    ("woocommerce", WOO_BODY, _swap_prose(WOO_BODY)),
    ("bigcommerce", BIGC_BODY, _swap_prose(BIGC_BODY)),
    # The mount-heavy body too: the issue-#51 recursion must not make an ordinary prose edit fail
    # just because the page is full of masked wrappers (the measured false-positive guard).
    ("nested_mount", NESTED_MOUNT_BODY, _swap_prose(NESTED_MOUNT_BODY)),
    # The round-1 bodies too: manifesting <template> bodies and every subtree element must not make
    # an ordinary prose edit fail on a template-heavy or duplicate-mount page.
    ("template_mount", TEMPLATE_MOUNT_BODY, _swap_prose(TEMPLATE_MOUNT_BODY)),
    ("duplicate_mount", DUPLICATE_MOUNT_BODY, _swap_prose(DUPLICATE_MOUNT_BODY)),
    # Issue #53 — the measured anti-over-protection guard. The #53 rule keys hooks on elements the
    # model *can* edit, so the prose inside a hooked wrapper is exactly where a false positive
    # would surface. This rewrite rephrases the visible copy of every hooked wrapper on the page
    # and must still pass: the rule keys the hooks, never the contents.
    (
        "prose_wrapper",
        PROSE_WRAPPER_BODY,
        PROSE_WRAPPER_BODY.replace(
            "Customer reviews load here.", "Read what other customers think."
        )
        .replace(
            "<p>Measurements in inches.</p>",
            "<p>All measurements are in inches, taken flat across the garment.</p>",
        )
        .replace("<p>Runs small; size up.</p>", "<p>This style runs small — size up.</p>")
        .replace("Order one size up.", "We suggest going up one size.")
        .replace("Care instructions load here.", "Full care instructions are below."),
    ),
]

# Every hard-fail class the corpus must exercise (the coverage assertion — no class silently
# drops out of the gate as the corpus evolves).
REQUIRED_HARD_FAIL_CLASSES = frozenset(
    {
        "script",
        "noscript",
        "vendor_hook",
        "custom_element",
        "mount_point",
        "selector_obligation",
        "iframe",
        "jsonld_type",
        "affiliate_link",
        "comment",
        "shortcode",
        "style",
        "template_token",
        "blank_destination",
        "malformed_tree",
        "executable_gained",
        # Issue #51 — an attribute value inside a masked entity (an emptied mount configuration).
        "attr_value",
        # Issue #51 round 1 — the structural floor under a hooked wrapper, whose ``mount:<hook>``
        # key is content-insensitive: a subtree child that is neither atomic nor attribute-bearing.
        "nested_element",
        # Issue #53 — a JS hook on an element the mask leaves in place because it carries visible
        # prose. The first silent-pass class that was *reachable* by an ordinary rewrite, so it
        # must never quietly drop out of the gate.
        "hooked_wrapper",
    }
)
