"""The connection proof — *"here's a best seller PDP to show you we're connected"* (spec 01 §1).

The proof is a **trust moment, not a gate**: it demonstrates the freshly-authorized read
connection by naming the store's #1 best seller. It degrades down the **F2 ladder** (summary
06 F2) purely on what the adapter's ``capabilities()`` declares — never on the platform name:

1. **Revenue best seller** — 90-day revenue-by-SKU, where the platform supports the proof
   query natively (Shopify's reference implementation).
2. **Units best seller** — where revenue is thin but units are reported.
3. **Catalog signal** — where reporting is too thin for either: fall through to a simple
   "we can see your catalog" (product count + a sample title).

Because it is not a gate, *any* failure here degrades rather than raising: a downed report
query or an empty catalog still yields a (possibly ``available=False``) proof and the wizard
proceeds (spec 01 §1 failure modes).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from pdpd.adapters.errors import AdapterError
from pdpd.adapters.interface import PlatformAdapter
from pdpd.adapters.normalized import CatalogItem, Money, ReportRow, ReportWindow

#: Bound on catalog pages scanned to assemble the candidate SKU set for the proof. The proof
#: only needs the top seller, and a real platform would answer that with one report query; the
#: normalized ``read_reports`` takes explicit SKUs, so we gather a bounded candidate set. The
#: cap keeps the trust moment cheap on a million-SKU store (an [ASSUMPTION], noted).
_MAX_PROOF_PAGES = 50


class ProofKind(StrEnum):
    """Which rung of the F2 ladder produced the proof."""

    REVENUE_BEST_SELLER = "revenue_best_seller"
    UNITS_BEST_SELLER = "units_best_seller"
    CATALOG_SIGNAL = "catalog_signal"


@dataclass(frozen=True)
class ConnectionProof:
    """The connection proof payload the wizard shows (spec 01 §1 step 3).

    ``available`` is ``False`` only when even the catalog signal is empty (a brand-new or
    unreadable store) — the wizard still proceeds. ``kind`` names the ladder rung reached.
    """

    kind: ProofKind
    available: bool
    window: ReportWindow | None
    sku: str | None
    product_id: str | None
    product_title: str | None
    product_url: str | None
    revenue: Money | None
    units: int | None
    catalog_count: int | None


def _gather_catalog(adapter: PlatformAdapter) -> list[CatalogItem]:
    """A bounded scan of the catalog for the proof's candidate SKU set."""
    items: list[CatalogItem] = []
    cursor: str | None = None
    for _ in range(_MAX_PROOF_PAGES):
        page = adapter.list_catalog(cursor)
        items.extend(page.items)
        if page.next_cursor is None:
            break
        cursor = page.next_cursor
    return items


def _title_index(items: list[CatalogItem]) -> dict[str, CatalogItem]:
    """Map SKU → its catalog item (first wins), so a report row can name its PDP."""
    index: dict[str, CatalogItem] = {}
    for item in items:
        if item.sku is not None and item.sku not in index:
            index[item.sku] = item
    return index


def _best_by_revenue(rows: tuple[ReportRow, ...]) -> ReportRow | None:
    priced = [r for r in rows if r.revenue is not None]
    if not priced:
        return None
    return max(priced, key=lambda r: float(r.revenue.amount))  # type: ignore[union-attr]


def _best_by_units(rows: tuple[ReportRow, ...]) -> ReportRow | None:
    counted = [r for r in rows if r.units is not None]
    if not counted:
        return None
    return max(counted, key=lambda r: r.units)  # type: ignore[arg-type]


def _seller_proof(kind: ProofKind, row: ReportRow, item: CatalogItem | None) -> ConnectionProof:
    return ConnectionProof(
        kind=kind,
        available=True,
        window=ReportWindow.DAYS_90,
        sku=row.sku,
        product_id=item.platform_product_id if item else None,
        product_title=item.title if item else None,
        product_url=item.url if item else None,
        revenue=row.revenue,
        units=row.units,
        catalog_count=None,
    )


def _catalog_signal(items: list[CatalogItem]) -> ConnectionProof:
    sample = next((i for i in items if i.title), None)
    return ConnectionProof(
        kind=ProofKind.CATALOG_SIGNAL,
        available=bool(items),
        window=None,
        sku=sample.sku if sample else None,
        product_id=sample.platform_product_id if sample else None,
        product_title=sample.title if sample else None,
        product_url=sample.url if sample else None,
        revenue=None,
        units=None,
        catalog_count=len(items),
    )


def connection_proof(adapter: PlatformAdapter) -> ConnectionProof:
    """Compute the connection proof, degrading down the F2 ladder (spec 01 §1, summary 06 F2).

    Never raises: the proof is a trust moment, not a gate, so a report-query failure or an
    empty catalog falls through to the catalog signal rather than failing the connection.
    """
    try:
        items = _gather_catalog(adapter)
    except AdapterError:
        items = []
    if not items:
        return _catalog_signal(items)

    caps = adapter.capabilities()
    by_sku = _title_index(items)
    skus = tuple(by_sku)

    # Read reports once; reuse the rows for both the revenue and the units rungs.
    rows: tuple[ReportRow, ...] = ()
    if skus and (caps.supports_proof_query or "units" in caps.kpi_set):
        try:
            rows = adapter.read_reports(skus, ReportWindow.DAYS_90).rows
        except AdapterError:
            rows = ()

    # Rung 1 — revenue best seller (native proof query).
    if caps.supports_proof_query and "revenue" in caps.kpi_set:
        best = _best_by_revenue(rows)
        if best is not None:
            return _seller_proof(ProofKind.REVENUE_BEST_SELLER, best, by_sku.get(best.sku))

    # Rung 2 — units best seller (thinner reporting).
    if "units" in caps.kpi_set:
        best = _best_by_units(rows)
        if best is not None:
            return _seller_proof(ProofKind.UNITS_BEST_SELLER, best, by_sku.get(best.sku))

    # Rung 3 — catalog signal (reporting too thin for either).
    return _catalog_signal(items)


__all__ = ["ProofKind", "ConnectionProof", "connection_proof"]
