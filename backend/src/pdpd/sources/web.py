"""Web ingest — one fetch of one attested URL, parsed three ways (ADR 0004, issue #96).

The no-crawl gate (:mod:`pdpd.sources.urls`) and the blocklist have already run *before* this
module is reached, so by here the URL is a single, attested, non-blocklisted product URL. This
module does exactly one thing to the network: **fetch it once**, through the
:class:`~pdpd.sources.fetcher.SourceFetcher` seam. Every parse strategy then runs over that *one*
retrieved document — there is no second request, no sitemap read, no link following. That is what
makes "fetched at most once, no discovery" a property of the code, not a promise.

The extraction cascade (ADR 0004's ordering), all on the single body:

1. **Product JSON-LD** — ``<script type="application/ld+json">`` carrying a ``Product`` (the
   cleanest, most complete signal). Preferred.
2. **Embedded platform JSON** — a product-shaped ``<script type="application/json">`` (a Shopify
   ``ProductJson`` block and its kin). Second.
3. **DOM fallback** — ``og:``/``<title>``/``<meta name=description>``/``<h1>``. Last resort.

If the one fetch yields no product signal on any path — a bot wall, a JS shell, or a page that
simply is not a product — ingest is :attr:`ReasonCode.WEB_NO_PRODUCT_DATA` (honest, still one
fetch). The hosted-render/unlock escalation ADR 0004 mentions for bot walls is a **go-live
credential**, not attempted here.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from bs4 import BeautifulSoup

from pdpd.sources.fetcher import FetchError, SourceFetcher
from pdpd.sources.identifiers import detect_identifiers
from pdpd.sources.interface import (
    Extractor,
    IngestError,
    IngestOutcome,
    NormalizedSource,
    ReasonCode,
    SourceKind,
)

#: JSON-LD identifier keys → our canonical id label (fed through the same detector as spreadsheets).
_JSONLD_ID_KEYS: dict[str, str] = {
    "mpn": "mpn",
    "sku": "sku",
    "gtin": "gtin",
    "gtin8": "gtin",
    "gtin12": "upc",
    "gtin13": "ean",
    "gtin14": "gtin",
}


def _content_hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _clean(text: Any) -> str:
    return " ".join(str(text).split()) if text is not None else ""


# --- strategy 1: Product JSON-LD -------------------------------------------------------------
def _iter_jsonld_objects(soup: BeautifulSoup):
    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = tag.string or tag.get_text() or ""
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                if "@graph" in node and isinstance(node["@graph"], list):
                    stack.extend(node["@graph"])
                yield node


def _is_product(node: dict) -> bool:
    t = node.get("@type")
    types = t if isinstance(t, list) else [t]
    return any(str(x).lower() == "product" for x in types if x is not None)


def _parse_jsonld(soup: BeautifulSoup) -> tuple[dict[str, str], dict[str, str], str] | None:
    for node in _iter_jsonld_objects(soup):
        if not _is_product(node):
            continue
        fields: dict[str, str] = {}
        name = _clean(node.get("name"))
        description = _clean(node.get("description"))
        if name:
            fields["name"] = name
        if description:
            fields["description"] = description
        brand = node.get("brand")
        if isinstance(brand, dict):
            brand = brand.get("name")
        if _clean(brand):
            fields["brand"] = _clean(brand)
        id_pairs = {
            label: _clean(node[key]) for key, label in _JSONLD_ID_KEYS.items() if node.get(key)
        }
        identifiers = detect_identifiers(id_pairs)
        if name or description or identifiers:
            return fields, identifiers, description
    return None


# --- strategy 2: embedded platform JSON ------------------------------------------------------
_PRODUCT_KEYS = ("title", "handle", "variants", "product")


def _parse_platform_json(soup: BeautifulSoup) -> tuple[dict[str, str], dict[str, str], str] | None:
    for tag in soup.find_all("script", attrs={"type": "application/json"}):
        raw = tag.string or tag.get_text() or ""
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            continue
        product = data.get("product") if isinstance(data, dict) else None
        if not isinstance(product, dict):
            product = data if isinstance(data, dict) else None
        if not isinstance(product, dict) or not any(k in product for k in _PRODUCT_KEYS):
            continue
        fields: dict[str, str] = {}
        name = _clean(product.get("title"))
        # Platform product bodies are HTML; strip to text so we store prose, not markup.
        body = product.get("body_html") or product.get("description")
        description = _clean(BeautifulSoup(body, "html.parser").get_text(" ")) if body else ""
        if name:
            fields["name"] = name
        if description:
            fields["description"] = description
        if _clean(product.get("vendor")):
            fields["brand"] = _clean(product.get("vendor"))
        id_pairs: dict[str, str] = {}
        variants = product.get("variants")
        if isinstance(variants, list) and variants and isinstance(variants[0], dict):
            v0 = variants[0]
            if _clean(v0.get("sku")):
                id_pairs["sku"] = _clean(v0.get("sku"))
            if _clean(v0.get("barcode")):
                id_pairs["gtin"] = _clean(v0.get("barcode"))
        identifiers = detect_identifiers(id_pairs)
        if name or description or identifiers:
            return fields, identifiers, description
    return None


# --- strategy 3: DOM fallback ----------------------------------------------------------------
def _meta(soup: BeautifulSoup, *, name: str | None = None, prop: str | None = None) -> str:
    attrs = {"name": name} if name else {"property": prop}
    tag = soup.find("meta", attrs=attrs)
    return _clean(tag.get("content")) if tag and tag.get("content") else ""


def _parse_dom(soup: BeautifulSoup) -> tuple[dict[str, str], dict[str, str], str] | None:
    name = (
        _meta(soup, prop="og:title")
        or _clean(soup.h1.get_text() if soup.h1 else "")
        or _clean(soup.title.get_text() if soup.title else "")
    )
    description = _meta(soup, name="description") or _meta(soup, prop="og:description")
    if not (name or description):
        return None
    fields: dict[str, str] = {}
    if name:
        fields["name"] = name
    if description:
        fields["description"] = description
    return fields, {}, description


def parse_web_source(url: str, fetcher: SourceFetcher) -> NormalizedSource:
    """Fetch ``url`` **once** and reduce the one document to a :class:`NormalizedSource`.

    Runs the JSON-LD → platform-JSON → DOM cascade over the single fetched body. A non-200 fetch,
    an empty body, or a page with no product signal on any path is
    :attr:`ReasonCode.WEB_NO_PRODUCT_DATA`. Exactly one call to ``fetcher.fetch`` is made — the
    caller asserts on ``fetcher.request_log``.
    """
    try:
        response = fetcher.fetch(url)
    except FetchError as exc:
        raise IngestError(
            IngestOutcome.REJECTED,
            ReasonCode.WEB_NO_PRODUCT_DATA,
            detail=f"fetch failed: {exc}",
        ) from exc

    if response.status != 200 or not response.body.strip():
        raise IngestError(
            IngestOutcome.REJECTED,
            ReasonCode.WEB_NO_PRODUCT_DATA,
            detail=f"fetch returned status {response.status} / empty body",
        )

    content_hash = _content_hash(response.body)
    soup = BeautifulSoup(response.body, "html.parser")

    for extractor, parse in (
        (Extractor.JSON_LD, _parse_jsonld),
        (Extractor.PLATFORM_JSON, _parse_platform_json),
        (Extractor.DOM, _parse_dom),
    ):
        parsed = parse(soup)
        if parsed is not None:
            fields, identifiers, text = parsed
            return NormalizedSource(
                kind=SourceKind.URL,
                origin=url,
                content_hash=content_hash,
                extractor=extractor,
                fields=fields,
                rows=(),
                identifiers=identifiers,
                text=text,
                warnings=(),
            )

    raise IngestError(
        IngestOutcome.REJECTED,
        ReasonCode.WEB_NO_PRODUCT_DATA,
        detail="no Product JSON-LD, platform JSON, or DOM product signal on the fetched page",
    )


__all__ = ["parse_web_source"]
