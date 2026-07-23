"""The connection-proof F2 ladder (spec 01 §1, summary 06 F2).

Driven by fake adapters declaring different ``capabilities()`` — the proof degrades on the
declared capability, never on the platform name. The proof is a trust moment, not a gate, so
every failure path degrades rather than raises.
"""

from __future__ import annotations

import pytest

from pdpd.adapters.errors import CapabilityNotSupported
from pdpd.adapters.normalized import (
    Capabilities,
    CatalogItem,
    CatalogPage,
    Money,
    RateLimitModel,
    ReportResult,
    ReportRow,
    ReportWindow,
)
from pdpd.stores.proof import ProofKind, connection_proof

pytestmark = pytest.mark.unit


def _item(sku: str, title: str) -> CatalogItem:
    return CatalogItem(
        platform_product_id=f"prod-{sku}",
        platform_variant_id=f"var-{sku}",
        sku=sku,
        upc=None,
        parent_id=f"prod-{sku}",
        title=title,
        url=f"https://store.example/{sku}",
    )


class _FakeAdapter:
    """A duck-typed adapter exposing only what the proof service consults."""

    def __init__(
        self,
        *,
        items: list[CatalogItem],
        rows: list[ReportRow] | None,
        supports_proof_query: bool,
        kpi_set: frozenset[str],
        raise_reports: bool = False,
        raise_catalog: bool = False,
    ) -> None:
        self._items = items
        self._rows = rows
        self._supports_proof_query = supports_proof_query
        self._kpi_set = kpi_set
        self._raise_reports = raise_reports
        self._raise_catalog = raise_catalog
        self.reports_calls = 0

    def list_catalog(self, cursor: str | None) -> CatalogPage:
        if self._raise_catalog:
            raise CapabilityNotSupported("catalog read down")
        return CatalogPage(items=tuple(self._items), next_cursor=None)

    def read_reports(self, skus: tuple[str, ...], window: ReportWindow) -> ReportResult:
        self.reports_calls += 1
        if self._raise_reports:
            raise CapabilityNotSupported("no report query")
        rows = tuple(r for r in (self._rows or ()) if r.sku in skus)
        return ReportResult(window=window, rows=rows, supplied_kpis=self._kpi_set)

    def capabilities(self) -> Capabilities:
        return Capabilities(
            platform="fake",
            api_version="v1",
            kpi_set=self._kpi_set,
            metafield_semantics="none",
            native_addresses=frozenset(),
            rate_limit_model=RateLimitModel.UNKNOWN,
            supports_proof_query=self._supports_proof_query,
            supports_theme_css_read=False,
            write_scopes=(),
            media_append_only=True,
        )


def _money(amount: str) -> Money:
    return Money(amount=amount, currency_code="USD")


def test_revenue_best_seller_is_the_top_rung() -> None:
    items = [_item("A", "Alpha"), _item("B", "Bravo"), _item("C", "Charlie")]
    rows = [
        ReportRow(sku="A", revenue=_money("100.00"), units=5, traffic=None, conversion_rate=None),
        ReportRow(sku="B", revenue=_money("900.00"), units=2, traffic=None, conversion_rate=None),
        ReportRow(sku="C", revenue=_money("300.00"), units=9, traffic=None, conversion_rate=None),
    ]
    adapter = _FakeAdapter(
        items=items,
        rows=rows,
        supports_proof_query=True,
        kpi_set=frozenset({"revenue", "units"}),
    )
    proof = connection_proof(adapter)
    assert proof.kind is ProofKind.REVENUE_BEST_SELLER
    assert proof.available is True
    assert proof.sku == "B"  # highest revenue, not highest units
    assert proof.product_title == "Bravo"
    assert proof.window is ReportWindow.DAYS_90
    assert proof.revenue is not None and proof.revenue.amount == "900.00"


def test_degrades_to_units_when_proof_query_unsupported() -> None:
    items = [_item("A", "Alpha"), _item("B", "Bravo")]
    rows = [
        ReportRow(sku="A", revenue=None, units=3, traffic=None, conversion_rate=None),
        ReportRow(sku="B", revenue=None, units=7, traffic=None, conversion_rate=None),
    ]
    adapter = _FakeAdapter(
        items=items,
        rows=rows,
        supports_proof_query=False,
        kpi_set=frozenset({"units"}),
    )
    proof = connection_proof(adapter)
    assert proof.kind is ProofKind.UNITS_BEST_SELLER
    assert proof.sku == "B"  # most units
    assert proof.units == 7
    assert proof.revenue is None


def test_degrades_to_units_when_revenue_absent_though_proof_query_declared() -> None:
    # supports_proof_query True but no revenue KPI in the rows → fall to units.
    items = [_item("A", "Alpha"), _item("B", "Bravo")]
    rows = [
        ReportRow(sku="A", revenue=None, units=8, traffic=None, conversion_rate=None),
        ReportRow(sku="B", revenue=None, units=1, traffic=None, conversion_rate=None),
    ]
    adapter = _FakeAdapter(
        items=items,
        rows=rows,
        supports_proof_query=True,
        kpi_set=frozenset({"revenue", "units"}),
    )
    proof = connection_proof(adapter)
    assert proof.kind is ProofKind.UNITS_BEST_SELLER
    assert proof.sku == "A"


def test_degrades_to_catalog_signal_when_reporting_is_too_thin() -> None:
    items = [_item("A", "Alpha"), _item("B", "Bravo")]
    adapter = _FakeAdapter(
        items=items,
        rows=[],
        supports_proof_query=False,
        kpi_set=frozenset(),
    )
    proof = connection_proof(adapter)
    assert proof.kind is ProofKind.CATALOG_SIGNAL
    assert proof.available is True
    assert proof.catalog_count == 2
    assert proof.product_title in {"Alpha", "Bravo"}


def test_catalog_signal_when_reports_return_no_usable_rows() -> None:
    # kpi_set declares units, but the report comes back empty → catalog signal, still proceeds.
    items = [_item("A", "Alpha")]
    adapter = _FakeAdapter(
        items=items,
        rows=[],
        supports_proof_query=True,
        kpi_set=frozenset({"revenue", "units"}),
    )
    proof = connection_proof(adapter)
    assert proof.kind is ProofKind.CATALOG_SIGNAL
    assert proof.catalog_count == 1


def test_empty_catalog_yields_unavailable_proof_not_an_error() -> None:
    adapter = _FakeAdapter(
        items=[], rows=None, supports_proof_query=True, kpi_set=frozenset({"revenue"})
    )
    proof = connection_proof(adapter)
    assert proof.kind is ProofKind.CATALOG_SIGNAL
    assert proof.available is False
    assert proof.catalog_count == 0


def test_proof_never_raises_when_report_query_fails() -> None:
    items = [_item("A", "Alpha")]
    adapter = _FakeAdapter(
        items=items,
        rows=None,
        supports_proof_query=True,
        kpi_set=frozenset({"revenue"}),
        raise_reports=True,
    )
    proof = connection_proof(adapter)  # must not raise
    assert proof.kind is ProofKind.CATALOG_SIGNAL
    assert proof.available is True


def test_proof_never_raises_when_catalog_read_fails() -> None:
    adapter = _FakeAdapter(
        items=[],
        rows=None,
        supports_proof_query=True,
        kpi_set=frozenset({"revenue"}),
        raise_catalog=True,
    )
    proof = connection_proof(adapter)  # must not raise
    assert proof.kind is ProofKind.CATALOG_SIGNAL
    assert proof.available is False


def test_reports_read_once_across_both_report_rungs() -> None:
    # A single read_reports call feeds both the revenue and the units rung.
    items = [_item("A", "Alpha")]
    rows = [ReportRow(sku="A", revenue=None, units=4, traffic=None, conversion_rate=None)]
    adapter = _FakeAdapter(
        items=items, rows=rows, supports_proof_query=True, kpi_set=frozenset({"revenue", "units"})
    )
    connection_proof(adapter)
    assert adapter.reports_calls == 1
