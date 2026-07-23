"""PDF ingest — born-digital via pdfplumber, with the priced-OCR escalation as a stubbed seam.

ADR 0004's ruling in code: *"we are not building a PDF-reading agent."* pdpd reads **born-digital**
PDFs locally with **pdfplumber** (pdfminer.six under it — MIT, license-clean; **not** PyMuPDF/AGPL),
and puts a **usability gate** in front of the priced/ML escalations rather than grinding on a source
it cannot read.

The escalation seam is real but **stubbed**: a PDF with no extractable text is a scanned/image PDF
whose only path is OCR (Docling for the free ML tier, **Mistral OCR** for priced bulk). Mistral OCR
is a **§9 go-live credential** — :class:`StubbedPricedOcr` is wired in its place and *refuses*
rather than attempting any network call. So a scanned PDF is **rejected up front**
(:attr:`ReasonCode.PDF_NO_EXTRACTABLE_TEXT`) on the local path, exactly as the acceptance requires,
while the seam that a real OCR drops into is present and named. Swapping in Docling/Mistral at
go-live changes only which :class:`PricedOcr` :func:`build_ocr_escalation` returns.
"""

from __future__ import annotations

import hashlib
import io
import re
from typing import Protocol, runtime_checkable

import pdfplumber

from pdpd.sources.identifiers import (
    canonical_id_for_label,
    detect_identifiers,
)
from pdpd.sources.interface import (
    Extractor,
    IngestError,
    IngestOutcome,
    NormalizedSource,
    ReasonCode,
    SourceKind,
)

#: A born-digital page must yield at least this many non-space characters to count as "has text".
#: One or two stray glyphs from a mostly-image page is not a readable source — that still escalates.
_MIN_TEXT_CHARS = 16


class PricedOcrUnavailable(Exception):
    """The priced/ML OCR escalation is not wired in this build (a §9 go-live credential)."""


@runtime_checkable
class PricedOcr(Protocol):
    """The OCR-escalation seam a scanned PDF would take (Docling / Mistral OCR at go-live)."""

    def extract_text(self, raw: bytes) -> str:
        """OCR ``raw`` PDF bytes to text. The stub refuses; a real impl calls the priced API."""
        ...


class StubbedPricedOcr:
    """The build-time stand-in: it **refuses**, never reaches the network (D-023, §9 go-live).

    Present so the usability gate has a seam to consult and so the rejection can honestly say "OCR
    is the path, and it is a go-live credential" — not so it can do OCR. Attempting a call raises.
    """

    def extract_text(self, raw: bytes) -> str:  # noqa: ARG002 - stub takes the shape, does nothing
        raise PricedOcrUnavailable(
            "priced OCR (Mistral OCR) is a go-live credential and is not wired in this build"
        )


def build_ocr_escalation() -> PricedOcr:
    """Select the OCR escalation implementation — the stub until go-live keys land (ADR 0004 §9)."""
    return StubbedPricedOcr()


def _content_hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _identifiers_from_text(text: str) -> dict[str, str]:
    """Detect ``Label: value`` identifier pairs in free PDF text (MPN/UPC/GTIN/EAN/SKU/ISBN)."""
    pairs: dict[str, str] = {}
    pattern = r"([A-Za-z][A-Za-z .#/_-]{0,30}?)\s*[:#]\s*([A-Za-z0-9][A-Za-z0-9-]*)"
    for match in re.finditer(pattern, text):
        label, value = match.group(1), match.group(2)
        if canonical_id_for_label(label) and label not in pairs:
            pairs[label] = value
    return detect_identifiers(pairs)


def _title_from_text(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return " ".join(stripped.split())[:200]
    return ""


def parse_pdf(
    raw: bytes,
    *,
    origin: str,
    filename: str | None = None,
    ocr: PricedOcr | None = None,
) -> NormalizedSource:
    """Parse a **born-digital** PDF to a :class:`NormalizedSource`; escalate/reject a scanned one.

    Extracts text and any tables with pdfplumber. If the document yields no extractable text (a
    scanned/image PDF), the OCR escalation seam is consulted — and since it is
    :class:`StubbedPricedOcr` in this build, the source is **rejected up front** with
    :attr:`ReasonCode.PDF_NO_EXTRACTABLE_TEXT`. A file pdfplumber cannot open at all is rejected the
    same way (it is not a usable PDF). The parser never "grinds on" an unreadable source.
    """
    if not raw or not raw.strip():
        raise IngestError(
            IngestOutcome.REFUSED,
            ReasonCode.EMPTY_SOURCE,
            detail="the uploaded PDF is empty",
        )
    content_hash = _content_hash(raw)
    escalation = ocr if ocr is not None else build_ocr_escalation()

    try:
        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            texts: list[str] = []
            table_rows: list[dict[str, str]] = []
            for page in pdf.pages:
                page_text = page.extract_text() or ""
                if page_text.strip():
                    texts.append(page_text)
                for table in page.extract_tables() or []:
                    table_rows.extend(_table_to_rows(table))
    except IngestError:
        raise
    except Exception as exc:
        # Not a readable PDF at all — rejected up front, not fought.
        raise IngestError(
            IngestOutcome.REJECTED,
            ReasonCode.PDF_NO_EXTRACTABLE_TEXT,
            detail=f"pdfplumber could not open the file as a PDF: {exc}",
        ) from exc

    full_text = "\n".join(texts).strip()

    if len(full_text) < _MIN_TEXT_CHARS:
        # A scanned/image PDF. The only path is OCR — the priced escalation, a go-live credential.
        # Consult the seam; the stub refuses, so this is an honest up-front rejection.
        try:
            recovered = escalation.extract_text(raw)
        except PricedOcrUnavailable as exc:
            raise IngestError(
                IngestOutcome.REJECTED,
                ReasonCode.PDF_NO_EXTRACTABLE_TEXT,
                detail=(
                    "no extractable text (scanned/image PDF); OCR escalation is a go-live "
                    f"credential and is not available locally: {exc}"
                ),
            ) from exc
        full_text = (recovered or "").strip()
        if len(full_text) < _MIN_TEXT_CHARS:
            raise IngestError(
                IngestOutcome.REJECTED,
                ReasonCode.PDF_NO_EXTRACTABLE_TEXT,
                detail="OCR escalation returned no usable text",
            )

    fields: dict[str, str] = {}
    title = _title_from_text(full_text)
    if title:
        fields["name"] = title
    identifiers = _identifiers_from_text(full_text)

    return NormalizedSource(
        kind=SourceKind.PDF,
        origin=origin if origin else (filename or "upload.pdf"),
        content_hash=content_hash,
        extractor=Extractor.PDFPLUMBER,
        fields=fields,
        rows=tuple(table_rows),
        identifiers=identifiers,
        text=full_text,
        warnings=(),
    )


def _table_to_rows(table: list[list[str | None]]) -> list[dict[str, str]]:
    """Turn one pdfplumber table (header row + body) into header-keyed row dicts."""
    cleaned = [[("" if c is None else " ".join(str(c).split())) for c in row] for row in table]
    cleaned = [row for row in cleaned if any(c for c in row)]
    if len(cleaned) < 2:
        return []
    header = [h or f"column_{i + 1}" for i, h in enumerate(cleaned[0])]
    rows: list[dict[str, str]] = []
    for body in cleaned[1:]:
        rows.append({header[i]: (body[i] if i < len(header) else "") for i in range(len(header))})
    return rows


__all__ = [
    "PricedOcr",
    "PricedOcrUnavailable",
    "StubbedPricedOcr",
    "build_ocr_escalation",
    "parse_pdf",
]
