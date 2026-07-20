"""The containment primitive matrix (spec 01 §7; spec 04 §2/§5; issue #41).

Three things this suite pins down:

* **The fuzzy containment measurement** — a page that preserved the mapped text (even with the
  platform's harmless reformatting) is *contained*; one that dropped it is not. Both a
  true-positive arm (must not refuse) and a false-refusal guard.
* **The two refusals are distinct** — a page-builder page (named, routed to the free path) and a
  headless page ("we can't verify") never share wording, and a mere builder *signature* on a
  page that still shows the text does **not** refuse (containment is the gate).
* **The mangle knob is visible to read-back** — a platform that silently drops written content
  makes read-back containment fail (silent-publish-failure detection).

Runs against the mock Shopify adapter's D-014 fidelity render — unit-marked, no Postgres.
"""

from __future__ import annotations

import pytest

from pdpd.adapters.normalized import MappedFieldWrite, PdpField
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.judge.builders import UNRECOGNIZED_BUILDER, detect_builder
from pdpd.judge.containment import (
    DEFAULT_CONFIG,
    ContainmentConfig,
    Determination,
    Phase,
    assess_publish_containment,
    is_headless,
    normalize_text,
    text_containment,
    visible_text,
)

pytestmark = pytest.mark.unit

# Product/1000 → idx 0 → templateSuffix "pagefly"; Product/1001 → idx 1 → default variant.
_PAGEFLY_GID = "gid://shopify/Product/1000"
_DEFAULT_GID = "gid://shopify/Product/1001"


def _adapter(**transport_knobs: object) -> MockShopifyAdapter:
    return MockShopifyAdapter(transport=MockShopifyTransport(**transport_knobs))  # type: ignore[arg-type]


def _url(adapter: MockShopifyAdapter, gid: str) -> str:
    url = adapter.read_product(gid).identifiers.url
    assert url is not None
    return url


# --- normalization ------------------------------------------------------------------------


def test_normalize_strips_case_punctuation_and_whitespace() -> None:
    assert normalize_text("  The   Brake-Pad,  fits!  ") == "the brake pad fits"


def test_visible_text_drops_scripts_and_tags() -> None:
    html = "<div>Real <b>copy</b><script>var x=1;</script> here</div>"
    text = visible_text(html)
    assert "Real" in text and "copy" in text and "here" in text
    assert "var x" not in text


# --- the fuzzy containment measurement ----------------------------------------------------


def test_exact_short_needle_contained() -> None:
    result = text_containment("Brake Pad", "<p>The Brake Pad fits many cars.</p>")
    assert result.contained and result.ratio == 1.0


def test_fuzzy_needle_survives_platform_reformatting() -> None:
    needle = "<p>The Bosch Brake Pads deliver quiet, confident stopping power.</p>"
    # Same words, re-encoded entity, extra whitespace, re-wrapped — a preserved page.
    haystack = (
        "<main><div>The&nbsp;Bosch   Brake Pads deliver quiet,\n confident stopping "
        "power.</div></main>"
    )
    result = text_containment(needle, haystack)
    assert result.contained and result.ratio >= DEFAULT_CONFIG.match_threshold


def test_missing_needle_not_contained() -> None:
    needle = "<p>The Bosch Brake Pads deliver quiet confident stopping power for daily driving.</p>"
    haystack = "<main>Entirely unrelated marketing copy about winter tires and rims.</main>"
    result = text_containment(needle, haystack)
    assert not result.contained and result.ratio < DEFAULT_CONFIG.match_threshold


def test_partial_needle_below_threshold() -> None:
    needle = "<p>The Bosch Brake Pads deliver quiet confident stopping power for daily driving.</p>"
    # Only the first clause survives — a real, dangerous partial loss must not read as contained.
    haystack = "<main>The Bosch Brake Pads deliver quiet</main>"
    result = text_containment(needle, haystack)
    assert not result.contained
    assert 0.0 < result.ratio < DEFAULT_CONFIG.match_threshold


def test_empty_needle_is_vacuously_contained() -> None:
    assert text_containment("", "<p>anything</p>").contained
    assert text_containment("<p>  </p>", "<p>x</p>").contained


def test_threshold_is_config_tunable() -> None:
    needle = "<p>The Bosch Brake Pads deliver quiet confident stopping power for daily driving.</p>"
    haystack = "<main>The Bosch Brake Pads deliver quiet confident stopping power.</main>"
    lax = ContainmentConfig(match_threshold=0.5)
    strict = ContainmentConfig(match_threshold=0.99)
    assert text_containment(needle, haystack, lax).contained
    assert not text_containment(needle, haystack, strict).contained


# --- builder detection --------------------------------------------------------------------


def test_detect_builder_names_pagefly_from_page_signatures() -> None:
    html = (
        '<head><meta name="generator" content="PageFly">'
        '<script src="https://cdn.pagefly.io/runtime.js"></script></head>'
        '<body><div class="pf-section">copy</div></body>'
    )
    detection = detect_builder(page_html=html)
    assert detection is not None and detection.recognized
    assert detection.builder_name == "PageFly"
    assert detection.signals  # named marks recorded for the report


def test_detect_builder_from_template_suffix_alone() -> None:
    detection = detect_builder(page_html="<html></html>", template_signal="pagefly")
    assert detection is not None and detection.builder_name == "PageFly"


def test_detect_builder_from_metafield_namespace() -> None:
    detection = detect_builder(page_html="<html></html>", metafield_namespaces=("shogun",))
    assert detection is not None and detection.builder_name == "Shogun"


def test_unknown_generator_is_unrecognized_builder() -> None:
    html = '<head><meta name="generator" content="MysteryBuilder 9000"></head>'
    detection = detect_builder(page_html=html)
    assert detection is not None and not detection.recognized
    assert detection.builder_name == UNRECOGNIZED_BUILDER


def test_clean_theme_page_has_no_builder() -> None:
    html = '<body><main class="product"><h1>Widget</h1><p>Plain prose.</p></main></body>'
    assert detect_builder(page_html=html) is None


# --- headless detection -------------------------------------------------------------------


def test_headless_shell_detected() -> None:
    html = '<body><div id="__next"></div><script type="module" src="/app.js"></script></body>'
    assert is_headless(html)


def test_prose_page_is_not_headless() -> None:
    html = "<body><main>A comfortably long paragraph of real server-rendered prose.</main></body>"
    assert not is_headless(html)


# --- the assessment matrix (through the fixture render) -----------------------------------


def test_default_variant_page_is_contained() -> None:
    adapter = _adapter()
    product = adapter.read_product(_DEFAULT_GID)
    page = adapter.read_public_page(_url(adapter, _DEFAULT_GID))
    assessment = assess_publish_containment(
        mapped_text=product.description_html or "",
        page_html=page.html,
        status_code=page.status_code,
        template_signal=product.template_signal,
    )
    assert assessment.determination is Determination.CONTAINED
    assert assessment.verified


def test_builder_signature_alone_does_not_refuse() -> None:
    # A PageFly theme variant that still renders the mapped prose: signatures present, but
    # containment is the gate — it must pass, not refuse.
    adapter = _adapter()
    product = adapter.read_product(_PAGEFLY_GID)
    page = adapter.read_public_page(_url(adapter, _PAGEFLY_GID))
    assert "pf-" in page.html and "PageFly" in page.html  # signatures are there
    assessment = assess_publish_containment(
        mapped_text=product.description_html or "",
        page_html=page.html,
        status_code=page.status_code,
        template_signal=product.template_signal,
    )
    assert assessment.determination is Determination.CONTAINED


def test_builder_owned_page_refuses_and_names_the_builder() -> None:
    adapter = _adapter(builder_gids={_PAGEFLY_GID})
    product = adapter.read_product(_PAGEFLY_GID)
    page = adapter.read_public_page(_url(adapter, _PAGEFLY_GID))
    assessment = assess_publish_containment(
        mapped_text=product.description_html or "",
        page_html=page.html,
        status_code=page.status_code,
        template_signal=product.template_signal,
    )
    assert assessment.determination is Determination.BUILDER_REFUSAL
    assert assessment.builder is not None and assessment.builder.builder_name == "PageFly"
    assert assessment.routed_to_free_path
    assert "PageFly" in assessment.message


def test_headless_page_gets_the_headless_refusal() -> None:
    adapter = _adapter(headless_gids={_DEFAULT_GID})
    product = adapter.read_product(_DEFAULT_GID)
    page = adapter.read_public_page(_url(adapter, _DEFAULT_GID))
    assessment = assess_publish_containment(
        mapped_text=product.description_html or "",
        page_html=page.html,
        status_code=page.status_code,
        template_signal=product.template_signal,
    )
    assert assessment.determination is Determination.HEADLESS_REFUSAL
    assert not assessment.routed_to_free_path
    assert "can't verify" in assessment.message.lower()


def test_the_two_refusals_never_read_the_same() -> None:
    adapter_b = _adapter(builder_gids={_PAGEFLY_GID})
    adapter_h = _adapter(headless_gids={_PAGEFLY_GID})
    product = adapter_b.read_product(_PAGEFLY_GID)
    builder = assess_publish_containment(
        mapped_text=product.description_html or "",
        page_html=adapter_b.read_public_page(_url(adapter_b, _PAGEFLY_GID)).html,
        template_signal=product.template_signal,
    )
    headless = assess_publish_containment(
        mapped_text=product.description_html or "",
        page_html=adapter_h.read_public_page(_url(adapter_h, _PAGEFLY_GID)).html,
        template_signal=product.template_signal,
    )
    assert builder.determination is Determination.BUILDER_REFUSAL
    assert headless.determination is Determination.HEADLESS_REFUSAL
    assert builder.message != headless.message
    # The builder refusal routes to the paste path; the headless one cannot.
    assert builder.routed_to_free_path and not headless.routed_to_free_path


def test_unrecognized_builder_refuses_pre_publish_on_foreign_copy() -> None:
    # A page full of copy that is not ours and carries no known signature: at mapping time the
    # body is owned by something we can't write through — refuse (fail closed), unnamed.
    foreign = "<main>" + ("This body is owned by an unknown system. " * 6) + "</main>"
    assessment = assess_publish_containment(
        mapped_text="<p>Our carefully written brake-pad description.</p>",
        page_html=foreign,
        phase=Phase.PRE_PUBLISH,
    )
    assert assessment.determination is Determination.BUILDER_REFUSAL
    assert assessment.builder is not None and not assessment.builder.recognized


# --- the mangle knob → read-back silent-publish-failure -----------------------------------

_DISTINCTIVE = "<p>Brand-new brake copy.</p><ul><li>Ceramic-XZ9 unique-marker compound</li></ul>"


def _write_and_readback(adapter: MockShopifyAdapter, gid: str) -> str:
    write = MappedFieldWrite(
        field=PdpField.DESCRIPTION, platform_address="descriptionHtml", value=_DISTINCTIVE
    )
    adapter.write_fields(gid, (write,))
    return adapter.read_public_page(_url(adapter, gid)).html


def test_write_reads_back_contained_without_mangle() -> None:
    adapter = _adapter()  # default product, faithful render
    html = _write_and_readback(adapter, _DEFAULT_GID)
    assessment = assess_publish_containment(
        mapped_text=_DISTINCTIVE, page_html=html, phase=Phase.READ_BACK
    )
    assert assessment.determination is Determination.CONTAINED


def test_mangle_makes_read_back_containment_fail() -> None:
    adapter = _adapter(mangle=True)
    html = _write_and_readback(adapter, _DEFAULT_GID)
    assert "unique-marker" not in html  # the platform dropped the distinctive tail
    assessment = assess_publish_containment(
        mapped_text=_DISTINCTIVE, page_html=html, phase=Phase.READ_BACK
    )
    assert assessment.determination is Determination.NOT_CONTAINED
    assert "silent publish failure" in assessment.message.lower()
