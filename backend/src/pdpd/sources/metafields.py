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

**Metafield-ness is declared by the adapter, never guessed from the address's shape.** Every entry
point here takes the platform's ``native_addresses``
(:attr:`~pdpd.adapters.normalized.Capabilities.native_addresses`) as a *required* argument, because
a shape heuristic is provably wrong: Shopify's ``seo.title`` and ``seo.description`` are dotted
**native** fields, so "contains a dot ⇒ metafield" would report a store that mapped only native
fields as having designated a metafield, and would admit a metafield sitting at a native address
with **zero** designation. The set is required (not defaulted) so a caller cannot silently fall back
to the broken heuristic.

:func:`bindable_target_fields` is where this gate becomes load-bearing for binding: it is the set of
pdpd fields :func:`pdpd.sources.binding.propose_bindings` is allowed to target, and a metafield-
addressed field only enters it by way of :func:`admit_metafields`. It is also where "never the
title" holds at the *reporting* layer: the set is intersected with
:data:`~pdpd.adapters.normalized.WRITABLE_FIELDS`, so ``title_readonly`` — the mapping onboarding
requires, at a native address — is never reported as bindable nor named to the model.

Nothing here renders to a merchant (D-023): addresses and machine codes cross the boundary.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from pdpd.adapters.normalized import WRITABLE_FIELDS, DiscoveredMetafield
from pdpd.db.models.catalog import FieldMapping


def is_metafield_address(address: str, *, native_addresses: frozenset[str]) -> bool:
    """Whether ``address`` is a metafield/custom-field handle rather than a native platform field.

    ``native_addresses`` is the platform's own declaration
    (:attr:`~pdpd.adapters.normalized.Capabilities.native_addresses`) — the authority. An address in
    that set is native, full stop; anything else is treated as a metafield/custom field. The shape
    of the address (a dot, a leading underscore) is **not** consulted, because dotted native
    addresses exist (Shopify ``seo.description``) and a shape heuristic mislabels them.
    """
    return address not in native_addresses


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


def designated_addresses(
    mappings: Iterable[FieldMapping], *, native_addresses: frozenset[str]
) -> frozenset[str]:
    """The set of metafield addresses the user has designated (mapped). Default: empty.

    A field-mapping to a *native* field designates no metafield — including a **dotted** native
    field like ``seo.description``. With no mappings this is empty, which is exactly the
    no-metafields-by-default posture.
    """
    return frozenset(
        m.platform_address
        for m in mappings
        if is_metafield_address(m.platform_address, native_addresses=native_addresses)
    )


def admit_metafields(
    discovered: Sequence[DiscoveredMetafield],
    mappings: Sequence[FieldMapping],
    *,
    native_addresses: frozenset[str],
) -> tuple[AdmittedMetafield, ...]:
    """The metafields the binding/comparison path may read — **only the user-designated ones**.

    This is the function the acceptance asserts on: it is *what the binding actually consumes*, not
    the picker (:func:`bindable_target_fields` is the consumer, on the proposal path). Two admission
    paths, both keyed on an explicit designation:

    1. **Discovered + designated** — a metafield the platform surfaced *and* the user mapped.
    2. **Designated + platform-gapped** — a metafield the user mapped that discovery did *not*
       surface (a WooCommerce ``_``-protected / BigCommerce cross-app field), admitted from the
       mapping's ``manual_value`` (the narrow fallback), only because it is designated.

    An undesignated discovered metafield is admitted by neither path — it is never read. A metafield
    sitting at an address the platform declares **native** is not a metafield at all here, so it is
    never admitted and never fires the fallback. Ordering is deterministic (discovered order first,
    then gapped-designated in mapping order) so callers and tests see a stable set.
    """
    designated = designated_addresses(mappings, native_addresses=native_addresses)
    # A metafield may be designated for more than one aspect only in theory (field_mapping is
    # one-row-per-field); map address -> the pdp_field that designated it, first designation wins.
    aspect_by_address: dict[str, str] = {}
    for m in mappings:
        if is_metafield_address(m.platform_address, native_addresses=native_addresses):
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
            is_metafield_address(addr, native_addresses=native_addresses)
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


def bindable_target_fields(
    mappings: Sequence[FieldMapping],
    admitted: Sequence[AdmittedMetafield],
    *,
    native_addresses: frozenset[str],
) -> frozenset[str]:
    """The pdpd fields binding may propose a target for — the admission gate's *consumer*.

    A mapped field is bindable when **both** hold:

    * it is a :data:`~pdpd.adapters.normalized.WRITABLE_FIELDS` field. ``title_readonly`` is
      excluded here, at the layer that *reports* and *prompts*, not only at the layer that writes:
      it is the one mapping onboarding **requires** (:data:`pdpd.stores.mapping.REQUIRED_FIELD`)
      and its address is native, so without this filter every onboarded store would report the
      title as bindable and offer it to the model as an allowed target. pdpd never writes the title
      (hard constraint 2), so it is never a binding target, and never named as one.
    * its ``platform_address`` is either a **native** platform field (nothing to admit — no
      metafield is read), or a metafield address that :func:`admit_metafields` **admitted**, i.e.
      the user designated it *and* it is actually readable (the platform surfaced it, or the
      mapping carries a ``manual_value``).

    A mapped field pointing at an **undesignated or unreadable** metafield is therefore not
    proposable — pdpd never proposes relating a source fact into a metafield it may not read. With
    no designation at all, the bindable set is exactly the *writable* natively-addressed mappings,
    and the number of metafields consumed is **zero** however many the store discovered.
    """
    writable = {f.value for f in WRITABLE_FIELDS}
    admitted_addresses = {a.address for a in admitted}
    return frozenset(
        m.pdp_field
        for m in mappings
        if m.pdp_field in writable
        and (
            not is_metafield_address(m.platform_address, native_addresses=native_addresses)
            or m.platform_address in admitted_addresses
        )
    )


__all__ = [
    "AdmittedMetafield",
    "is_metafield_address",
    "designated_addresses",
    "admit_metafields",
    "bindable_target_fields",
]
