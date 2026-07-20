"""The mock Shopify transport — the fixture-backed stand-in for the platform API.

This is the **only** "platform API" surface in the Shopify adapter: it returns raw Shopify
GraphQL Admin (``2026-07``) shapes and holds the mutable store state that writes act on. A
real adapter would replace this class with a thin httpx GraphQL client (ADR 0009) and change
nothing above it — the transport is the seam. Because platform shapes and the ``myshopify``
domain live only here (and nowhere outside ``pdpd/adapters/``), the "nothing outside an
adapter touches a platform API" boundary (spec 04 §1) stays greppable and enforceable
(``tests/unit/test_adapter_boundary.py``).

State is per-instance and in-memory: constructing a transport deep-copies the recorded
fixture, so writes (metafield/native-field edits, media appends, webhook subscriptions) are
isolated to that instance and never touch the committed JSON.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import json
from pathlib import Path

from pdpd.adapters.shopify.api_version import SHOPIFY_API_VERSION
from pdpd.adapters.shopify.fixtures.generate import build_fixture, fixture_path

#: The webhook shared secret the mock signs deliveries with (a real store's is issued at
#: connect and lives in the secrets seam). Exposed so tests can sign a valid delivery.
WEBHOOK_SECRET = "fixture-webhook-secret"  # noqa: S105 - a test fixture secret, not a credential

# Native product write targets addressable by a field_mapping's platform_address. Anything not
# in here is treated as a metafield "namespace.key" address.
_NATIVE_ADDRESSES = frozenset(
    {"descriptionHtml", "description", "seo.title", "seo.description", "tags"}
)


class MockShopifyTransport:
    """A synthetic Shopify GraphQL Admin endpoint over the recorded fixture store."""

    def __init__(self, store: dict | None = None, *, page_size: int = 10) -> None:
        source = store if store is not None else self._load_default()
        if source.get("api_version") != SHOPIFY_API_VERSION:
            raise ValueError(
                f"fixture api_version {source.get('api_version')!r} != pinned "
                f"{SHOPIFY_API_VERSION!r} — regenerate the fixture"
            )
        self._store = copy.deepcopy(source)
        self._page_size = page_size
        self._products = self._store["products"]
        self._by_gid = {p["id"]: p for p in self._products}
        self._subscriptions: dict[str, str] = {}  # topic -> subscription id
        self._media_counter = 90000

    @staticmethod
    def _load_default() -> dict:
        path = fixture_path()
        if path.exists():
            return json.loads(Path(path).read_text(encoding="utf-8"))
        return build_fixture()  # first-run fallback before the JSON is written

    # --- shop / identity -------------------------------------------------------------------

    def shop(self) -> dict:
        return self._store["shop"]

    # --- catalog reads ---------------------------------------------------------------------

    def products_page(self, after: str | None) -> tuple[list[dict], str | None]:
        """One page of product nodes plus the next cursor (``None`` at the end)."""
        start = 0 if after is None else int(after)
        end = start + self._page_size
        page = self._products[start:end]
        next_cursor = str(end) if end < len(self._products) else None
        return page, next_cursor

    def product(self, gid: str) -> dict | None:
        return self._by_gid.get(gid)

    def metafield_definitions(self) -> list[dict]:
        return self._store["metafieldDefinitions"]

    # --- storefront / theme ----------------------------------------------------------------

    def public_page(self, url: str) -> tuple[int, str]:
        """Synthesize the rendered public page for a product ``onlineStoreUrl`` (else 404)."""
        for p in self._products:
            if p.get("onlineStoreUrl") == url:
                media_imgs = "".join(
                    f'<img src="{e["node"]["image"]["url"]}" '
                    f'alt="{e["node"]["image"].get("altText") or ""}">'
                    for e in p["media"]["edges"]
                )
                html = (
                    f"<!doctype html><html><head><title>{p['seo']['title']}</title>"
                    f'<meta name="description" content="{p["seo"]["description"]}">'
                    f'</head><body><main class="product">'
                    f'<h1 class="product__title">{p["title"]}</h1>'
                    f'<div class="product__description">{p["descriptionHtml"]}</div>'
                    f'<div class="pdp-gallery">{media_imgs}</div>'
                    f"</main></body></html>"
                )
                return 200, html
        return 404, "<!doctype html><html><body><h1>Not Found</h1></body></html>"

    def theme_stylesheets(self) -> list[str]:
        return list(self._store.get("themeStylesheets", []))

    # --- writes (mutating fixture state) ---------------------------------------------------

    def write_product_field(self, gid: str, address: str, value: str) -> str:
        """Write one field by its platform address and return the stored value (read-back).

        ``address`` is either a native product field or a ``namespace.key`` metafield. Only
        the addressed field is touched — never the whole product, never the title.
        """
        product = self._by_gid.get(gid)
        if product is None:
            raise KeyError(gid)
        if address in _NATIVE_ADDRESSES:
            return self._write_native(product, address, value)
        return self._write_metafield(product, address, value)

    @staticmethod
    def _write_native(product: dict, address: str, value: str) -> str:
        if address == "seo.title":
            product["seo"]["title"] = value
        elif address == "seo.description":
            product["seo"]["description"] = value
        elif address == "tags":
            product["tags"] = [t.strip() for t in value.split(",") if t.strip()]
            return ", ".join(product["tags"])  # platform re-normalizes tag formatting
        else:
            product[address] = value
        return value

    def _write_metafield(self, product: dict, address: str, value: str) -> str:
        namespace, _, key = address.partition(".")
        edges = product["metafields"]["edges"]
        for edge in edges:
            node = edge["node"]
            if node["namespace"] == namespace and node["key"] == key:
                node["value"] = value
                return value
        self._media_counter += 1
        edges.append(
            {
                "node": {
                    "id": f"gid://shopify/Metafield/{self._media_counter}",
                    "namespace": namespace,
                    "key": key,
                    "value": value,
                    "type": "multi_line_text_field",
                    "ownerType": "PRODUCT",
                }
            }
        )
        return value

    def append_media(self, gid: str, url: str, alt: str | None) -> dict:
        """Append a media node to the product, at the end (never featured/primary)."""
        product = self._by_gid.get(gid)
        if product is None:
            raise KeyError(gid)
        self._media_counter += 1
        node = {
            "id": f"gid://shopify/MediaImage/{self._media_counter}",
            "mediaContentType": "IMAGE",
            "image": {"url": url, "altText": alt},
        }
        product["media"]["edges"].append({"node": node})
        position = len(product["media"]["edges"])
        return {"id": node["id"], "position": position}

    # --- reports ---------------------------------------------------------------------------

    def reports(self, window: str) -> dict[str, dict]:
        return self._store["reports"].get(window, {})

    # --- rule resolution (platform filter API stand-in) ------------------------------------

    def resolve(self, kind: str, value: str) -> list[str]:
        """Return product gids matching a predicate — the platform filter API stand-in."""
        needle = value.lower()
        matched: list[str] = []
        for p in self._products:
            if self._matches(p, kind, needle):
                matched.append(p["id"])
        return matched

    @staticmethod
    def _matches(product: dict, kind: str, needle: str) -> bool:
        if kind == "brand":
            return product["vendor"].lower() == needle
        if kind == "product_type":
            return product["productType"].lower() == needle
        if kind == "tag":
            return needle in [t.lower() for t in product["tags"]]
        if kind == "title_contains":
            return needle in product["title"].lower()
        if kind == "url_contains":
            return needle in (product.get("onlineStoreUrl") or "").lower()
        if kind == "identifier":
            for edge in product["variants"]["edges"]:
                v = edge["node"]
                if needle in ((v.get("sku") or "").lower(), (v.get("barcode") or "").lower()):
                    return True
            return False
        raise ValueError(f"unknown predicate kind {kind!r}")

    # --- webhooks --------------------------------------------------------------------------

    def subscribe(self, topic: str) -> str:
        sub_id = f"gid://shopify/WebhookSubscription/{abs(hash(topic)) % 100000}"
        self._subscriptions[topic] = sub_id
        return sub_id

    @staticmethod
    def sign(payload: bytes) -> str:
        """Compute the ``X-Shopify-Hmac-SHA256`` header for ``payload`` (base64)."""
        digest = hmac.new(WEBHOOK_SECRET.encode("utf-8"), payload, hashlib.sha256).digest()
        return base64.b64encode(digest).decode("ascii")

    def verify(self, payload: bytes, signature: str) -> bool:
        return hmac.compare_digest(self.sign(payload), signature)


__all__ = ["MockShopifyTransport", "WEBHOOK_SECRET"]
