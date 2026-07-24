"""The BigCommerce adapter's platform-specific behaviours (spec 04 §3, ADR 0001/0003/0007/0008).

The conformance suite (``tests/conformance/test_bigcommerce_conformance.py``) proves the *interface*
holds; this file pins the behaviours this adapter **advertises beyond** the interface — the F2
connection-proof ladder driven into each of its three states, the ADR 0003 cross-app metafield gap,
the per-platform ``resolve_rule`` resolver, the honesty of ``capabilities()``, the theme-CSS upload
fallback, and the §5 read-back that drives auto-revert. Every test states its counterfactual: revert
the behaviour and the named assertion fails.
"""

from __future__ import annotations

import json

import pytest

from pdpd.adapters.bigcommerce import MockBigCommerceAdapter, MockBigCommerceTransport
from pdpd.adapters.bigcommerce.fixtures.generate import (
    CROSS_APP_METAFIELD_ADDRESS,
    STORE_ACCOUNT_EMAIL,
)
from pdpd.adapters.normalized import (
    MappedFieldWrite,
    PdpField,
    PredicateKind,
    RateLimitModel,
    ReportWindow,
    RulePredicate,
)
from pdpd.adapters.registry import SUPPORTED_PLATFORMS, build_adapter
from pdpd.db.models.catalog import FieldMapping
from pdpd.sources.metafields import admit_metafields
from pdpd.stores.proof import ProofKind, connection_proof

pytestmark = pytest.mark.unit

_SAMPLE_PRODUCT_ID = "1000"
_CROSS_APP_PRODUCT_ID = "1001"


def _adapter(**knobs) -> MockBigCommerceAdapter:
    return MockBigCommerceAdapter(transport=MockBigCommerceTransport(**knobs))


# --- registry wiring -----------------------------------------------------------------------


def test_registry_builds_bigcommerce() -> None:
    assert "bigcommerce" in SUPPORTED_PLATFORMS
    adapter = build_adapter("bigcommerce")
    assert isinstance(adapter, MockBigCommerceAdapter)
    assert adapter.capabilities().platform == "bigcommerce"


# --- capabilities honesty (spec 04 §3, D-024) ---------------------------------------------


def test_capabilities_declare_bigcommerce_honestly() -> None:
    caps = _adapter().capabilities()
    assert caps.platform == "bigcommerce"
    assert caps.api_version == "v3"
    assert caps.media_append_only is True
    assert caps.rate_limit_model is RateLimitModel.CALLS_PER_SECOND
    # The native addresses are DECLARED, not inferred: none of them carries a dot, so a
    # "contains a dot ⇒ metafield" heuristic would be wrong the other direction here.
    assert "description" in caps.native_addresses and "name" in caps.native_addresses
    # Never a theme-write scope, on any platform (hard constraint 3). BigCommerce's is
    # ``store_themes_manage`` — it must never appear.
    assert all("theme" not in s.lower() for s in caps.write_scopes)
    assert "store_themes_manage" not in caps.write_scopes


def test_collection_membership_is_surfaced_but_static() -> None:
    """BigCommerce surfaces membership through its categories, but statically — no dynamic set.

    Counterfactual: BigCommerce categories are per-product assignments; only Shopify has
    server-side dynamic (smart) collections (ADR 0003). If ``dynamic_collection_membership`` flipped
    True here, a caller would trust BigCommerce to keep membership fresh from a rule it does not
    maintain. And a product's categories map to the normalized ``collections`` — flipping
    ``surfaces_collection_membership`` False would make the collection dimension unreachable on
    BigCommerce, the pre-#80 regression this pins against.
    """
    adapter = _adapter()
    caps = adapter.capabilities()
    assert caps.surfaces_collection_membership is True
    assert caps.dynamic_collection_membership is False
    # The sample product's category is surfaced as its (normalized) collection membership.
    product = adapter.read_product(_SAMPLE_PRODUCT_ID)
    assert product.collections == (product.product_type,)
    assert product.collections != ()


def test_default_reporting_is_honestly_thinner_than_shopify() -> None:
    # Counterfactual: BigCommerce declares NO native best-seller proof query by default (spec 04
    # §3), unlike Shopify. If this flipped True the connection proof would claim the revenue rung it
    # can't actually serve — the F2 dishonesty the whole ladder exists to prevent.
    caps = _adapter().capabilities()
    assert caps.supports_proof_query is False


# --- the F2 connection-proof ladder, driven into each state (spec 01 §1, summary 06 F2) ----


def test_proof_ladder_default_degrades_to_units() -> None:
    # The honest default: no native proof query → the proof degrades to the units best-seller,
    # not the revenue one. This is the platform-2 half of the F2 story.
    proof = connection_proof(_adapter())
    assert proof.kind is ProofKind.UNITS_BEST_SELLER
    assert proof.available is True
    assert proof.units is not None
    # Revenue is not declared by default, so the units rung carries no revenue figure — the honest
    # thinner shape (had revenue been declared but the proof query absent, it would still be units).
    assert proof.revenue is None


def test_proof_ladder_reaches_revenue_when_proof_query_supported() -> None:
    # Drive the fixture into the top rung: a richer store that declares revenue AND the native proof
    # query. Counterfactual: the default (no revenue, no proof query) stays on the units rung above.
    proof = connection_proof(
        _adapter(report_kpis=frozenset({"revenue", "units"}), supports_proof_query=True)
    )
    assert proof.kind is ProofKind.REVENUE_BEST_SELLER
    assert proof.revenue is not None
    assert proof.window is ReportWindow.DAYS_90


def test_proof_ladder_falls_to_catalog_signal_when_reporting_is_too_thin() -> None:
    # Drive the fixture into the bottom rung: no revenue proof, no units KPI at all → the catalog
    # signal ("we can see your catalog"), which still proceeds (a trust moment, not a gate).
    proof = connection_proof(_adapter(report_kpis=frozenset()))
    assert proof.kind is ProofKind.CATALOG_SIGNAL
    assert proof.available is True
    assert proof.catalog_count and proof.catalog_count > 0
    assert proof.units is None and proof.revenue is None


def test_all_three_ladder_states_are_reachable_from_one_fixture() -> None:
    # The single assertion the issue asks for: one fixture, drivable into all three states.
    kinds = {
        connection_proof(_adapter(report_kpis=frozenset())).kind,
        connection_proof(_adapter()).kind,
        connection_proof(
            _adapter(report_kpis=frozenset({"revenue", "units"}), supports_proof_query=True)
        ).kind,
    }
    assert kinds == {
        ProofKind.CATALOG_SIGNAL,
        ProofKind.UNITS_BEST_SELLER,
        ProofKind.REVENUE_BEST_SELLER,
    }


# --- ADR 0003: the cross-app metafield gap on platform 2 -----------------------------------


def test_cross_app_metafield_is_hidden_from_discovery() -> None:
    # BigCommerce hides another app's app_only metafield from us. Discovery must never surface it —
    # the no-metafields-by-default posture (ADR 0003) can't leak a field the platform won't even
    # let us read. Counterfactual: drop the permission_set filter in the transport and this address
    # appears in the discovered set.
    product = _adapter().read_product(_CROSS_APP_PRODUCT_ID)
    discovered = {mf.address for mf in product.discovered_metafields}
    assert CROSS_APP_METAFIELD_ADDRESS not in discovered
    # ...but the readable ones ARE offered (custom fields + our own metafields).
    assert any(a.startswith("custom_fields.") for a in discovered)
    assert "custom.long_description" in discovered


def test_designated_cross_app_field_takes_the_manual_fallback() -> None:
    # The gap only matters for a field the user DESIGNATED. A field-mapping to the cross-app address
    # with a manual_value is admitted via the narrow fallback — and ONLY because it is designated.
    adapter = _adapter()
    caps = adapter.capabilities()
    product = adapter.read_product(_CROSS_APP_PRODUCT_ID)

    designated = FieldMapping(
        pdp_field=PdpField.SEO_DESCRIPTION.value,
        platform_address=CROSS_APP_METAFIELD_ADDRESS,
        manual_value="95 Nm",
    )
    admitted = admit_metafields(
        product.discovered_metafields,
        [designated],
        native_addresses=caps.native_addresses,
    )
    fallback = [a for a in admitted if a.address == CROSS_APP_METAFIELD_ADDRESS]
    assert len(fallback) == 1
    assert fallback[0].via_fallback is True
    assert fallback[0].value == "95 Nm"

    # Counterfactual: with NO designation, the same undiscovered address is admitted by nobody.
    assert (
        admit_metafields(product.discovered_metafields, [], native_addresses=caps.native_addresses)
        == ()
    )


# --- the per-platform resolve_rule resolver (ADR 0003 decision 1) ---------------------------


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        (PredicateKind.BRAND, "Bosch"),
        (PredicateKind.PRODUCT_TYPE, "Brake Pads"),
        (PredicateKind.TAG, "brakes"),
        (PredicateKind.TITLE_CONTAINS, "Bosch"),
        (PredicateKind.URL_CONTAINS, "bosch"),
        (PredicateKind.IDENTIFIER, "BC-000-0"),
    ],
)
def test_resolve_rule_matches_every_predicate_kind(kind: PredicateKind, value: str) -> None:
    adapter = _adapter()
    resolution = adapter.resolve_rule(RulePredicate(kind=kind, value=value))
    assert resolution.matched_product_ids, f"{kind} should match at least one product"
    # Every matched id is a real product this adapter can read.
    first = resolution.matched_product_ids[0]
    assert adapter.read_product(first).platform_product_id == first


def test_resolve_rule_is_re_query_not_snapshot() -> None:
    # ADR 0003: membership is a query, re-evaluated as the catalog grows. A product added after the
    # first resolution is picked up on the next one — the auto-inherit seam.
    adapter = _adapter()
    predicate = RulePredicate(kind=PredicateKind.BRAND, value="Bosch")
    before = set(adapter.resolve_rule(predicate).matched_product_ids)
    adapter.transport.add_product("9100", brand_name="Bosch", category_name="Brake Pads")
    after = set(adapter.resolve_rule(predicate).matched_product_ids)
    assert "9100" in after and "9100" not in before


# --- theme CSS: read-only, with the upload fallback signal (spec 04 §1) --------------------


def test_theme_css_reads_when_served_and_signals_fallback_otherwise() -> None:
    served = _adapter().read_theme_css()
    assert served.available is True and served.stylesheets
    # A store whose storefront won't serve CSS → available False, the signal to take the upload
    # fallback (there is NO theme-write path anywhere — hard constraint 3).
    unserved = _adapter(serves_theme_css=False).read_theme_css()
    assert unserved.available is False and unserved.stylesheets == ()
    assert _adapter(serves_theme_css=False).capabilities().supports_theme_css_read is False


# --- §5 write-back: read-back detects a mangled publish (drives auto-revert) ----------------


def test_write_lands_and_read_back_sees_it_then_a_mangle_breaks_read_back() -> None:
    # The honest write: what write_fields stores round-trips onto the public page (read-back ok).
    adapter = _adapter()
    marker = "DISTINCTIVE-BC-TAIL-MARKER"
    body = f"<p>Intro that stays.</p><ul><li>{marker} preserved in the rewrite</li></ul>"
    url = adapter.read_product(_SAMPLE_PRODUCT_ID).identifiers.url
    adapter.write_fields(
        _SAMPLE_PRODUCT_ID,
        (MappedFieldWrite(field=PdpField.DESCRIPTION, platform_address="description", value=body),),
    )
    assert marker in adapter.read_public_page(url).html  # the write is on the rendered page

    # The mangle knob models the platform silently altering a written page — the distinctive tail
    # vanishes on read-back, which is exactly what §5's read-back + auto-revert is for.
    mangling = _adapter(mangle=True)
    mangling.write_fields(
        _SAMPLE_PRODUCT_ID,
        (MappedFieldWrite(field=PdpField.DESCRIPTION, platform_address="description", value=body),),
    )
    assert marker not in mangling.read_public_page(url).html


# --- webhooks carry the BigCommerce mock's own signature ------------------------------------


def test_webhook_signature_is_platform_specific() -> None:
    adapter = _adapter()
    channel = adapter.webhooks()
    payload = json.dumps({"topic": "product.update", "product_id": _SAMPLE_PRODUCT_ID}).encode()
    signature = adapter.transport.sign(payload)
    assert channel.verify(payload, signature) is True
    event = channel.handle(payload, signature)
    assert event.platform_product_id == _SAMPLE_PRODUCT_ID


def test_identity_check_rejects_a_stranger() -> None:
    from pdpd.adapters.errors import IdentityCheckFailed
    from pdpd.adapters.normalized import ConnectionScope, OAuthGrant

    adapter = _adapter()
    # The real store account passes.
    grant = adapter.connect_read(
        OAuthGrant(
            scope=ConnectionScope.READ,
            consenting_email=STORE_ACCOUNT_EMAIL,
            granted_scopes=("store_v2_products_read_only",),
        )
    )
    assert grant.identity_email == STORE_ACCOUNT_EMAIL
    with pytest.raises(IdentityCheckFailed):
        adapter.connect_read(
            OAuthGrant(scope=ConnectionScope.READ, consenting_email="stranger@nowhere.invalid")
        )
