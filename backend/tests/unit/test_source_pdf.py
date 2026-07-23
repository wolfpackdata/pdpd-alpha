"""PDF ingest — born-digital via pdfplumber, scanned rejected up front (ADR 0004, issue #96).

Postgres-free coverage of :mod:`pdpd.sources.pdf`:

* A born-digital PDF (built by the ``make_pdf`` fixture) extracts to text + detected identifiers.
* A scanned/image PDF (no extractable text) is **rejected up front** with
  :attr:`ReasonCode.PDF_NO_EXTRACTABLE_TEXT` — the usability gate consulting the **stubbed** priced
  OCR escalation, which refuses (a go-live credential, never attempted).
* A real (test-injected) OCR escalation resolves a scanned PDF — proving the seam is real, not
  decorative.
* A non-PDF file is rejected, not ground on.
"""

from __future__ import annotations

import pytest

from pdpd.sources.interface import Extractor, IngestError, ReasonCode, SourceKind
from pdpd.sources.pdf import (
    PricedOcrUnavailable,
    StubbedPricedOcr,
    build_ocr_escalation,
    parse_pdf,
)

pytestmark = pytest.mark.unit


def test_born_digital_pdf_extracts_text_and_identifiers(make_pdf):
    raw = make_pdf(["Acme Widget 3000", "MPN: AW-3000", "UPC: 012345678905"])
    source = parse_pdf(raw, origin="spec.pdf", filename="spec.pdf")
    assert source.kind is SourceKind.PDF
    assert source.extractor is Extractor.PDFPLUMBER
    assert "Acme Widget 3000" in source.text
    assert source.fields["name"] == "Acme Widget 3000"
    assert source.identifiers == {"mpn": "AW-3000", "upc": "012345678905"}


def test_scanned_pdf_is_rejected_up_front(scanned_pdf):
    with pytest.raises(IngestError) as exc:
        parse_pdf(scanned_pdf, origin="scan.pdf", filename="scan.pdf")
    assert exc.value.reason is ReasonCode.PDF_NO_EXTRACTABLE_TEXT
    # The rejection detail names the go-live escalation, not a garbage extract.
    assert "OCR" in (exc.value.detail or "")


def test_stubbed_priced_ocr_refuses_never_attempts():
    with pytest.raises(PricedOcrUnavailable):
        StubbedPricedOcr().extract_text(b"%PDF-1.4")
    assert isinstance(build_ocr_escalation(), StubbedPricedOcr)


def test_injected_ocr_escalation_recovers_a_scanned_pdf(scanned_pdf):
    class FakeOcr:
        def extract_text(self, raw: bytes) -> str:
            return "Recovered Widget\nMPN: OCR-1"

    source = parse_pdf(scanned_pdf, origin="scan.pdf", filename="scan.pdf", ocr=FakeOcr())
    assert "Recovered Widget" in source.text
    assert source.identifiers == {"mpn": "OCR-1"}


def test_non_pdf_bytes_are_rejected():
    with pytest.raises(IngestError) as exc:
        parse_pdf(b"this is not a pdf at all", origin="x.pdf", filename="x.pdf")
    assert exc.value.reason is ReasonCode.PDF_NO_EXTRACTABLE_TEXT
