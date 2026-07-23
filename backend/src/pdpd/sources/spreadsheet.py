"""Spreadsheet ingest — CSV and XLSX, the *preferred* source kind (ADR 0004).

A spreadsheet is the cleanest manufacturer source: it is already tabular, already the merchant's
own export, and needs no scraping and no OCR. This parser reduces a CSV or XLSX to the shared
:class:`~pdpd.sources.interface.NormalizedSource` — a header row plus data rows — and detects any
identifier columns so a later unit's relevance match can key on them.

License-clean and dependency-light: CSV is the standard library; XLSX is ``openpyxl`` (MIT). No
macro execution, no formula evaluation — ``openpyxl`` is opened ``data_only`` and read-only, so an
uploaded workbook is inert data, never code.

The parser does not judge usability — it raises :class:`~pdpd.sources.interface.IngestError` only
for a genuinely *unreadable* file (not a spreadsheet at all) or a structurally empty one (no header,
or a header with no data rows). "Is this content good enough to use" is the usability gate's call,
downstream, on the normalized record this returns.
"""

from __future__ import annotations

import csv
import hashlib
import io

from pdpd.sources.identifiers import detect_identifiers
from pdpd.sources.interface import (
    Extractor,
    IngestError,
    IngestOutcome,
    NormalizedSource,
    ReasonCode,
    SourceKind,
)

#: XLSX and legacy-XLS magic bytes — an XLSX is a ZIP (``PK\x03\x04``); an XLS is the OLE2
#: compound-file signature. Used only to route parsing, never as a usability judgment.
_ZIP_MAGIC = b"PK\x03\x04"
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _content_hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _rows_to_source(
    origin: str,
    extractor: Extractor,
    header: list[str],
    data_rows: list[list[str]],
    content_hash: str,
) -> NormalizedSource:
    """Assemble a :class:`NormalizedSource` from a parsed header + data rows.

    Rows are dicts keyed by header (blank/duplicate headers get positional ``column_N`` names so no
    cell is dropped). Identifiers are detected only for a **single-row** sheet — a one-product
    export — because a multi-row sheet has no single source-level identifier (that is per-product,
    resolved later, per row).
    """
    names = _dedupe_headers(header)
    rows = tuple(
        {names[i]: (row[i] if i < len(row) else "") for i in range(len(names))} for row in data_rows
    )
    identifiers: dict[str, str] = {}
    if len(rows) == 1:
        identifiers = detect_identifiers(dict(rows[0]))
    warnings: list[str] = []
    if any(not h.strip() for h in header):
        warnings.append("blank_header_column")
    return NormalizedSource(
        kind=SourceKind.SPREADSHEET,
        origin=origin,
        content_hash=content_hash,
        extractor=extractor,
        fields={},
        rows=rows,
        identifiers=identifiers,
        text="",
        warnings=tuple(warnings),
    )


def _dedupe_headers(header: list[str]) -> list[str]:
    """Name every column: keep real headers, give blank/duplicate ones a stable ``column_N``."""
    seen: dict[str, int] = {}
    out: list[str] = []
    for i, raw in enumerate(header):
        name = (raw or "").strip()
        if not name:
            name = f"column_{i + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 0
        out.append(name)
    return out


def _parse_csv(raw: bytes) -> tuple[list[str], list[list[str]]]:
    try:
        text = raw.decode("utf-8-sig")  # tolerate a BOM from Excel exports
    except UnicodeDecodeError:
        try:
            text = raw.decode("latin-1")
        except Exception as exc:  # pragma: no cover - latin-1 decodes any byte
            raise IngestError(
                IngestOutcome.REJECTED,
                ReasonCode.SPREADSHEET_UNPARSEABLE,
                detail=f"CSV is not decodable text: {exc}",
            ) from exc
    reader = csv.reader(io.StringIO(text))
    all_rows = [row for row in reader if any(cell.strip() for cell in row)]
    if not all_rows:
        return [], []
    return all_rows[0], all_rows[1:]


def _parse_xlsx(raw: bytes) -> tuple[list[str], list[list[str]]]:
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover - openpyxl is a hard dependency
        raise IngestError(
            IngestOutcome.REJECTED,
            ReasonCode.SPREADSHEET_UNPARSEABLE,
            detail="openpyxl unavailable",
        ) from exc
    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:
        raise IngestError(
            IngestOutcome.REJECTED,
            ReasonCode.SPREADSHEET_UNPARSEABLE,
            detail=f"not a readable XLSX workbook: {exc}",
        ) from exc
    try:
        ws = wb.active
        matrix: list[list[str]] = []
        for row in ws.iter_rows(values_only=True):
            cells = ["" if v is None else str(v) for v in row]
            if any(c.strip() for c in cells):
                matrix.append(cells)
    finally:
        wb.close()
    if not matrix:
        return [], []
    width = max(len(r) for r in matrix)
    matrix = [r + [""] * (width - len(r)) for r in matrix]
    return matrix[0], matrix[1:]


def parse_spreadsheet(raw: bytes, *, origin: str, filename: str | None = None) -> NormalizedSource:
    """Parse spreadsheet ``raw`` bytes to a :class:`NormalizedSource` (CSV or XLSX).

    Routing is by content magic first (an XLSX/XLS signature → the workbook path), then by a
    ``.csv`` filename hint, else CSV as the permissive default. A legacy binary ``.xls`` is refused
    honestly rather than mis-parsed — pdpd asks for CSV/XLSX. A structurally empty sheet (no header,
    or a header with zero data rows) is :attr:`ReasonCode.SPREADSHEET_NO_ROWS`.
    """
    if not raw or not raw.strip():
        raise IngestError(
            IngestOutcome.REFUSED,
            ReasonCode.EMPTY_SOURCE,
            detail="the uploaded spreadsheet is empty",
        )
    content_hash = _content_hash(raw)
    name = (filename or "").lower()

    if raw[: len(_OLE2_MAGIC)] == _OLE2_MAGIC:
        # A legacy .xls (OLE2). openpyxl does not read it; do not pretend to.
        raise IngestError(
            IngestOutcome.REJECTED,
            ReasonCode.SPREADSHEET_UNPARSEABLE,
            detail="legacy .xls is not supported — re-save as .xlsx or .csv",
        )

    if raw[: len(_ZIP_MAGIC)] == _ZIP_MAGIC or name.endswith(".xlsx"):
        extractor = Extractor.XLSX
        header, data_rows = _parse_xlsx(raw)
    else:
        extractor = Extractor.CSV
        header, data_rows = _parse_csv(raw)

    if not header:
        raise IngestError(
            IngestOutcome.REJECTED,
            ReasonCode.SPREADSHEET_NO_ROWS,
            detail="the spreadsheet has no readable header row",
        )
    if not data_rows:
        raise IngestError(
            IngestOutcome.REJECTED,
            ReasonCode.SPREADSHEET_NO_ROWS,
            detail="the spreadsheet has a header but no data rows",
        )

    return _rows_to_source(origin, extractor, header, data_rows, content_hash)


__all__ = ["parse_spreadsheet"]
