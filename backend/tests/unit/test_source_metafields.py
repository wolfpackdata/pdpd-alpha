"""Metafield admission — discovery offers, the user designates, only the designated are read.

The heart of issue #97's acceptance, made a pure assertion on *what the binding path consumes*
(:func:`admit_metafields` and its consumer :func:`bindable_target_fields`), not on the UI:

* **Default is no metafields.** With no designation, a store full of discovered metafields admits
  **zero** — the counterfactual (admit everything discovered) would leak them.
* **Designated-only.** Mapping one address admits exactly that one; an undesignated discovered field
  is never admitted — the test a future "auto-read discovered fields" change fails.
* **The narrow gap fallback** admits a designated metafield the platform won't serve, from the
  mapping's ``manual_value`` — and only because it is designated.
* **Metafield-ness is the platform's declaration, not the address's shape.** A dotted *native*
  address (Shopify ``seo.description``) is native; the shape heuristic that called it a metafield
  both mis-reported native-only stores and admitted an undesignated metafield sitting there.
* **Never the title, at the reporting layer too.** ``title_readonly`` is the mapping onboarding
  *requires*, at a native address — so the bindable set is intersected with ``WRITABLE_FIELDS``, or
  every onboarded store would report the title as bindable and name it to the model.
"""

from __future__ import annotations

import uuid

import pytest

from pdpd.adapters.normalized import DiscoveredMetafield
from pdpd.adapters.shopify.transport import NATIVE_ADDRESSES
from pdpd.db.models.catalog import FieldMapping
from pdpd.sources.metafields import (
    admit_metafields,
    bindable_target_fields,
    designated_addresses,
    is_metafield_address,
)

pytestmark = pytest.mark.unit

#: The real Shopify declaration — deliberately not a hand-written set, so this suite is exercised
#: against the addresses the adapter actually treats as native (``seo.description`` included).
_NATIVE = NATIVE_ADDRESSES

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
    assert is_metafield_address("specs.material", native_addresses=_NATIVE)
    assert is_metafield_address("_wholesale_price", native_addresses=_NATIVE)
    assert not is_metafield_address("title", native_addresses=_NATIVE)
    assert not is_metafield_address("descriptionHtml", native_addresses=_NATIVE)


def test_a_dotted_native_address_is_not_a_metafield() -> None:
    # `seo.description` / `seo.title` are dotted *native* Shopify fields (the adapter says so, and
    # tests/component/test_publish_pipeline.py maps and writes them). A "contains a dot" classifier
    # calls them metafields — the regression this asserts against.
    assert "seo.description" in _NATIVE and "seo.title" in _NATIVE
    assert not is_metafield_address("seo.description", native_addresses=_NATIVE)
    assert not is_metafield_address("seo.title", native_addresses=_NATIVE)


def test_a_native_only_store_designates_nothing_even_with_dotted_addresses() -> None:
    mappings = [
        _mapping("seo_description", "seo.description"),
        _mapping("description", "descriptionHtml"),
        _mapping("title_readonly", "title"),
    ]
    assert designated_addresses(mappings, native_addresses=_NATIVE) == frozenset()
    assert admit_metafields(_DISCOVERED, mappings, native_addresses=_NATIVE) == ()
    # ...and the title, native-addressed and mapped, is *not* a bindable target (see below).
    assert bindable_target_fields(mappings, (), native_addresses=_NATIVE) == frozenset(
        {"seo_description", "description"}
    )


def test_a_metafield_at_a_native_looking_address_is_never_admitted_undesignated() -> None:
    # A store metafield whose namespace/key happen to render as `seo.description` is discoverable,
    # but the store designated only native fields — it must be admitted zero times.
    discovered = (
        DiscoveredMetafield(address="seo.description", name="seo", type="text", description=None),
        *_DISCOVERED,
    )
    mappings = [_mapping("seo_description", "seo.description")]
    admitted = admit_metafields(discovered, mappings, native_addresses=_NATIVE)
    assert admitted == ()


def test_the_gap_fallback_does_not_fire_on_a_native_mapping() -> None:
    # A native mapping with a manual value is not a designated metafield, so the narrow fallback
    # must not admit it.
    mappings = [_mapping("seo_description", "seo.description", manual_value="typed by the user")]
    assert admit_metafields((), mappings, native_addresses=_NATIVE) == ()


def test_no_designation_reads_zero_metafields() -> None:
    # THE acceptance: discovery is full, but with nothing designated the binding path reads none.
    admitted = admit_metafields(_DISCOVERED, mappings=[], native_addresses=_NATIVE)
    assert admitted == ()


def test_native_mapping_designates_no_metafield() -> None:
    # Mapping a field to a *native* address does not designate any metafield — still zero.
    mappings = [_mapping("description", "descriptionHtml")]
    assert admit_metafields(_DISCOVERED, mappings=mappings, native_addresses=_NATIVE) == ()
    assert designated_addresses(mappings, native_addresses=_NATIVE) == frozenset()


def test_only_the_designated_metafield_is_admitted() -> None:
    mappings = [_mapping("bullets", "specs.material")]
    admitted = admit_metafields(_DISCOVERED, mappings=mappings, native_addresses=_NATIVE)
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
    admitted = admit_metafields(_DISCOVERED, mappings=mappings, native_addresses=_NATIVE)
    assert len(admitted) == 1
    assert admitted[0].address == "_wholesale_note"
    assert admitted[0].value == "Trade pricing on request"
    assert admitted[0].via_fallback is True


def test_gap_fallback_needs_a_manual_value() -> None:
    # Designated but unsurfaced and *no* manual value → nothing to read, so nothing admitted (not a
    # silent guess).
    mappings = [_mapping("description", "_wholesale_note", manual_value=None)]
    assert admit_metafields(_DISCOVERED, mappings=mappings, native_addresses=_NATIVE) == ()


# --- the consumer: which fields binding may target -------------------------------------------
def test_native_mappings_are_bindable_without_reading_any_metafield() -> None:
    mappings = [
        _mapping("description", "descriptionHtml"),
        _mapping("seo_description", "seo.title"),
    ]
    admitted = admit_metafields(_DISCOVERED, mappings, native_addresses=_NATIVE)
    assert admitted == ()
    assert bindable_target_fields(mappings, admitted, native_addresses=_NATIVE) == frozenset(
        {"description", "seo_description"}
    )


def test_a_designated_and_admitted_metafield_target_becomes_bindable() -> None:
    mappings = [_mapping("bullets", "specs.material")]
    admitted = admit_metafields(_DISCOVERED, mappings, native_addresses=_NATIVE)
    assert {a.address for a in admitted} == {"specs.material"}
    assert bindable_target_fields(mappings, admitted, native_addresses=_NATIVE) == frozenset(
        {"bullets"}
    )


def test_a_metafield_target_that_admission_refused_is_not_bindable() -> None:
    # Designated but neither surfaced by the platform nor backed by a manual value → nothing to
    # read, so binding may not propose it. This is the admission gate acting as a *consumer*: drop
    # the gate and `bullets` becomes proposable against a metafield pdpd cannot read.
    mappings = [_mapping("bullets", "specs.unserved")]
    admitted = admit_metafields(_DISCOVERED, mappings, native_addresses=_NATIVE)
    assert admitted == ()
    assert bindable_target_fields(mappings, admitted, native_addresses=_NATIVE) == frozenset()


def test_the_read_only_title_is_never_a_bindable_target() -> None:
    """Hard constraint 2 at the layer that *reports* and *prompts*, not only the layer that writes.

    ``title_readonly`` is the one mapping onboarding requires
    (:data:`pdpd.stores.mapping.REQUIRED_FIELD`) and ``title`` is a **native** address, so without
    the writable intersection every onboarded store reported the title as a bindable target — and
    the proposal path passed that same set to the model as ``allowed_fields``.
    """
    from pdpd.stores.mapping import REQUIRED_FIELD

    assert REQUIRED_FIELD == "title_readonly"
    assert not is_metafield_address("title", native_addresses=_NATIVE)

    mappings = [
        _mapping("title_readonly", "title"),
        _mapping("description", "descriptionHtml"),
        _mapping("bullets", "specs.material"),
    ]
    admitted = admit_metafields(_DISCOVERED, mappings, native_addresses=_NATIVE)
    bindable = bindable_target_fields(mappings, admitted, native_addresses=_NATIVE)
    assert "title_readonly" not in bindable
    assert bindable == frozenset({"description", "bullets"})


def test_only_writable_fields_are_bindable_even_at_admitted_metafield_addresses() -> None:
    # The same exclusion holds on the metafield path: a designated, admitted metafield mapped to
    # the read-only title is still not a binding target.
    mappings = [_mapping("title_readonly", "specs.material")]
    admitted = admit_metafields(_DISCOVERED, mappings, native_addresses=_NATIVE)
    assert {a.address for a in admitted} == {"specs.material"}  # admission itself is unchanged
    assert bindable_target_fields(mappings, admitted, native_addresses=_NATIVE) == frozenset()
