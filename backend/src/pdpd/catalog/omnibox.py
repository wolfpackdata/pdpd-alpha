"""The omnibox — URL resolve and identifier search over the ingested index (spec 01 §3, FR-10).

The omnibox is how every edit starts. Two operations, both **read-only over the ``pdp``
identifier index** — nothing here reaches a store (the sandbox guarantee), and nothing crosses
the tenant boundary except the deliberate, access-gated store-switch hint below.

**URL resolve** (:func:`resolve_url`) — a pasted public URL is *no-click straight-to-load*:

* The URL is indexed in **this** store → ``loaded`` (the PDP opens immediately).
* Not in this store, but its domain belongs to **another store the caller has a seat on** →
  ``not_in_this_store`` with a switch hint (spec 01 §3's *[ASSUMPTION]* store-switcher offer).
* Not in this store, but its domain **is** this store's (an un-indexed page on our own
  storefront) → ``not_in_this_store`` with no switch hint.
* Its domain belongs to **no store the caller can access** → ``refused``: **the plagiarism
  gate** — pdpd never loads a page from a store the user hasn't proven access to (spec 01 §3,
  spec 08 §1). This covers both a competitor's domain and a store that exists in pdpd but the
  caller has no seat on.

"Which store owns a domain" is decided by the store's ``public_base_url`` host — the field
spec 03 §1 puts on the store for exactly this — never by scanning another tenant's rows.

**Identifier search** (:func:`search_identifiers`) — ranked matches over the indexed
identifiers (variant id, parent id, SKU, UPC, title, URL, product id), store-scoped. Exact
identifier hits rank above prefix hits, which rank above substring/title/URL hits, so the
top-of-list is the intended page (spec 01 §3).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urlsplit

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.catalog import Pdp
from pdpd.db.models.identity import Store, StoreUser

__all__ = [
    "ResolveOutcome",
    "PdpMatch",
    "ResolveResult",
    "SearchResult",
    "normalize_url",
    "url_host",
    "resolve_url",
    "search_identifiers",
    "SEARCH_LIMIT",
]

#: How many ranked matches identifier search returns (the omnibox dropdown is short).
SEARCH_LIMIT = 25


class ResolveOutcome(StrEnum):
    """The three outcomes of a URL resolve (spec 01 §3)."""

    LOADED = "loaded"  # indexed in this store — straight-to-load
    NOT_IN_THIS_STORE = "not_in_this_store"  # this store's or another accessible store's domain
    REFUSED = "refused"  # the plagiarism gate — a store the caller hasn't proven access to


@dataclass(frozen=True)
class PdpMatch:
    """A resolved/searched PDP — the identifiers the omnibox needs to load it."""

    pdp_id: uuid.UUID
    platform_product_id: str
    platform_variant_id: str | None
    sku: str | None
    upc: str | None
    parent_id: str | None
    title: str | None
    url: str | None


@dataclass(frozen=True)
class ResolveResult:
    """A URL resolve outcome. ``pdp`` is set only on ``loaded``; ``switch_to_store_id`` only when
    the URL belongs to a *different* store the caller can access."""

    outcome: ResolveOutcome
    pdp: PdpMatch | None = None
    switch_to_store_id: uuid.UUID | None = None
    message: str | None = None


@dataclass(frozen=True)
class SearchResult:
    """One ranked search hit: the PDP plus which identifier matched and how strongly."""

    pdp: PdpMatch
    matched_field: str
    score: int


# --- URL normalization -----------------------------------------------------------------------
def _split(raw: str):
    raw = (raw or "").strip()
    # Tolerate a scheme-less paste ("shop.example.com/x") so host parsing still works.
    if "//" not in raw:
        raw = "//" + raw
    return urlsplit(raw)


def url_host(raw: str) -> str:
    """The lowercased host of a URL (no port, no scheme), or ``""`` if unparseable."""
    return (_split(raw).hostname or "").lower()


def normalize_url(raw: str) -> str:
    """A scheme/trailing-slash-insensitive ``host/path`` key for comparing two URLs.

    Drops the scheme (http vs https never distinguishes a page), the query, and the fragment,
    lowercases the host, and strips a trailing slash — so the many equivalent spellings of one
    storefront URL compare equal.
    """
    parts = _split(raw)
    host = (parts.hostname or "").lower()
    path = parts.path.rstrip("/")
    return f"{host}{path}"


def _url_candidates(raw: str) -> list[str]:
    """Exact stored-URL spellings equivalent to ``raw`` — an index-friendly ``= ANY`` set.

    The index stores the platform's own ``onlineStoreUrl`` verbatim; rather than normalize the
    column (which would defeat the ``url`` index), we expand the pasted URL into the handful of
    equivalent spellings and match exactly against the index.
    """
    core = normalize_url(raw)  # "host/path"
    if not core:
        return []
    spellings = {
        f"https://{core}",
        f"http://{core}",
        f"https://{core}/",
        f"http://{core}/",
        (raw or "").strip(),
    }
    return [s for s in spellings if s]


def _match(row: Pdp) -> PdpMatch:
    return PdpMatch(
        pdp_id=row.id,
        platform_product_id=row.platform_product_id,
        platform_variant_id=row.platform_variant_id,
        sku=row.sku,
        upc=row.upc,
        parent_id=row.parent_id,
        title=row.title,
        url=row.url,
    )


# --- URL resolve -----------------------------------------------------------------------------
def _accessible_stores(db: DbSession, user_id: uuid.UUID) -> list[Store]:
    """Every store the caller holds a seat on — the set the plagiarism gate trusts."""
    return list(
        db.scalars(
            select(Store)
            .join(StoreUser, StoreUser.store_id == Store.id)
            .where(StoreUser.user_id == user_id)
        )
    )


def resolve_url(
    db: DbSession, store_id: uuid.UUID, user_id: uuid.UUID, raw_url: str
) -> ResolveResult:
    """Resolve a pasted public URL against the ingested index (spec 01 §3).

    ``user_id`` is the caller — the plagiarism gate trusts only stores that user has a seat on.
    See the module docstring for the four cases.
    """
    candidates = _url_candidates(raw_url)
    if not candidates:
        return ResolveResult(
            outcome=ResolveOutcome.REFUSED,
            message="That doesn't look like a store URL pdpd can open.",
        )

    # 1. Indexed in this store → straight-to-load.
    row = db.scalar(select(Pdp).where(Pdp.store_id == store_id, Pdp.url.in_(candidates)).limit(1))
    if row is not None:
        return ResolveResult(outcome=ResolveOutcome.LOADED, pdp=_match(row))

    # 2. Not indexed here. Which store owns this domain? Only stores the caller can access are
    #    ever considered — the plagiarism gate. Domain ownership is the store's public_base_url
    #    host (spec 03 §1), never a scan of another tenant's rows.
    host = url_host(raw_url)
    if not host:
        return ResolveResult(
            outcome=ResolveOutcome.REFUSED,
            message="That doesn't look like a store URL pdpd can open.",
        )

    accessible = _accessible_stores(db, user_id)
    owner = next((s for s in accessible if url_host(s.public_base_url or "") == host), None)

    if owner is not None and owner.id == store_id:
        # Our own storefront, but this exact page isn't in the index (yet, or ever).
        return ResolveResult(
            outcome=ResolveOutcome.NOT_IN_THIS_STORE,
            message="That page isn't in this store.",
        )
    if owner is not None:
        # A different store the caller can access — offer the switch (spec 01 §3).
        return ResolveResult(
            outcome=ResolveOutcome.NOT_IN_THIS_STORE,
            switch_to_store_id=owner.id,
            message="That page belongs to another of your connected stores.",
        )

    # 3. A domain the caller has not proven access to — the plagiarism gate refuses it.
    return ResolveResult(
        outcome=ResolveOutcome.REFUSED,
        message="pdpd only opens pages from stores you've connected.",
    )


# --- identifier search -----------------------------------------------------------------------
def search_identifiers(db: DbSession, store_id: uuid.UUID, query: str) -> list[SearchResult]:
    """Ranked matches over the store's indexed identifiers (spec 01 §3).

    Searches variant id, parent id, product id, SKU, UPC, title, and URL, store-scoped. Exact
    identifier matches rank first, then prefix matches, then substring/title/URL matches — so
    the intended page is at the top. Returns at most :data:`SEARCH_LIMIT` rows.
    """
    q = (query or "").strip()
    if not q:
        return []

    like = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    prefix = f"{like}%"
    contains = f"%{like}%"

    # Identifier columns matched as exact/prefix/substring; title/url only substring.
    id_cols = (Pdp.sku, Pdp.upc, Pdp.parent_id, Pdp.platform_variant_id, Pdp.platform_product_id)

    def _exact(col):
        return sa.func.lower(col) == sa.func.lower(q)

    exact_any = sa.or_(*[_exact(c) for c in id_cols])
    exact_title = _exact(Pdp.title)
    prefix_any = sa.or_(*[col.ilike(prefix, escape="\\") for col in id_cols])
    prefix_title = Pdp.title.ilike(prefix, escape="\\")
    contains_any = sa.or_(
        *[col.ilike(contains, escape="\\") for col in (*id_cols, Pdp.title, Pdp.url)]
    )

    # A single CASE ranks each row; higher wins. Exact identifier (100) > exact title (90) >
    # prefix identifier (70) > prefix title (50) > any substring (30).
    score = sa.case(
        (exact_any, 100),
        (exact_title, 90),
        (prefix_any, 70),
        (prefix_title, 50),
        (contains_any, 30),
        else_=0,
    ).label("score")

    which = sa.case(
        (exact_any, "identifier"),
        (exact_title, "title"),
        (prefix_any, "identifier"),
        (prefix_title, "title"),
        (contains_any, "match"),
        else_="match",
    ).label("matched_field")

    stmt = (
        select(Pdp, score, which)
        .where(Pdp.store_id == store_id, contains_any)
        # Stable tie-break so equal-score rows come back deterministically.
        .order_by(score.desc(), Pdp.title.asc(), Pdp.sku.asc(), Pdp.id.asc())
        .limit(SEARCH_LIMIT)
    )
    rows = db.execute(stmt).all()
    return [
        SearchResult(pdp=_match(row[0]), matched_field=row[2], score=int(row[1])) for row in rows
    ]
