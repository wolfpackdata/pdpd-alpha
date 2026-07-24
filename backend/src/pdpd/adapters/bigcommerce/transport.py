"""The mock BigCommerce transport — the fixture-backed stand-in for the REST v3 Catalog API.

This is the **only** "platform API" surface in the BigCommerce adapter: it returns raw REST v3
shapes and holds the mutable store state that writes act on. A real adapter would replace this
class with a thin httpx REST client (ADR 0009) and change nothing above it — the transport is the
seam, exactly as :mod:`pdpd.adapters.shopify.transport` is for Shopify. Because platform shapes and
the ``*.mybigcommerce.com`` control-plane host live only here (and nowhere outside
``pdpd/adapters/``), the "nothing outside an adapter touches a platform API" boundary (spec 04 §1)
stays greppable and enforceable (``tests/unit/test_adapter_boundary.py``).

State is per-instance and in-memory: constructing a transport deep-copies the recorded fixture, so
writes (metafield/native-field edits, image appends, webhook subscriptions) are isolated to that
instance and never touch the committed JSON.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import json
import re
from pathlib import Path

from pdpd.adapters.bigcommerce.api_version import BIGCOMMERCE_API_VERSION
from pdpd.adapters.bigcommerce.fixtures.generate import build_fixture, fixture_path

#: The webhook shared secret the mock signs deliveries with (a real store's is issued at connect and
#: lives in the secrets seam). Exposed so tests can sign a valid delivery.
WEBHOOK_SECRET = "fixture-bc-webhook-secret"  # noqa: S105 - a test fixture secret, not a credential

#: BigCommerce's native product **write** targets addressable by a field-mapping's platform address.
#: Anything not native (and not a ``custom_fields.<name>`` custom field) is written as a metafield
#: ``namespace.key``.
_NATIVE_WRITE_ADDRESSES = frozenset(
    {"description", "page_title", "meta_description", "search_keywords"}
)

#: Every **native** BigCommerce product-field address a ``field_mapping`` may name — the write
#: targets above plus ``name``, which pdpd maps to *read* the title and never writes (constraint 2).
#: Public because it is the authoritative answer to "is this address a metafield?", declared through
#: :attr:`~pdpd.adapters.normalized.Capabilities.native_addresses`. Note these native addresses
#: carry no dot at all — unlike Shopify's dotted ``seo.description`` — which is why metafield-ness
#: must be *declared* (this set), never inferred from address shape.
NATIVE_ADDRESSES = _NATIVE_WRITE_ADDRESSES | frozenset({"name"})

#: The metafield permission sets our app can read. Another app's metafield marked ``app_only`` is
#: **not** in here, so discovery never surfaces it — BigCommerce's cross-app visibility rule and the
#: source of the ADR 0003 gap. A metafield our app *owns* is readable whatever its permission set.
_READABLE_PERMISSION_SETS = frozenset(
    {"read", "write", "read_and_sf_access", "write_and_sf_access"}
)

# Normalized KPI name → the raw report-row field it maps from. The mock stores raw BigCommerce-ish
# report shapes; the normalized KPI vocabulary (spec 03 §6) is fixed, so this is the one place the
# two are bridged. BigCommerce reports carry no conversion-rate field — a genuinely thinner shape.
_KPI_RAW_FIELD: dict[str, str] = {
    "revenue": "revenue",
    "units": "units",
    "traffic": "visits",
}
#: The KPIs BigCommerce declares **by default** — genuinely thinner than Shopify (spec 04 §3):
#: units + visits, and **no revenue** and **no native best-seller proof query** (see
#: ``supports_proof_query`` below). So the connection proof honestly degrades to the *units* rung by
#: default: revenue is not merely un-queryable, it is not declared at all. A richer BigCommerce
#: store can be driven to the revenue rung by declaring revenue AND the proof query; narrowing this
#: to ``frozenset()`` drives the catalog-signal rung. The ladder degrades on the declaration, never
#: the platform name (ADR 0001).
_DEFAULT_REPORT_KPIS: frozenset[str] = frozenset({"units", "traffic"})

# --- storefront chrome (see `_render_page`) -----------------------------------------------
# The parts of a rendered Stencil storefront page that are not the product description. A page read
# flattens all of it into one haystack, so the chrome is what makes the mock's haystack shaped like
# production's — the same rationale as the Shopify mock's theme chrome.
_THEME_HEADER = (
    '<div class="header-banner">Free shipping on every order over fifty dollars.</div>'
    '<nav class="navPages"><a href="/">Home</a><a href="/shop-all/">Shop all</a>'
    '<a href="/about/">Our story</a><a href="/contact/">Contact</a></nav>'
)
_THEME_TABS = (
    '<div class="productView-tabs">'
    '<div class="tab" id="tab-shipping"><h3>Shipping &amp; returns</h3>'
    "<p>Free shipping on every order over fifty dollars, and free returns for thirty days, "
    "no questions asked. Orders placed before noon ship the same working day.</p></div>"
    '<div class="tab" id="tab-warranty"><h3>Warranty</h3>'
    "<p>Every item we sell carries a two year warranty against manufacturing defects.</p>"
    "</div></div>"
)
_THEME_FOOTER = (
    '<footer class="footer"><p>Customer care is open weekdays from nine until five. '
    "Free shipping on every order over fifty dollars, and free returns for thirty days, no "
    "questions asked.</p><p>Copyright 2026. All rights reserved.</p></footer>"
)


class MockBigCommerceTransport:
    """A synthetic BigCommerce REST v3 Catalog endpoint over the recorded fixture store."""

    def __init__(
        self,
        store: dict | None = None,
        *,
        page_size: int = 10,
        mangle: bool = False,
        report_kpis: frozenset[str] | set[str] | tuple[str, ...] | None = None,
        supports_proof_query: bool = False,
        missing_report_windows: frozenset[str] | set[str] | tuple[str, ...] = (),
        serves_theme_css: bool = True,
    ) -> None:
        source = store if store is not None else self._load_default()
        if source.get("api_version") != BIGCOMMERCE_API_VERSION:
            raise ValueError(
                f"fixture api_version {source.get('api_version')!r} != pinned "
                f"{BIGCOMMERCE_API_VERSION!r} — regenerate the fixture"
            )
        self._store = copy.deepcopy(source)
        self._page_size = page_size
        self._products = self._store["products"]
        self._by_id = {str(p["id"]): p for p in self._products}
        self._own_app_id = self._store["store"].get("app_client_id")
        self._subscriptions: dict[str, str] = {}
        self._id_counter = 90000
        #: When set, the platform "mangles" written content on the way to the public page (strips
        #: structured elements, truncates prose) — so read-back containment fails even though the
        #: write stored the value. Models a silent publish failure; drives the §5 auto-revert path.
        self._mangle = mangle
        #: Products pdpd has actually written to — the mangle applies to written content only (a
        #: page pdpd has never written must render clean).
        self._written_ids: set[str] = set()
        # --- report-fidelity knobs (the F2 thin-reporting shape) ----------------------------
        #: The KPI set this "platform" declares and supplies. Default = the thinner BigCommerce set.
        self._report_kpis: frozenset[str] = (
            frozenset(report_kpis) if report_kpis is not None else _DEFAULT_REPORT_KPIS
        )
        #: Whether the platform supports the **native 90-day best-seller-by-revenue proof query**.
        #: BigCommerce does not by default (spec 04 §3), so the connection proof degrades to the
        #: units rung — declared honestly here, consulted by ``capabilities()``, never inferred from
        #: the platform name. Flip it True to drive the fixture into the revenue rung.
        self._supports_proof_query = supports_proof_query
        #: Windows the platform serves *no* report for — absent, never zero.
        self._missing_report_windows: frozenset[str] = frozenset(missing_report_windows)
        #: Whether the storefront serves readable theme CSS. False drives the upload fallback.
        self._serves_theme_css = serves_theme_css

    @staticmethod
    def _load_default() -> dict:
        path = fixture_path()
        if path.exists():
            return json.loads(Path(path).read_text(encoding="utf-8"))
        return build_fixture()  # first-run fallback before the JSON is written

    # --- store / identity ------------------------------------------------------------------

    def store_info(self) -> dict:
        return self._store["store"]

    # --- catalog reads ---------------------------------------------------------------------

    def products_page(self, after: str | None) -> tuple[list[dict], str | None]:
        """One page of product resources plus the next cursor (``None`` at the end)."""
        start = 0 if after is None else int(after)
        end = start + self._page_size
        page = self._products[start:end]
        next_cursor = str(end) if end < len(self._products) else None
        return page, next_cursor

    def product(self, product_id: str) -> dict | None:
        return self._by_id.get(str(product_id))

    def product_metafields(self, product_id: str) -> list[dict]:
        """The metafields of a product that **our app may read** (the discovery surface).

        BigCommerce hides another app's ``app_only`` metafields from us: they are present in the
        store but absent from what our credentials list. This filter *is* that rule — an unseen
        cross-app metafield is exactly the ADR 0003 gap a designation's manual fallback covers.
        """
        product = self._by_id.get(str(product_id))
        if product is None:
            return []
        return [mf for mf in product.get("metafields", []) if self._can_read_metafield(mf)]

    def _can_read_metafield(self, mf: dict) -> bool:
        if mf.get("owner_client_id") == self._own_app_id:
            return True  # our own metafield is always readable, whatever its permission set
        return mf.get("permission_set") in _READABLE_PERMISSION_SETS

    def storefront_url(self, product: dict) -> str | None:
        """The public storefront URL for a product (subdomain host, ADR 0008), or ``None``."""
        custom_url = product.get("custom_url")
        if not custom_url or not custom_url.get("url"):
            return None
        from pdpd.adapters.bigcommerce.fixtures.generate import STOREFRONT_BASE

        return f"{STOREFRONT_BASE}{custom_url['url']}"

    # --- storefront / theme ----------------------------------------------------------------

    def public_page(self, url: str) -> tuple[int, str]:
        """Synthesize the rendered public page for a product's storefront URL (else 404)."""
        for p in self._products:
            if self.storefront_url(p) == url:
                return 200, self._render_page(p)
        return 404, "<!doctype html><html><body><h1>Not Found</h1></body></html>"

    def _image_tags(self, product: dict) -> str:
        return "".join(
            f'<img src="{img["url_standard"]}" alt="{img.get("description") or ""}">'
            for img in sorted(product.get("images", []), key=lambda i: i.get("sort_order", 0))
        )

    def _render_page(self, product: dict) -> str:
        """The Stencil-rendered page for a product — the mapped description prose is present
        (containment should pass), optionally platform-mangled on written content."""
        description = product["description"]
        if self._mangle and str(product["id"]) in self._written_ids:
            description = self._mangle_html(description)
        body = (
            f'<h1 class="productView-title">{product["name"]}</h1>'
            f'<div class="productView-description">{description}</div>'
            f'<div class="productView-images">{self._image_tags(product)}</div>'
            f"{_THEME_TABS}"
        )
        return (
            f"<!doctype html><html><head><title>{product['page_title']}</title>"
            f'<meta name="description" content="{product["meta_description"]}">'
            f"</head><body>{_THEME_HEADER}"
            f'<main class="productView">{body}</main>{_THEME_FOOTER}</body></html>'
        )

    @staticmethod
    def _mangle_html(html: str) -> str:
        """Model the platform's admin editor: strip structured elements (lists) and truncate the
        remaining prose — so a distinctive tail of written content vanishes on read-back."""
        stripped = re.sub(r"<(ul|ol)\b.*?</\1>", "", html, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r"<[^>]+>", " ", stripped)
        text = re.sub(r"\s+", " ", text).strip()
        return f"<p>{text[:30]}</p>"

    def theme_stylesheets(self) -> list[str]:
        if not self._serves_theme_css:
            return []
        return list(self._store.get("theme_stylesheets", []))

    # --- writes (mutating fixture state) ---------------------------------------------------

    def write_product_field(self, product_id: str, address: str, value: str) -> str:
        """Write one field by its platform address and return the stored value (read-back).

        ``address`` is a native product field, a ``custom_fields.<name>`` custom field, or a
        ``namespace.key`` metafield. Only the addressed field is touched — never the whole product,
        never the title (``name``).
        """
        product = self._by_id.get(str(product_id))
        if product is None:
            raise KeyError(product_id)
        self._written_ids.add(str(product_id))
        if address in _NATIVE_WRITE_ADDRESSES:
            return self._write_native(product, address, value)
        if address.startswith("custom_fields."):
            return self._write_custom_field(product, address, value)
        return self._write_metafield(product, address, value)

    @staticmethod
    def _write_native(product: dict, address: str, value: str) -> str:
        if address == "search_keywords":
            product["search_keywords"] = value
            product["meta_keywords"] = [t.strip() for t in value.split(",") if t.strip()]
            return value
        product[address] = value
        return value

    def _write_custom_field(self, product: dict, address: str, value: str) -> str:
        name = address.split(".", 1)[1]
        fields = product.setdefault("custom_fields", [])
        for cf in fields:
            if cf["name"] == name:
                cf["value"] = value
                return value
        self._id_counter += 1
        fields.append({"id": self._id_counter, "name": name, "value": value})
        return value

    def _write_metafield(self, product: dict, address: str, value: str) -> str:
        namespace, _, key = address.partition(".")
        metas = product.setdefault("metafields", [])
        for mf in metas:
            if mf["namespace"] == namespace and mf["key"] == key:
                mf["value"] = value
                return value
        self._id_counter += 1
        metas.append(
            {
                "id": self._id_counter,
                "namespace": namespace,
                "key": key,
                "value": value,
                "permission_set": "write",
                "resource_type": "product",
                "resource_id": product["id"],
                "owner_client_id": self._own_app_id,
            }
        )
        return value

    def append_image(self, product_id: str, url: str, alt: str | None) -> dict:
        """Append an image resource to the product, at the end (never the thumbnail/primary)."""
        product = self._by_id.get(str(product_id))
        if product is None:
            raise KeyError(product_id)
        self._id_counter += 1
        sort_order = len(product.get("images", []))
        node = {
            "id": self._id_counter,
            "product_id": product["id"],
            "is_thumbnail": False,  # append-only, never primary (hard constraint 4)
            "sort_order": sort_order,
            "description": alt,
            "url_standard": url,
        }
        product.setdefault("images", []).append(node)
        return {"id": str(node["id"]), "position": sort_order + 1}

    # --- reports ---------------------------------------------------------------------------

    def report_kpis(self) -> frozenset[str]:
        """The KPI set this platform declares it can supply (the thin-reporting knob)."""
        return self._report_kpis

    def supports_proof_query(self) -> bool:
        """Whether the native 90-day best-seller-by-revenue proof query is supported (F2 rung 1)."""
        return self._supports_proof_query

    def serves_theme_css(self) -> bool:
        return self._serves_theme_css

    def report_snapshot(self, window: str) -> dict | None:
        """The current report for ``window`` as ``{report_id, rows, supplied_kpis}`` — or ``None``.

        ``None`` when the platform serves no report for the window (absent, not zero). Otherwise the
        rows are stripped to the declared KPI set (thin reporting drops the fields it does not
        supply), and ``report_id`` identifies exactly which report this snapshot is.
        """
        if window in self._missing_report_windows:
            return None
        base = self._store["reports"].get(window)
        if base is None:
            return None
        rows = {sku: self._project_row(raw) for sku, raw in base.items()}
        return {
            "report_id": f"bc-rpt-{window}",
            "rows": rows,
            "supplied_kpis": sorted(self._report_kpis),
        }

    def _project_row(self, raw: dict) -> dict:
        """Project one raw row to the declared KPIs. Fields the platform does not supply are dropped
        entirely (not nulled), so a thin platform genuinely never returns an undeclared KPI."""
        out: dict = {}
        for kpi, raw_field in _KPI_RAW_FIELD.items():
            if kpi in self._report_kpis and raw_field in raw:
                out[raw_field] = raw[raw_field]
        return out

    # --- catalog mutation (drive dynamic-group membership changes in a test) ---------------

    def add_product(
        self,
        product_id: str,
        *,
        brand_name: str = "",
        category_name: str = "",
        keywords: tuple[str, ...] = (),
        name: str = "",
        slug: str | None = None,
        sku: str | None = None,
        upc: str | None = None,
        description: str = "",
    ) -> dict:
        """Add a catalog product — the seam a webhook-driven membership change fires through.

        The new product is a full resource the resolver's ``_matches`` reads (brand / category /
        keywords / name / custom_url / variant sku+upc), so :meth:`resolve` picks it up on the next
        re-resolution exactly as the real platform would after a ``store/product/created`` webhook.
        Raises on a duplicate id.
        """
        pid = str(product_id)
        if pid in self._by_id:
            raise ValueError(f"product {product_id!r} already exists")
        node_id = int(product_id) if pid.isdigit() else product_id
        node = {
            "id": node_id,
            "name": name,
            "type": "physical",
            "sku": sku or "",
            "description": description,
            "brand_id": 0,
            "brand_name": brand_name,
            "categories": [],
            "category_names": [category_name] if category_name else [],
            "page_title": name,
            "meta_description": "",
            "meta_keywords": list(keywords),
            "search_keywords": ",".join(keywords),
            "layout_file": "product.html",
            "is_visible": True,
            "custom_url": {"url": f"/{slug}/", "is_customized": False} if slug else None,
            "custom_fields": [],
            "metafields": [],
            "images": [],
            "variants": [
                {
                    "id": self._next_id(),
                    "product_id": node_id,
                    "sku": sku,
                    "upc": upc,
                }
            ],
        }
        self._products.append(node)
        self._by_id[pid] = node
        return node

    def _next_id(self) -> int:
        self._id_counter += 1
        return self._id_counter

    # --- rule resolution (platform filter API stand-in) ------------------------------------

    def resolve(self, kind: str, value: str) -> list[str]:
        """Return product ids matching a predicate — the platform filter API stand-in."""
        needle = value.lower()
        return [str(p["id"]) for p in self._products if self._matches(p, kind, needle)]

    @staticmethod
    def _matches(product: dict, kind: str, needle: str) -> bool:
        if kind == "brand":
            return (product.get("brand_name") or "").lower() == needle
        if kind == "product_type":
            return needle in [c.lower() for c in product.get("category_names", [])]
        if kind == "tag":
            kws = (product.get("search_keywords") or "").lower()
            return needle in [k.strip() for k in kws.split(",") if k.strip()]
        if kind == "title_contains":
            return needle in (product.get("name") or "").lower()
        if kind == "url_contains":
            custom_url = product.get("custom_url") or {}
            return needle in (custom_url.get("url") or "").lower()
        if kind == "identifier":
            for v in product.get("variants", []):
                if needle in ((v.get("sku") or "").lower(), (v.get("upc") or "").lower()):
                    return True
            return False
        raise ValueError(f"unknown predicate kind {kind!r}")

    # --- webhooks --------------------------------------------------------------------------

    def subscribe(self, topic: str) -> str:
        sub_id = f"bc-hook-{abs(hash(topic)) % 100000}"
        self._subscriptions[topic] = sub_id
        return sub_id

    @staticmethod
    def sign(payload: bytes) -> str:
        """Compute the delivery HMAC-SHA256 header for ``payload`` (base64)."""
        digest = hmac.new(WEBHOOK_SECRET.encode("utf-8"), payload, hashlib.sha256).digest()
        return base64.b64encode(digest).decode("ascii")

    def verify(self, payload: bytes, signature: str) -> bool:
        return hmac.compare_digest(self.sign(payload), signature)


__all__ = ["MockBigCommerceTransport", "NATIVE_ADDRESSES", "WEBHOOK_SECRET"]
