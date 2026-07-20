"""Fast, Postgres-free coverage of the field-mapping service's pure logic (spec 03 §2)."""

from __future__ import annotations

import pytest

from pdpd.adapters.normalized import WRITABLE_FIELDS, PdpField
from pdpd.adapters.shopify.adapter import MockShopifyAdapter
from pdpd.stores import mapping as m

pytestmark = pytest.mark.unit


def test_slot_catalog_matches_the_pdp_field_enum():
    # The picker's slots are exactly the pdp_field enum — no more, no less.
    assert m.VALID_FIELDS == {f.value for f in PdpField}
    assert {s.key for s in m.FIELD_SLOTS} == m.VALID_FIELDS


def test_title_is_the_only_required_slot_and_is_not_writable():
    required = [s for s in m.FIELD_SLOTS if s.required]
    assert [s.key for s in required] == [PdpField.TITLE_READONLY.value]
    assert m.REQUIRED_FIELD == PdpField.TITLE_READONLY.value
    title = m.slot_for(PdpField.TITLE_READONLY.value)
    assert title.writable is False  # read-only by construction — never a write target


def test_writable_slots_are_exactly_the_writable_set():
    writable = {s.key for s in m.FIELD_SLOTS if s.writable}
    assert writable == {f.value for f in WRITABLE_FIELDS}
    # ...and the title is not among them.
    assert PdpField.TITLE_READONLY.value not in writable


def test_slot_for_rejects_an_unknown_field():
    with pytest.raises(m.UnknownFieldError):
        m.slot_for("not_a_field")


def test_discovery_offers_metafields_and_creates_nothing():
    # discover_candidates takes only an adapter — it never touches the DB, so it cannot map.
    candidates = m.discover_candidates(MockShopifyAdapter())
    addresses = {c.address for c in candidates}
    assert "specs.material" in addresses
    assert "custom.long_description" in addresses
    assert all(c.source == "metafield" for c in candidates)
    # No duplicate addresses.
    assert len(addresses) == len(candidates)


class _EmptyCatalogAdapter(MockShopifyAdapter):
    def _list_catalog(self, cursor):  # noqa: D401 - a thin store with no products
        from pdpd.adapters.normalized import CatalogPage

        return CatalogPage(items=(), next_cursor=None)


def test_discovery_on_an_empty_catalog_is_empty_not_an_error():
    assert m.discover_candidates(_EmptyCatalogAdapter()) == []
