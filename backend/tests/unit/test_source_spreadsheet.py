"""Spreadsheet ingest — CSV/XLSX to a normalized record (ADR 0004, issue #96).

Postgres-free coverage of :mod:`pdpd.sources.spreadsheet`: a CSV and an XLSX both reduce to
header-keyed rows; a single-row sheet's identifier columns are detected and normalized; an empty or
header-only sheet is rejected up front; a legacy binary ``.xls`` is refused honestly.
"""

from __future__ import annotations

import io

import pytest

from pdpd.sources.interface import Extractor, IngestError, ReasonCode, SourceKind
from pdpd.sources.spreadsheet import parse_spreadsheet

pytestmark = pytest.mark.unit


def _xlsx_bytes(rows: list[list[str]]) -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_csv_parses_to_header_keyed_rows():
    raw = b"Name,MPN,Weight\nAcme Widget,AW-3000,2.5kg\nBolt,BX-1,10g\n"
    source = parse_spreadsheet(raw, origin="parts.csv", filename="parts.csv")
    assert source.kind is SourceKind.SPREADSHEET
    assert source.extractor is Extractor.CSV
    assert len(source.rows) == 2
    assert source.rows[0] == {"Name": "Acme Widget", "MPN": "AW-3000", "Weight": "2.5kg"}
    # Multi-row sheets carry no single source-level identifier (that is per-row, resolved later).
    assert source.identifiers == {}


def test_single_row_sheet_detects_identifiers():
    raw = b"Name,MPN,UPC\nAcme Widget 3000,AW-3000,012-345-678905\n"
    source = parse_spreadsheet(raw, origin="one.csv", filename="one.csv")
    assert source.identifiers == {"mpn": "AW-3000", "upc": "012345678905"}


def test_xlsx_parses():
    raw = _xlsx_bytes([["Name", "SKU"], ["Acme Widget", "SKU-9"]])
    source = parse_spreadsheet(raw, origin="parts.xlsx", filename="parts.xlsx")
    assert source.extractor is Extractor.XLSX
    assert source.rows[0]["Name"] == "Acme Widget"
    assert source.identifiers == {"sku": "SKU-9"}


def test_empty_spreadsheet_is_refused():
    with pytest.raises(IngestError) as exc:
        parse_spreadsheet(b"   ", origin="empty.csv", filename="empty.csv")
    assert exc.value.reason is ReasonCode.EMPTY_SOURCE


def test_header_only_sheet_is_rejected():
    with pytest.raises(IngestError) as exc:
        parse_spreadsheet(b"Name,MPN\n", origin="h.csv", filename="h.csv")
    assert exc.value.reason is ReasonCode.SPREADSHEET_NO_ROWS


def test_legacy_xls_is_refused_honestly():
    ole2 = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 32
    with pytest.raises(IngestError) as exc:
        parse_spreadsheet(ole2, origin="old.xls", filename="old.xls")
    assert exc.value.reason is ReasonCode.SPREADSHEET_UNPARSEABLE
