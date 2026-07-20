"""The mock report-fidelity knobs — thin reporting, missing windows, restatement (issue #63).

Extends the D-014 mock so the report-ingestion path has a faithful platform to read: a rich
default, a thinner-reporting shape (the BigCommerce/F2 degradation), windows the platform serves
no report for, and a report that *changes* between reads (a late platform restatement). These
tests pin what the adapter returns; ``test_metrics_ingest`` pins what ingestion makes of it.
Unit-marked — no Postgres, no network.
"""

from __future__ import annotations

import pytest

from pdpd.adapters.normalized import REPORT_KPIS, ReportWindow
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.transport import MockShopifyTransport

pytestmark = pytest.mark.unit

_PRESENT_SKU = "FP-001-0"  # index 1 — present in every window (only i%9==0 SKUs are absent)


def _adapter(**knobs: object) -> MockShopifyAdapter:
    return MockShopifyAdapter(transport=MockShopifyTransport(**knobs))  # type: ignore[arg-type]


def _row(adapter: MockShopifyAdapter, window: ReportWindow, sku: str = _PRESENT_SKU):
    result = adapter.read_reports((sku,), window)
    match = [r for r in result.rows if r.sku == sku]
    return result, (match[0] if match else None)


# --- default (rich) shape --------------------------------------------------------------------
def test_default_report_supplies_the_full_kpi_set_and_names_its_source() -> None:
    adapter = _adapter()
    result, row = _row(adapter, ReportWindow.DAYS_90)
    assert result.supplied_kpis == REPORT_KPIS
    assert result.report_id == "rpt-90d-v0"
    assert row is not None
    # Every KPI the rich platform declares is actually carried on the row.
    assert row.revenue is not None and row.units is not None
    assert row.traffic is not None and row.conversion_rate is not None
    # capabilities() declares exactly what the reads supply — honesty, not the platform name.
    assert adapter.capabilities().kpi_set == REPORT_KPIS
    assert adapter.capabilities().supports_proof_query is True


# --- thin reporting (the BigCommerce/F2 shape) ----------------------------------------------
def test_thin_reporting_declares_and_returns_only_its_kpis() -> None:
    # A platform that reports revenue + units only — no traffic, no conversion.
    adapter = _adapter(report_kpis={"revenue", "units"})
    result, row = _row(adapter, ReportWindow.DAYS_90)
    assert result.supplied_kpis == frozenset({"revenue", "units"})
    assert adapter.capabilities().kpi_set == frozenset({"revenue", "units"})
    assert row is not None
    assert row.revenue is not None and row.units is not None
    # The undeclared KPIs are genuinely absent from the row — never a fabricated zero.
    assert row.traffic is None
    assert row.conversion_rate is None
    # supplied_kpis is always a subset of the declared capability set (the conformance invariant).
    assert result.supplied_kpis <= adapter.capabilities().kpi_set


def test_thinnest_reporting_degrades_the_revenue_proof_honestly() -> None:
    # Units-only: no native revenue proof — capabilities must say so (the F2 ladder's honesty).
    adapter = _adapter(report_kpis={"units"})
    assert adapter.capabilities().kpi_set == frozenset({"units"})
    assert adapter.capabilities().supports_proof_query is False
    _result, row = _row(adapter, ReportWindow.DAYS_90)
    assert row is not None and row.units is not None
    assert row.revenue is None and row.traffic is None and row.conversion_rate is None


# --- missing windows -------------------------------------------------------------------------
def test_missing_window_serves_no_report_at_all() -> None:
    adapter = _adapter(missing_report_windows={"365d"})
    result = adapter.read_reports((_PRESENT_SKU,), ReportWindow.DAYS_365)
    # Absent, not zero: no rows, no supplied KPIs, no source report to attribute.
    assert result.rows == ()
    assert result.supplied_kpis == frozenset()
    assert result.report_id is None
    # A different, present window on the same adapter still reports normally.
    present = adapter.read_reports((_PRESENT_SKU,), ReportWindow.DAYS_90)
    assert present.report_id is not None and present.rows


def test_absent_sku_in_a_present_window_simply_has_no_row() -> None:
    # FP-000-0 (index 0) is deliberately absent from the 30d/90d windows (no recent sales).
    adapter = _adapter()
    result = adapter.read_reports(("FP-000-0",), ReportWindow.DAYS_90)
    assert result.report_id is not None  # the window's report exists...
    assert result.rows == ()  # ...but this SKU is absent from it — not a zero row.


# --- restatement (a report that changes between reads) --------------------------------------
def test_restatement_changes_the_report_id_and_moves_the_numbers() -> None:
    adapter = _adapter(restate_windows={"90d"})
    first_result, first = _row(adapter, ReportWindow.DAYS_90)
    assert first is not None
    assert first_result.report_id == "rpt-90d-v0"

    new_id = adapter.transport.restate("90d")
    assert new_id == "rpt-90d-v1"

    second_result, second = _row(adapter, ReportWindow.DAYS_90)
    assert second is not None
    assert second_result.report_id == "rpt-90d-v1"  # a genuinely different source report
    # The restatement moved the numbers upward (a +10% correction), demonstrably a new snapshot.
    assert second.units is not None and first.units is not None
    assert second.units >= first.units
    assert second.revenue is not None and first.revenue is not None
    assert float(second.revenue.amount) > float(first.revenue.amount)


def test_restating_an_unconfigured_window_is_a_wiring_error() -> None:
    adapter = _adapter(restate_windows={"90d"})
    with pytest.raises(ValueError):
        adapter.transport.restate("30d")


def test_a_window_that_was_not_restated_keeps_its_original_report() -> None:
    # Restating 90d must not disturb 30d — restatement is per-window.
    adapter = _adapter(restate_windows={"90d", "30d"})
    adapter.transport.restate("90d")
    thirty = adapter.read_reports((_PRESENT_SKU,), ReportWindow.DAYS_30)
    assert thirty.report_id == "rpt-30d-v0"
