"""Identifier detection + normalization — the seed of ADR 0003's stage-0 match (issue #96).

Postgres-free coverage of :mod:`pdpd.sources.identifiers`: label recognition is spelling-tolerant,
and value normalization makes separated and unseparated codes compare equal.
"""

from __future__ import annotations

import pytest

from pdpd.sources.identifiers import (
    canonical_id_for_label,
    detect_identifiers,
    normalize_id_value,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "label, canonical",
    [
        ("MPN", "mpn"),
        ("Manufacturer Part #", "mpn"),
        ("manufacturer_part_no", "mpn"),
        ("UPC", "upc"),
        ("UPC Code", "upc"),
        ("gtin13", "gtin"),
        ("ean13", "ean"),
        ("Barcode", "gtin"),
        ("SKU", "sku"),
        ("ISBN-13", "isbn"),
        ("color", None),
        ("", None),
    ],
)
def test_canonical_id_for_label(label, canonical):
    assert canonical_id_for_label(label) == canonical


def test_numeric_ids_normalize_to_bare_digits():
    # Separated and unseparated UPCs must compare equal downstream.
    assert normalize_id_value("upc", "012-345-678905") == "012345678905"
    assert normalize_id_value("upc", "012345678905") == "012345678905"


def test_alphanumeric_ids_upper_and_strip_space():
    assert normalize_id_value("mpn", "aw 3000") == "AW3000"
    assert normalize_id_value("sku", " sku-9 ") == "SKU-9"


def test_detect_identifiers_finds_and_normalizes():
    found = detect_identifiers({"MPN": "AW-3000", "UPC": "012 345 678905", "Color": "red"})
    assert found == {"mpn": "AW-3000", "upc": "012345678905"}


def test_detect_identifiers_ignores_blank_values():
    # A labelled-but-empty identifier cell is not an identifier.
    assert detect_identifiers({"MPN": "   ", "SKU": ""}) == {}
