"""The ingest orchestrator's ordering — attestation & legal checks precede any fetch (issue #96).

Postgres-free coverage of :func:`pdpd.sources.ingest.ingest_source` for the *refusal* paths, which
never touch the database (so ``db`` is unused and passed as ``None``): a missing attestation, a
blocklisted host, and a broad/homepage URL are each refused **before** the fetch seam is consulted —
proven by the recording fetcher's empty request log. This is the unit-level twin of the component
acceptance, fast enough to make the "no outbound attempt" ordering cheap to regression-guard.
"""

from __future__ import annotations

import uuid

import pytest

from pdpd.seams.model_gateway import StubModelGateway
from pdpd.sources.attestation import ATTESTATION_VERSION, Attestation
from pdpd.sources.fetcher import RecordingMockFetcher
from pdpd.sources.ingest import ingest_source
from pdpd.sources.interface import IngestOutcome, ReasonCode, SourceKind

pytestmark = pytest.mark.unit

_ACCEPTED = Attestation(accepted=True, version=ATTESTATION_VERSION)


def _ingest(url: str, attestation):
    fetcher = RecordingMockFetcher()
    result = ingest_source(
        None,  # refusal paths never persist, so no session is needed
        store_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        kind=SourceKind.URL,
        attestation=attestation,
        gateway=StubModelGateway(),
        fetcher=fetcher,
        url=url,
    )
    return result, fetcher


def test_missing_attestation_refuses_before_any_fetch():
    result, fetcher = _ingest("https://acme-parts.com/products/widget-3000", None)
    assert result.result.outcome is IngestOutcome.REFUSED
    assert result.result.reason is ReasonCode.ATTESTATION_REQUIRED
    assert fetcher.request_log == ()  # no outbound attempt


def test_blocklisted_url_refuses_before_any_fetch():
    result, fetcher = _ingest("https://www.amazon.com/dp/B0001", _ACCEPTED)
    assert result.result.outcome is IngestOutcome.REFUSED
    assert result.result.reason is ReasonCode.BLOCKLISTED_MARKETPLACE
    assert fetcher.request_log == ()


def test_broad_url_refuses_before_any_fetch():
    result, fetcher = _ingest("https://acme-parts.com", _ACCEPTED)
    assert result.result.outcome is IngestOutcome.REFUSED
    assert result.result.reason is ReasonCode.BROAD_URL_NO_CRAWL
    assert fetcher.request_log == ()
