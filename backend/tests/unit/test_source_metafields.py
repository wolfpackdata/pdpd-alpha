"""Metafield admission — discovery offers, the user designates, only the designated are read.

The heart of issue #97's acceptance, made a pure assertion on *what the binding path consumes*
(:func:`admit_metafields`), not on the UI:

* **Default is no metafields.** With no designation, a store full of discovered metafields admits
  **zero** — the counterfactual (admit everything discovered) would leak them.
* **Designated-only.** Mapping one address admits exactly that one; an undesignated discovered field
  is never admitted — the test a future "auto-read discovered fields" change fails.
* **The narrow gap fallback** admits a designated metafield the platform won't serve, from the
  mapping's ``manual_value`` — and only because it is designated.
"""

from __future__ import annotations

import uuid

import pytest

from pdpd.adapters.normalized import DiscoveredMetafield
from pdpd.db.models.catalog import FieldMapping
from pdpd.sources.metafields import (
    admit_metafields,
    designated_addresses,
    is_metafield_address,
)

pytestmark = pytest.mark.unit


_DISCOVERED = (
    DiscoveredMetafield(address="specs.material", name="material", type="text", description=None),
    DiscoveredMetafield(address="specs.warranty", name="warranty", type="number", description=None),
    DiscoveredMetafield(address="custom.long_desc", name="ld", type="text", description=None),
)


def _mapping(pdp_field: str, address: str, manual_value: str | None = None) -> FieldMapping:
    return FieldMapping(
        store_id=uuid.uuid4(),
        pdp_field=pdp_field,
        platform_address=address,
        manual_value=manual_value,
    )


def test_is_metafield_address_distinguishes_native_from_metafield() -> None:
    assert is_metafield_address("specs.material")  # Shopify/BigCommerce namespace.key
    assert is_metafield_address("_wholesale_price")  # WooCommerce protected meta
    assert not is_metafield_address("title")
    assert not is_metafield_address("descriptionHtml")


def test_no_designation_reads_zero_metafields() -> None:
    # THE acceptance: discovery is full, but with nothing designated the binding path reads none.
    admitted = admit_metafields(_DISCOVERED, mappings=[])
    assert admitted == ()


def test_native_mapping_designates_no_metafield() -> None:
    # Mapping a field to a *native* address does not designate any metafield — still zero.
    admitted = admit_metafields(_DISCOVERED, mappings=[_mapping("description", "descriptionHtml")])
    assert admitted == ()
    assert designated_addresses([_mapping("description", "descriptionHtml")]) == frozenset()


def test_only_the_designated_metafield_is_admitted() -> None:
    mappings = [_mapping("bullets", "specs.material")]
    admitted = admit_metafields(_DISCOVERED, mappings=mappings)
    addresses = {a.address for a in admitted}
    # Exactly the designated one — the two other discovered metafields are never admitted.
    assert addresses == {"specs.material"}
    assert "specs.warranty" not in addresses
    assert "custom.long_desc" not in addresses
    assert admitted[0].pdp_field == "bullets"
    assert admitted[0].via_fallback is False


def test_gap_fallback_admits_a_designated_unsurfaced_metafield_from_manual_value() -> None:
    # A designated metafield the platform did not surface (WooCommerce protected) is admitted from
    # the mapping's manual value — the narrow fallback, only because the address is designated.
    mappings = [_mapping("description", "_wholesale_note", manual_value="Trade pricing on request")]
    admitted = admit_metafields(_DISCOVERED, mappings=mappings)
    assert len(admitted) == 1
    assert admitted[0].address == "_wholesale_note"
    assert admitted[0].value == "Trade pricing on request"
    assert admitted[0].via_fallback is True


def test_gap_fallback_needs_a_manual_value() -> None:
    # Designated but unsurfaced and *no* manual value → nothing to read, so nothing admitted (not a
    # silent guess).
    mappings = [_mapping("description", "_wholesale_note", manual_value=None)]
    assert admit_metafields(_DISCOVERED, mappings=mappings) == ()
