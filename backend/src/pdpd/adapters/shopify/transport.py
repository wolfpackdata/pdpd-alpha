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
import re
from pathlib import Path

from pdpd.adapters.shopify.api_version import SHOPIFY_API_VERSION
from pdpd.adapters.shopify.fixtures.generate import build_fixture, fixture_path

#: The webhook shared secret the mock signs deliveries with (a real store's is issued at
#: connect and lives in the secrets seam). Exposed so tests can sign a valid delivery.
WEBHOOK_SECRET = "fixture-webhook-secret"  # noqa: S105 - a test fixture secret, not a credential

#: Shopify's native product **write** targets addressable by a ``field_mapping.platform_address``.
#: Anything not in here is written as a metafield ``namespace.key``.
_NATIVE_WRITE_ADDRESSES = frozenset(
    {"descriptionHtml", "description", "seo.title", "seo.description", "tags"}
)

#: Every **native** Shopify product-field address a ``field_mapping`` may name — the write targets
#: above plus ``title``, which pdpd maps to *read* it and never writes (hard constraint 2). Public
#: because it is the authoritative answer to "is this address a metafield?", declared through
#: :attr:`~pdpd.adapters.normalized.Capabilities.native_addresses`. Note ``seo.title`` and
#: ``seo.description`` are *dotted and native* — which is exactly why a "contains a dot" heuristic
#: is wrong, and why this set is declared rather than inferred.
NATIVE_ADDRESSES = _NATIVE_WRITE_ADDRESSES | frozenset({"title"})

# Normalized KPI name → the raw report-row field it maps from. The mock stores raw Shopify-ish
# report shapes; the normalized KPI vocabulary (spec 03 §6) is fixed, so this is the one place
# the two are bridged for the thin-reporting strip.
_KPI_RAW_FIELD: dict[str, str] = {
    "revenue": "revenue",
    "units": "units",
    "traffic": "sessions",
    "conversion_rate": "conversionRate",
}
# The rich set Shopify supplies natively (the 90-day revenue proof source) — the default when no
# thinner shape is configured.
_DEFAULT_REPORT_KPIS: frozenset[str] = frozenset(_KPI_RAW_FIELD)

# --- theme chrome (see `_render_theme`) ---------------------------------------------------
# The parts of a rendered storefront page that are not the product description. A page read
# flattens all of it into one haystack, so the chrome is what makes the mock's haystack shaped
# like production's. The shipping/returns prose is the boilerplate merchants append to their own
# descriptions — the overlap is the point.
_THEME_HEADER = (
    '<div class="announcement-bar">Free shipping on every order over fifty dollars.</div>'
    '<nav class="site-nav"><a href="/">Home</a><a href="/collections/all">Shop all</a>'
    '<a href="/pages/about">Our story</a><a href="/pages/contact">Contact</a></nav>'
)
_THEME_TABS = (
    '<div class="product__tabs">'
    '<div class="tab" id="tab-shipping"><h3>Shipping &amp; returns</h3>'
    "<p>Free shipping on every order over fifty dollars, and free returns for thirty days, "
    "no questions asked. Orders placed before noon ship the same working day.</p></div>"
    '<div class="tab" id="tab-care"><h3>Care instructions</h3>'
    "<p>Wash cold, dry flat, and keep it out of direct sun. Every item we sell carries a two "
    "year warranty against manufacturing defects.</p></div></div>"
)
_THEME_FOOTER = (
    '<footer class="site-footer"><p>Customer care is open weekdays from nine until five. '
    "Free shipping on every order over fifty dollars, and free returns for thirty days, no "
    "questions asked.</p><p>Copyright 2026. All rights reserved.</p></footer>"
)


class MockShopifyTransport:
    """A synthetic Shopify GraphQL Admin endpoint over the recorded fixture store."""

    def __init__(
        self,
        store: dict | None = None,
        *,
        page_size: int = 10,
        builder_gids: frozenset[str] | set[str] | tuple[str, ...] = (),
        headless_gids: frozenset[str] | set[str] | tuple[str, ...] = (),
        mangle: bool = False,
        report_kpis: frozenset[str] | set[str] | tuple[str, ...] | None = None,
        missing_report_windows: frozenset[str] | set[str] | tuple[str, ...] = (),
        restate_windows: frozenset[str] | set[str] | tuple[str, ...] = (),
    ) -> None:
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
        # --- D-014 mock-fidelity render knobs (the publish-path test double) --------------
        #: Products whose public page is rendered by a page builder (PageFly): the mapped
        #: description does *not* appear — the builder owns the body — and builder signatures
        #: (generator tag, CDN asset, ``pf-`` classes) are present so containment refuses/names.
        self._builder_gids = frozenset(builder_gids)
        #: Products whose public page is a client-rendered (headless) SPA shell — no server
        #: prose, an empty root mount, a JS bundle — so containment cannot verify it.
        self._headless_gids = frozenset(headless_gids)
        #: When set, the platform "mangles" written content on the way to the public page
        #: (strips structured elements, truncates prose) — so read-back containment fails even
        #: though ``write_product_field`` stored the value. Models a silent publish failure.
        self._mangle = mangle
        #: Products pdpd has actually written to. The mangle is applied to *written* content
        #: only, per the knob's contract above: a platform cannot corrupt a write that has not
        #: happened yet, so a page pdpd has never written must render clean. Mangling the
        #: pre-publish read too made a mangle fixture look like a page whose body pdpd does not
        #: own, which is a different refusal entirely.
        self._written_gids: set[str] = set()
        # --- report-fidelity knobs (extend D-014 for M5 unit 1 report ingestion) -----------
        #: The KPI set this "platform" declares and supplies in its reports. Default = the rich
        #: Shopify set; narrowing it models a thinner-reporting platform (the BigCommerce/F2
        #: shape) so ingestion's KPI-subset honesty is exercised — a KPI absent here is never in
        #: a read's ``supplied_kpis`` and its raw field is stripped from every returned row.
        self._report_kpis: frozenset[str] = (
            frozenset(report_kpis) if report_kpis is not None else _DEFAULT_REPORT_KPIS
        )
        #: Windows the platform serves *no* report for — the report is absent, never zero
        #: (``report_snapshot`` returns ``None`` so ingestion records nothing for the window).
        self._missing_report_windows: frozenset[str] = frozenset(missing_report_windows)
        #: Windows that carry a *restated* variant. ``restate(window)`` advances the window to
        #: its next version — a late-arriving platform restatement — so the report id changes and
        #: the numbers move, modelling a report that changes between reads.
        self._restate_windows: frozenset[str] = frozenset(restate_windows)
        #: Per-window restatement version. 0 is the original; each ``restate`` bumps it, changing
        #: the derived ``report_id`` and the served numbers.
        self._report_versions: dict[str, int] = {}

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
        """Synthesize the rendered public page for a product ``onlineStoreUrl`` (else 404).

        Fidelity model (D-014): the page reflects the *current* (write-mutated) fixture state,
        rendered per the product's mode — a headless SPA shell, a page-builder page whose body
        the builder owns, or the theme template for the product's ``templateSuffix`` variant —
        with an optional platform-mangle pass. This is the test double every publish-path
        behavior (builder refusal, headless refusal, silent-publish-failure) reads back through.
        """
        for p in self._products:
            if p.get("onlineStoreUrl") == url:
                gid = p["id"]
                if gid in self._headless_gids:
                    return 200, self._render_headless(p)
                if gid in self._builder_gids:
                    return 200, self._render_builder(p)
                return 200, self._render_theme(p)
        return 404, "<!doctype html><html><body><h1>Not Found</h1></body></html>"

    def _media_imgs(self, product: dict) -> str:
        return "".join(
            f'<img src="{e["node"]["image"]["url"]}" '
            f'alt="{e["node"]["image"].get("altText") or ""}">'
            for e in product["media"]["edges"]
        )

    def _render_theme(self, product: dict) -> str:
        """The theme-rendered page for a product's ``templateSuffix`` variant — the mapped
        description prose is present (containment should pass), optionally platform-mangled.

        The page carries **theme chrome** around the description: an announcement bar, nav, a
        "Shipping & returns" tab and a footer. That is not decoration. A real storefront's page
        is mostly not the description, and every page read flattens the *whole* rendered page into
        the haystack a check runs against — so a mock that emits ``<main>`` plus the description
        alone is a haystack no verification defect can hide in, and the free path's checks would
        be tested against a page shape that does not exist in production. The chrome deliberately
        includes the boilerplate merchants most often append to a description (shipping terms, a
        returns window, a warranty line): text that is already on the page somewhere is exactly
        what a set-membership check mistakes for a landed paste.
        """
        description = product["descriptionHtml"]
        if self._mangle and product["id"] in self._written_gids:
            description = self._mangle_html(description)
        body = (
            f'<h1 class="product__title">{product["title"]}</h1>'
            f'<div class="product__description">{description}</div>'
            f'<div class="pdp-gallery">{self._media_imgs(product)}</div>'
            f"{_THEME_TABS}"
        )
        # A page-builder theme variant (e.g. "pagefly") wraps the same prose in its namespaced
        # containers: builder *signatures* are present, but the mapped text still renders — so
        # containment (the gate) passes. Builder-owned bodies are the separate `_render_builder`.
        if product.get("templateSuffix") == "pagefly":
            head_extra = '<meta name="generator" content="PageFly">'
            body = f'<div class="pf-container"><div class="pf-section">{body}</div></div>'
            main_class = "product pf-page"
        else:
            head_extra = ""
            main_class = "product"
        return (
            f"<!doctype html><html><head><title>{product['seo']['title']}</title>"
            f'<meta name="description" content="{product["seo"]["description"]}">{head_extra}'
            f"</head><body>{_THEME_HEADER}"
            f'<main class="{main_class}">{body}</main>{_THEME_FOOTER}</body></html>'
        )

    def _render_builder(self, product: dict) -> str:
        """A PageFly-rendered page: the builder owns the body from its own layout, so the mapped
        ``descriptionHtml`` does *not* appear. Builder signatures (generator, CDN asset, ``pf-``
        classes) are present so the refusal can name the builder. Containment must fail here."""
        builder_body = (
            "Crafted for the road ahead. Explore our premium selection and shop with "
            "confidence — free shipping on every order over fifty dollars."
        )
        return (
            f"<!doctype html><html><head><title>{product['seo']['title']}</title>"
            '<meta name="generator" content="PageFly">'
            '<link rel="stylesheet" href="https://cdn.pagefly.io/assets/pagefly.css">'
            '<script src="https://cdn.pagefly.io/assets/pagefly-runtime.js"></script>'
            f'</head><body><main class="product pf-page">'
            f'<h1 class="product__title">{product["title"]}</h1>'
            f'<div class="pf-section"><div class="pf-column"><div class="pf-text">'
            f"{builder_body}</div></div></div>"
            f'<div class="pdp-gallery">{self._media_imgs(product)}</div>'
            f"</main></body></html>"
        )

    def _render_headless(self, product: dict) -> str:
        """A client-rendered storefront: an empty root mount and a JS bundle, no server prose.
        Containment cannot verify such a page — it drives the distinct headless refusal."""
        return (
            f"<!doctype html><html><head><title>{product['seo']['title']}</title></head>"
            '<body><div id="__next"></div>'
            '<script type="module" src="/assets/app.bundle.js"></script></body></html>'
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
        self._written_gids.add(gid)
        if address in _NATIVE_WRITE_ADDRESSES:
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
        """The raw base report rows for a window (the recorded fixture, pre-knobs)."""
        return self._store["reports"].get(window, {})

    def report_kpis(self) -> frozenset[str]:
        """The KPI set this platform declares it can supply (the thin-reporting knob)."""
        return self._report_kpis

    def restate(self, window: str) -> str:
        """Advance ``window`` to its next restated version and return the new report id.

        Models a late-arriving platform restatement: the same window's report *changes*. Only
        windows configured in ``restate_windows`` may restate — restating any other window is a
        test-wiring error, raised rather than silently no-op'd.
        """
        if window not in self._restate_windows:
            raise ValueError(
                f"window {window!r} is not configured to restate "
                f"(restate_windows={sorted(self._restate_windows)})"
            )
        self._report_versions[window] = self._report_versions.get(window, 0) + 1
        return self._report_id(window)

    def _report_id(self, window: str) -> str:
        """A deterministic per-(window, version) report id — the source-report provenance."""
        return f"rpt-{window}-v{self._report_versions.get(window, 0)}"

    def report_snapshot(self, window: str) -> dict | None:
        """The current report for ``window`` as ``{report_id, rows, supplied_kpis}`` — or ``None``.

        ``None`` when the platform serves no report for the window (a *missing window*): absent,
        not zero. Otherwise the rows are stripped to the declared KPI set (thin reporting drops
        the fields it does not supply) and carry the current restatement version's numbers, and
        ``report_id`` identifies exactly which report this snapshot is.
        """
        if window in self._missing_report_windows:
            return None
        base = self._store["reports"].get(window)
        if base is None:
            return None
        version = self._report_versions.get(window, 0)
        rows = {sku: self._project_row(raw, version) for sku, raw in base.items()}
        return {
            "report_id": self._report_id(window),
            "rows": rows,
            "supplied_kpis": sorted(self._report_kpis),
        }

    def _project_row(self, raw: dict, version: int) -> dict:
        """Project one raw row to the declared KPIs, applying the restatement for ``version``.

        Fields the platform does not supply are dropped entirely (not nulled), so a thin platform
        genuinely never returns a KPI it did not declare. A restatement (version > 0) nudges the
        supplied numeric KPIs by a deterministic correction factor so the numbers demonstrably
        move between reads while staying plausible platform figures.
        """
        out: dict = {}
        for kpi, raw_field in _KPI_RAW_FIELD.items():
            if kpi not in self._report_kpis or raw_field not in raw:
                continue
            out[raw_field] = self._restate_value(raw_field, raw[raw_field], version)
        return out

    @staticmethod
    def _restate_value(raw_field: str, value: object, version: int) -> object:
        """Apply a deterministic restatement correction to one KPI value (identity at v0)."""
        if version == 0:
            return value
        factor = 1.0 + 0.1 * version  # a +10%-per-version correction — a plausible restatement
        if raw_field == "revenue" and isinstance(value, dict):
            amount = round(float(value["amount"]) * factor, 2)
            return {"amount": f"{amount:.2f}", "currencyCode": value["currencyCode"]}
        if raw_field == "units" and isinstance(value, int):
            return int(round(value * factor))
        if raw_field == "sessions" and isinstance(value, int):
            return int(round(value * factor))
        if raw_field == "conversionRate" and isinstance(value, (int, float)):
            return round(float(value) * factor, 4)
        return value

    # --- catalog mutation (drive dynamic-group membership changes in a test) ---------------

    def add_product(
        self,
        gid: str,
        *,
        vendor: str = "",
        product_type: str = "",
        tags: tuple[str, ...] = (),
        title: str = "",
        online_store_url: str | None = None,
        sku: str | None = None,
        barcode: str | None = None,
        description_html: str = "",
    ) -> dict:
        """Add a catalog product — the seam a webhook-driven membership change fires through.

        ADR 0003's group rule is re-evaluated against the platform filter API as the catalog grows;
        this is how a test *grows* the catalog. The new product is a full node the resolver's
        ``_matches`` reads (vendor / productType / tags / title / onlineStoreUrl / variant sku +
        barcode), so :meth:`resolve` picks it up on the next re-resolution exactly as the real
        platform would after a ``product.create`` webhook. Raises on a duplicate gid.
        """
        if gid in self._by_gid:
            raise ValueError(f"product {gid!r} already exists")
        node = {
            "id": gid,
            "vendor": vendor,
            "productType": product_type,
            "tags": list(tags),
            "title": title,
            "onlineStoreUrl": online_store_url,
            "descriptionHtml": description_html,
            "seo": {"title": None, "description": None},
            "templateSuffix": None,
            "media": {"edges": []},
            "metafields": {"edges": []},
            "collections": {"edges": []},
            "variants": {
                "edges": [
                    {
                        "node": {
                            "id": f"{gid}/Variant/1",
                            "sku": sku,
                            "barcode": barcode,
                        }
                    }
                ]
            },
        }
        self._products.append(node)
        self._by_gid[gid] = node
        return node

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


__all__ = ["MockShopifyTransport", "NATIVE_ADDRESSES", "WEBHOOK_SECRET"]
