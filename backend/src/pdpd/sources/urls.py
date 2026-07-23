"""URL classification for web ingest — host, registrable-domain match, and the no-crawl gate.

Two jobs, both pure and network-free:

* **Host / registrable-domain** helpers the blocklist uses (:func:`url_host`,
  :func:`registrable_suffix_match`).
* **The no-crawl gate** (:func:`classify_web_url`): decide, from the URL alone, whether this is a
  single *product* URL pdpd may fetch once, or a **homepage / broad / discovery** input that ADR
  0004 forbids ingesting. A broad input is refused with :attr:`ReasonCode.BROAD_URL_NO_CRAWL` and
  the "give me the exact product URL or upload" workaround — pdpd does **not** crawl to find the
  product, and makes no fetch for a refused URL.

The gate is deliberately conservative: it refuses only *clear* homepage/section/discovery inputs
(empty path, a lone section segment, a sitemap/robots/search shape). A specific-looking path is
allowed through to the one fetch; if it turns out to carry no product data, the usability gate
rejects it honestly (:attr:`ReasonCode.WEB_NO_PRODUCT_DATA`) — still one fetch, still no crawl.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from pdpd.sources.interface import IngestOutcome, ReasonCode, Workaround

#: A lone path segment that names a *section*, not a product — broad, under the no-crawl rule.
_SECTION_SEGMENTS: frozenset[str] = frozenset(
    {
        "collections",
        "collection",
        "category",
        "categories",
        "shop",
        "store",
        "catalog",
        "catalogue",
        "products",  # the bare product *index*; a specific "/products/<slug>" has 2+ segments
        "search",
        "s",
        "browse",
        "all",
        "home",
        "index",
        "pages",
        "blog",
        "news",
        "brands",
        "manufacturers",
    }
)

#: Discovery artifacts pdpd never ingests — parsing one *is* crawling (ADR 0004).
_DISCOVERY_FILENAMES: frozenset[str] = frozenset({"robots.txt", "sitemap.xml", "sitemap_index.xml"})

#: Query keys that mark a search/results URL (discovery), regardless of path.
_SEARCH_QUERY_KEYS: frozenset[str] = frozenset({"q", "s", "query", "search", "keyword", "k"})


def _split(raw: str):
    raw = (raw or "").strip()
    if "//" not in raw:  # tolerate a scheme-less paste so the host still parses
        raw = "//" + raw
    return urlsplit(raw)


def url_host(raw: str) -> str:
    """The lowercased host of a URL (no port, no scheme), or ``""`` if unparseable."""
    return (_split(raw).hostname or "").lower()


def registrable_suffix_match(host: str, bases: frozenset[str]) -> bool:
    """Whether ``host`` is one of ``bases`` or a subdomain of one (suffix match on a dot boundary).

    ``m.facebook.com`` matches ``facebook.com``; ``notfacebook.com`` does not (the dot boundary is
    required, so a lookalike host cannot masquerade as a blocklisted base).
    """
    host = host.lower()
    for base in bases:
        if host == base or host.endswith("." + base):
            return True
    return False


def _path_segments(path: str) -> list[str]:
    return [seg for seg in path.split("/") if seg]


def classify_web_url(raw: str):
    """Return ``None`` if ``raw`` is a fetchable single product URL, else the refusal triple.

    A refusal is ``(IngestOutcome.REFUSED, reason, workarounds)``:

    * unparseable / no host → :attr:`ReasonCode.MALFORMED_URL`
    * a discovery artifact (robots/sitemap) or a search-shaped query, empty path, or a lone section
      segment → :attr:`ReasonCode.BROAD_URL_NO_CRAWL` with
      :attr:`Workaround.PROVIDE_EXACT_PRODUCT_URL` (and the export/upload alternative)

    Pure and network-free: this decides *before* any fetch, so a refused URL costs zero outbound.
    """
    parts = _split(raw)
    host = (parts.hostname or "").lower()
    if not host or "." not in host:
        return (
            IngestOutcome.REFUSED,
            ReasonCode.MALFORMED_URL,
            (Workaround.PROVIDE_EXACT_PRODUCT_URL,),
        )

    broad = (
        IngestOutcome.REFUSED,
        ReasonCode.BROAD_URL_NO_CRAWL,
        (Workaround.PROVIDE_EXACT_PRODUCT_URL, Workaround.EXPORT_OR_PRINT_AND_UPLOAD),
    )

    segments = _path_segments(parts.path)

    # A search/results query is discovery no matter how the path looks.
    if parts.query:
        keys = {kv.split("=", 1)[0].lower() for kv in parts.query.split("&") if kv}
        if keys & _SEARCH_QUERY_KEYS:
            return broad

    # A homepage (no path) is the canonical broad input.
    if not segments:
        return broad

    # A discovery artifact — parsing it would be crawling.
    if segments[-1].lower() in _DISCOVERY_FILENAMES:
        return broad

    # A lone section segment ("/collections", "/products", "/search") is an index, not an item.
    if len(segments) == 1 and segments[0].lower() in _SECTION_SEGMENTS:
        return broad

    # A specific path — allow the single fetch. (If it carries no product data, the usability gate
    # rejects it honestly; pdpd still made exactly one request and never crawled.)
    return None


__all__ = [
    "url_host",
    "registrable_suffix_match",
    "classify_web_url",
]
