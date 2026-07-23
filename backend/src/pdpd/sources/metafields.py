"""Metafield admission — discovery *offers*, the user *designates*, only the designated are read.

ADR 0003 decision 2 / issue #97. The **default is no metafields.** pdpd may *discover* a store's
metafields to populate the mapping picker (:func:`pdpd.stores.mapping.discover_candidates`), but the
comparison/binding path **reads and uses only what the user designated** — and a designation *is* a
:class:`~pdpd.db.models.catalog.FieldMapping` row whose ``platform_address`` is a metafield address
(the same explicit-mapping, no-defaults mechanism the core write targets use — never a default,
never the title).

This module is the single gate the binding path consults to answer *"which of a product's metafields
may I read into the comparison?"* Its answer is the **admission**:

* A discovered metafield is admitted **iff** some field-mapping designates its address. An
  undesignated discovered metafield is **never** admitted — that is the no-metafields-by-default
  guarantee, made structural: a caller iterating the admitted set can never see, read, or compare a
  metafield the user did not designate.
* A **designated** metafield that a platform will not serve through discovery — WooCommerce
  ``_``-protected meta, BigCommerce other-apps' private metafields — is admitted through a narrow
  **manual/whitelist fallback**: the field-mapping's ``manual_value``. The fallback fires **only for
  a designated address** (a mapping the user actually created), so it can never widen what pdpd
  reads beyond the explicit designations.

Nothing here renders to a merchant (D-023): addresses and machine codes cross the boundary.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from pdpd.adapters.normalized import DiscoveredMetafield
from pdpd.db.models.catalog import FieldMapping


def is_metafield_address(address: str) -> bool:
    """Whether ``address`` looks like a metafield/custom-field handle rather than a native field.

    A native field is a bare platform token (``title``, ``descriptionHtml``, ``body_html``). A
    metafield carries a namespace: ``namespace.key`` (Shopify / BigCommerce) or a WooCommerce
    ``_``-protected meta key (``_wholesale_price``). This is used only for the *gap-fallback* path,
    where a designated address is not present in discovery and must be recognized as a metafield
    before its manual value is admitted; the primary admission path matches discovered addresses
    exactly and needs no classifier.
    """
    return "." in address or address.startswith("_")


@dataclass(frozen=True)
class AdmittedMetafield:
    """One metafield the binding path is permitted to read (issue #97).

    ``via_fallback`` marks the manual/whitelist path taken for a designated-but-platform-gapped
    field; ``pdp_field`` is the aspect the designation informs (which mapping designated it).
    ``value`` is populated only on the fallback path (from the mapping's ``manual_value``) — the
    normal path admits the address for reading without asserting a value here.
    """

    address: str
    pdp_field: str
    value: str | None = None
    via_fallback: bool = False


def designated_addresses(mappings: Iterable[FieldMapping]) -> frozenset[str]:
    """The set of metafield addresses the user has designated (mapped). Default: empty.

    A field-mapping to a *native* field (``title``, ``descriptionHtml``) designates no metafield —
    only mappings whose address is metafield-shaped count. With no mappings, this is empty, which is
    exactly the no-metafields-by-default posture.
    """
    return frozenset(
        m.platform_address for m in mappings if is_metafield_address(m.platform_address)
    )


def admit_metafields(
    discovered: Sequence[DiscoveredMetafield],
    mappings: Sequence[FieldMapping],
) -> tuple[AdmittedMetafield, ...]:
    """The metafields the binding/comparison path may read — **only the user-designated ones**.

    This is the function the acceptance asserts on: it is *what the binding actually consumes*, not
    the picker. Two admission paths, both keyed on an explicit designation:

    1. **Discovered + designated** — a metafield the platform surfaced *and* the user mapped.
    2. **Designated + platform-gapped** — a metafield the user mapped that discovery did *not*
       surface (a WooCommerce ``_``-protected / BigCommerce cross-app field), admitted from the
       mapping's ``manual_value`` (the narrow fallback), only because it is designated.

    An undesignated discovered metafield is admitted by neither path — it is never read. Ordering is
    deterministic (discovered order first, then gapped-designated in mapping order) so callers and
    tests see a stable set.
    """
    designated = designated_addresses(mappings)
    # A metafield may be designated for more than one aspect only in theory (field_mapping is
    # one-row-per-field); map address -> the pdp_field that designated it, first designation wins.
    aspect_by_address: dict[str, str] = {}
    for m in mappings:
        if is_metafield_address(m.platform_address):
            aspect_by_address.setdefault(m.platform_address, m.pdp_field)

    admitted: list[AdmittedMetafield] = []
    surfaced: set[str] = set()
    # Path 1: discovered metafields the user designated.
    for d in discovered:
        surfaced.add(d.address)
        if d.address in designated:
            admitted.append(
                AdmittedMetafield(address=d.address, pdp_field=aspect_by_address[d.address])
            )

    # Path 2: designated metafields the platform did not surface — the narrow manual fallback.
    for m in mappings:
        addr = m.platform_address
        if (
            is_metafield_address(addr)
            and addr not in surfaced
            and m.manual_value is not None
            and m.manual_value.strip()
        ):
            admitted.append(
                AdmittedMetafield(
                    address=addr,
                    pdp_field=m.pdp_field,
                    value=m.manual_value,
                    via_fallback=True,
                )
            )
    return tuple(admitted)


__all__ = [
    "AdmittedMetafield",
    "is_metafield_address",
    "designated_addresses",
    "admit_metafields",
]
