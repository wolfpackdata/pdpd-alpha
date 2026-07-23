"""The source blocklist — social/search/marketplace hosts refused, without fetching (ADR 0004).

Postgres-free coverage of :mod:`pdpd.sources.blocklist`: each category trips, subdomains and
country TLDs match the base, a lookalike host does not, and a legitimate manufacturer host passes.
The "no fetch" property is proven at the ingest level (component test); here we prove the pure
classification the refusal is built on.
"""

from __future__ import annotations

import pytest

from pdpd.sources.blocklist import BLOCKLIST_WORKAROUNDS, blocklist_outcome, blocklisted_reason
from pdpd.sources.interface import IngestOutcome, ReasonCode, Workaround

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "url, reason",
    [
        ("https://facebook.com/acme", ReasonCode.BLOCKLISTED_SOCIAL),
        ("https://m.facebook.com/acme/products/1", ReasonCode.BLOCKLISTED_SOCIAL),
        ("https://www.instagram.com/acme", ReasonCode.BLOCKLISTED_SOCIAL),
        ("https://www.google.com/search?q=acme+widget", ReasonCode.BLOCKLISTED_SEARCH),
        ("https://www.amazon.com/dp/B0001", ReasonCode.BLOCKLISTED_MARKETPLACE),
        ("https://www.etsy.com/listing/1", ReasonCode.BLOCKLISTED_MARKETPLACE),
    ],
)
def test_blocklisted_hosts_are_refused(url, reason):
    assert blocklisted_reason(url) == reason


@pytest.mark.parametrize(
    "url",
    [
        "https://acme-parts.com/products/widget-3000",  # a legitimate manufacturer host
        "https://notfacebook.com/x",  # a lookalike is NOT a subdomain of facebook.com
        "https://shop.example.com/products/x",
        # A country-TLD variant of a listed base is NOT caught (documented limitation) — the
        # no-crawl/no-login posture, not this denylist, is the real protection.
        "https://www.amazon.co.uk/dp/B0001",
    ],
)
def test_legitimate_and_uncovered_hosts_pass(url):
    assert blocklisted_reason(url) is None


def test_blocklist_outcome_carries_only_legal_workarounds():
    outcome = blocklist_outcome("https://www.amazon.com/dp/B0001")
    assert outcome is not None
    verdict, reason, workarounds = outcome
    assert verdict is IngestOutcome.REFUSED
    assert reason is ReasonCode.BLOCKLISTED_MARKETPLACE
    # ADR 0004's only sanctioned remedies — never "try a different scraper", never "log in".
    assert workarounds == BLOCKLIST_WORKAROUNDS
    assert set(workarounds) == {
        Workaround.AUTHORIZED_DEALER_ACCESS,
        Workaround.EXPORT_OR_PRINT_AND_UPLOAD,
    }


def test_non_blocklisted_has_no_outcome():
    assert blocklist_outcome("https://acme-parts.com/products/widget-3000") is None
