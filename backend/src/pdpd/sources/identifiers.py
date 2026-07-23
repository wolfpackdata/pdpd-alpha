"""Identifier detection and normalization — the seed of ADR 0003's stage-0 match.

Every source kind wants the same small thing: spot the *identifier* columns/labels (MPN, UPC,
GTIN, EAN, SKU, ISBN) and normalize their values to a comparable form. Capturing them at ingest is
what lets ADR 0003's relevance cascade short-circuit on an identifier match later — but that is a
*future* unit; here we only detect and normalize, we do not match anything.

Pure and dependency-free. Header/label recognition is spelling-tolerant (case- and
punctuation-insensitive); value normalization strips separators from the numeric codes (UPC/GTIN/
EAN) and upper-cases the alphanumerics (MPN/SKU/ISBN), so ``"012-345-678905"`` and
``"012345678905"`` compare equal downstream.
"""

from __future__ import annotations

import re

#: canonical id name → the normalized header/label spellings that denote it.
_ALIASES: dict[str, frozenset[str]] = {
    "mpn": frozenset(
        {
            "mpn",
            "manufacturerpartnumber",
            "manufacturerpartno",
            "manufacturerpart",
            "partnumber",
            "partno",
            "part",
            "partnum",
        }
    ),
    "upc": frozenset({"upc", "upccode", "upca", "universalproductcode"}),
    "gtin": frozenset({"gtin", "gtin12", "gtin13", "gtin14", "barcode"}),
    "ean": frozenset({"ean", "ean13", "ean8"}),
    "sku": frozenset({"sku", "stockkeepingunit", "itemnumber", "itemno", "itemid"}),
    "isbn": frozenset({"isbn", "isbn10", "isbn13"}),
}

#: The numeric codes whose value is normalized to bare digits.
_NUMERIC_IDS: frozenset[str] = frozenset({"upc", "gtin", "ean", "isbn"})


def normalize_label(label: str) -> str:
    """Collapse a header/label to a comparison key: lowercase, strip everything non-alphanumeric."""
    return re.sub(r"[^a-z0-9]", "", (label or "").lower())


def canonical_id_for_label(label: str) -> str | None:
    """The canonical identifier name a header/label denotes (``"mpn"``…), or ``None``.

    Matched on the normalized key so ``"Manufacturer Part #"``, ``"mpn"``, and ``"MPN:"`` all
    resolve to ``"mpn"``.
    """
    key = normalize_label(label)
    if not key:
        return None
    for canonical, spellings in _ALIASES.items():
        if key in spellings:
            return canonical
    return None


def normalize_id_value(canonical: str, value: str) -> str:
    """Normalize an identifier value for its kind (digits-only for numeric codes, else upper/trim).

    E.g. ``"012-345-678905"`` → ``"012345678905"`` for a UPC; ``"aw 3000"`` → ``"AW3000"`` for MPN.
    """
    raw = (value or "").strip()
    if canonical in _NUMERIC_IDS:
        return re.sub(r"[^0-9]", "", raw)
    return re.sub(r"\s+", "", raw).upper()


def detect_identifiers(pairs: dict[str, str]) -> dict[str, str]:
    """From a label→value mapping, return the normalized identifiers found (canonical-keyed).

    A blank value is ignored (a labelled-but-empty MPN cell is not an identifier). When two labels
    map to the same canonical id, the first non-blank wins — deterministic on insertion order.
    """
    found: dict[str, str] = {}
    for label, value in pairs.items():
        canonical = canonical_id_for_label(label)
        if canonical is None or canonical in found:
            continue
        normalized = normalize_id_value(canonical, value)
        if normalized:
            found[canonical] = normalized
    return found


__all__ = [
    "normalize_label",
    "canonical_id_for_label",
    "normalize_id_value",
    "detect_identifiers",
]
