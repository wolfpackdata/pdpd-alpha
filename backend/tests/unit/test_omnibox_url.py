"""Pure omnibox URL helpers + the context cap validator (spec 01 §3/§17, issue #32).

Postgres-free coverage of the normalization the resolve path depends on and the character-cap
validator both context setters share.
"""

from __future__ import annotations

import pytest

from pdpd.catalog.omnibox import normalize_url, url_host
from pdpd.stores.context import CONTEXT_CHAR_CAP, ContextTooLong, validate_context_text

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("https://shop.example.com/products/x", "shop.example.com/products/x"),
        ("http://shop.example.com/products/x", "shop.example.com/products/x"),  # scheme-insensitive
        ("https://shop.example.com/products/x/", "shop.example.com/products/x"),  # trailing slash
        ("https://SHOP.Example.com/products/x", "shop.example.com/products/x"),  # host lowercased
        ("https://shop.example.com/products/x?ref=1#frag", "shop.example.com/products/x"),  # q/frag
        ("shop.example.com/products/x", "shop.example.com/products/x"),  # scheme-less paste
    ],
)
def test_normalize_url_collapses_equivalent_spellings(raw, expected):
    assert normalize_url(raw) == expected


def test_url_host_extracts_lowercased_host():
    assert url_host("https://Shop.Example.com/products/x") == "shop.example.com"
    assert url_host("shop.example.com/x") == "shop.example.com"
    assert url_host("") == ""


def test_validate_context_text_accepts_up_to_cap():
    at_cap = "x" * CONTEXT_CHAR_CAP
    assert validate_context_text(at_cap) == at_cap
    assert validate_context_text("") == ""


def test_validate_context_text_rejects_over_cap():
    with pytest.raises(ContextTooLong) as exc:
        validate_context_text("x" * (CONTEXT_CHAR_CAP + 1))
    assert exc.value.length == CONTEXT_CHAR_CAP + 1
