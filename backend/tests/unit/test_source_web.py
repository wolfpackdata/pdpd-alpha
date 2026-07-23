"""Web ingest — one fetch, JSON-LD → platform JSON → DOM, no crawl (ADR 0004, issue #96).

Postgres-free coverage of :mod:`pdpd.sources.web` over the recording fetcher:

* Product JSON-LD is the preferred extract; the platform-JSON and DOM fallbacks each work when the
  richer signal is absent.
* Exactly **one** fetch is made per ingest — asserted on the fetcher's request log (no second
  request, no sitemap, no discovery).
* A page with no product signal is rejected honestly, still one fetch.
"""

from __future__ import annotations

import pytest

from pdpd.sources.fetcher import RecordingMockFetcher
from pdpd.sources.interface import Extractor, IngestError, ReasonCode, SourceKind
from pdpd.sources.web import parse_web_source

pytestmark = pytest.mark.unit

_JSONLD = """
<!doctype html><html><head>
<script type="application/ld+json">
{"@context":"https://schema.org","@type":"Product","name":"Acme Widget 3000",
 "description":"A rugged widget for the road ahead, built to last.",
 "brand":{"@type":"Brand","name":"Acme"},"mpn":"AW-3000","gtin13":"0012345678905",
 "sku":"SKU-9"}
</script></head><body><h1>ignored</h1></body></html>
"""

_PLATFORM_JSON = """
<!doctype html><html><head></head><body>
<script type="application/json">
{"product":{"title":"Bolt M8","body_html":"<p>An <b>M8</b> bolt, zinc plated.</p>",
 "vendor":"Fastenal","variants":[{"sku":"BX-1","barcode":"0044444444444"}]}}
</script></body></html>
"""

_DOM_ONLY = """
<!doctype html><html><head>
<meta property="og:title" content="Gasket 12mm">
<meta name="description" content="A 12mm nitrile gasket for high-temperature service.">
</head><body></body></html>
"""

# A client-rendered (headless) shell: an empty mount + a JS bundle, no server-side product signal
# on any path — the realistic "bot wall / JS shell" case ADR 0004 has the extract reject honestly.
_NO_PRODUCT = (
    "<!doctype html><html><head></head><body>"
    '<div id="__next"></div><script src="/app.bundle.js"></script></body></html>'
)


def test_jsonld_is_the_preferred_extract():
    url = "https://acme.com/products/widget-3000"
    fetcher = RecordingMockFetcher()
    fetcher.register(url, _JSONLD)
    source = parse_web_source(url, fetcher)
    assert source.kind is SourceKind.URL
    assert source.extractor is Extractor.JSON_LD
    assert source.fields["name"] == "Acme Widget 3000"
    assert source.fields["brand"] == "Acme"
    assert source.identifiers["mpn"] == "AW-3000"
    assert source.identifiers["ean"] == "0012345678905"
    # Exactly one fetch — no crawl, no discovery.
    assert fetcher.request_log == (url,)


def test_platform_json_fallback():
    url = "https://acme.com/products/bolt-m8"
    fetcher = RecordingMockFetcher()
    fetcher.register(url, _PLATFORM_JSON)
    source = parse_web_source(url, fetcher)
    assert source.extractor is Extractor.PLATFORM_JSON
    assert source.fields["name"] == "Bolt M8"
    assert "M8 bolt" in source.fields["description"]
    assert source.identifiers["sku"] == "BX-1"


def test_dom_fallback():
    url = "https://acme.com/products/gasket-12mm"
    fetcher = RecordingMockFetcher()
    fetcher.register(url, _DOM_ONLY)
    source = parse_web_source(url, fetcher)
    assert source.extractor is Extractor.DOM
    assert source.fields["name"] == "Gasket 12mm"
    assert "nitrile" in source.fields["description"]
    assert fetcher.request_log == (url,)


def test_page_with_no_product_signal_is_rejected_still_one_fetch():
    url = "https://acme.com/products/mystery"
    fetcher = RecordingMockFetcher()
    fetcher.register(url, _NO_PRODUCT)
    with pytest.raises(IngestError) as exc:
        parse_web_source(url, fetcher)
    assert exc.value.reason is ReasonCode.WEB_NO_PRODUCT_DATA
    assert fetcher.request_log == (url,)  # rejected, but still exactly one fetch


def test_non_200_is_rejected():
    url = "https://acme.com/products/blocked"
    fetcher = RecordingMockFetcher()
    fetcher.register(url, "bot wall", status=403)
    with pytest.raises(IngestError) as exc:
        parse_web_source(url, fetcher)
    assert exc.value.reason is ReasonCode.WEB_NO_PRODUCT_DATA
