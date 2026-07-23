"""The no-crawl URL gate — homepage/section/discovery refused, a product URL allowed (ADR 0004).

Postgres-free coverage of :mod:`pdpd.sources.urls.classify_web_url`: a broad/homepage/discovery
input is refused with :attr:`ReasonCode.BROAD_URL_NO_CRAWL` and the "give me the exact URL"
workaround; a specific product URL returns ``None`` (allowed through to the one fetch). This is the
line that makes "no crawl" a property of the code.
"""

from __future__ import annotations

import pytest

from pdpd.sources.interface import IngestOutcome, ReasonCode, Workaround
from pdpd.sources.urls import classify_web_url, registrable_suffix_match, url_host

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "url, reason",
    [
        ("https://acme-parts.com", ReasonCode.BROAD_URL_NO_CRAWL),  # homepage
        ("https://acme-parts.com/", ReasonCode.BROAD_URL_NO_CRAWL),  # homepage w/ slash
        ("https://acme-parts.com/collections", ReasonCode.BROAD_URL_NO_CRAWL),  # section index
        ("https://acme-parts.com/products", ReasonCode.BROAD_URL_NO_CRAWL),  # bare product index
        ("https://acme-parts.com/search?q=widget", ReasonCode.BROAD_URL_NO_CRAWL),  # search
        ("https://acme-parts.com/sitemap.xml", ReasonCode.BROAD_URL_NO_CRAWL),  # discovery artifact
        ("https://acme-parts.com/robots.txt", ReasonCode.BROAD_URL_NO_CRAWL),
        ("not a url", ReasonCode.MALFORMED_URL),
        ("ftp://", ReasonCode.MALFORMED_URL),
    ],
)
def test_broad_and_malformed_urls_are_refused(url, reason):
    result = classify_web_url(url)
    assert result is not None
    outcome, got_reason, workarounds = result
    assert outcome is IngestOutcome.REFUSED
    assert got_reason is reason
    assert Workaround.PROVIDE_EXACT_PRODUCT_URL in workarounds


@pytest.mark.parametrize(
    "url",
    [
        "https://acme-parts.com/products/widget-3000",
        "https://acme-parts.com/product/widget-3000",
        "https://acme-parts.com/catalog/fasteners/bolt-m8",
        "https://acme-parts.com/p/AW-3000",
    ],
)
def test_specific_product_urls_are_allowed(url):
    # None == "not refused" == fetch the one page.
    assert classify_web_url(url) is None


def test_host_and_suffix_helpers():
    assert url_host("https://Shop.Example.com/x") == "shop.example.com"
    assert registrable_suffix_match("m.facebook.com", frozenset({"facebook.com"})) is True
    assert registrable_suffix_match("notfacebook.com", frozenset({"facebook.com"})) is False
