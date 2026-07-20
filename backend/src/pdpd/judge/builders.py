"""Page-builder signature detection (spec 01 §7; spec 04 §2).

A page builder (PageFly, Shogun, GemPages, …) renders the product *body* from its own stored
layout, not from the platform's description field. When one is in play, a description pdpd
writes to the mapped field **will not appear on the live page** — so the containment gate
(:mod:`pdpd.judge.containment`) fails, and pdpd must refuse to publish and route the merchant
to the free copy-to-clipboard path instead of silently writing into the void.

This module answers the *secondary* question the refusal needs: **which builder is it?** The
containment failure is what triggers the refusal (containment remains the gate — spec 04 §2);
the signature list here only *names* the builder so the refusal can tell the merchant where to
paste. Signals, strongest first:

* ``template_suffix`` — the Shopify theme template a builder installs (``"pagefly"``); the
  single strongest free signal (spec 04 §2).
* **Builder metafield namespaces** — the builder's own stored layout data (``pagefly``,
  ``shogun`` …).
* **Generator meta tag** — ``<meta name="generator" content="PageFly">``.
* **Asset hosts** — the builder's CDN in a ``<script>``/``<link>`` URL.
* **Class prefixes** — the builder's namespaced classes on rendered elements (``pf-…``).

A page that shows every mark of a builder but matches no known signature is reported as an
*unrecognized* builder — the refusal still fires (fail closed: an unknown builder is still a
builder), it just cannot name it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

__all__ = [
    "BuilderSignature",
    "BuilderDetection",
    "BUILDER_SIGNATURES",
    "UNRECOGNIZED_BUILDER",
    "detect_builder",
]

#: The name used when builder marks are present but no known signature matches (fail closed).
UNRECOGNIZED_BUILDER = "an unrecognized page builder"


@dataclass(frozen=True)
class BuilderSignature:
    """The marks that identify one page builder. Every field is matched case-insensitively."""

    name: str
    template_suffixes: frozenset[str] = frozenset()
    metafield_namespaces: frozenset[str] = frozenset()
    generator_names: frozenset[str] = frozenset()
    asset_host_fragments: frozenset[str] = frozenset()  # substrings sought in asset URLs
    class_prefixes: frozenset[str] = frozenset()  # e.g. "pf-" matches class "pf-section"


def _sig(
    name: str,
    *,
    suffixes: tuple[str, ...] = (),
    namespaces: tuple[str, ...] = (),
    generators: tuple[str, ...] = (),
    hosts: tuple[str, ...] = (),
    classes: tuple[str, ...] = (),
) -> BuilderSignature:
    return BuilderSignature(
        name=name,
        template_suffixes=frozenset(s.lower() for s in suffixes),
        metafield_namespaces=frozenset(s.lower() for s in namespaces),
        generator_names=frozenset(s.lower() for s in generators),
        asset_host_fragments=frozenset(s.lower() for s in hosts),
        class_prefixes=frozenset(s.lower() for s in classes),
    )


#: The known-builder signature list. Ordered by prevalence on Shopify; extend as new builders
#: surface during real-store tuning (a go-live task). Naming is best-effort — the refusal fires
#: on the containment failure regardless of whether a name is found here.
BUILDER_SIGNATURES: tuple[BuilderSignature, ...] = (
    _sig(
        "PageFly",
        suffixes=("pagefly",),
        namespaces=("pagefly", "pagefly-data"),
        generators=("pagefly",),
        hosts=("pagefly.io", "cdn.pagefly"),
        classes=("pf-",),
    ),
    _sig(
        "Shogun",
        suffixes=("shogun",),
        namespaces=("shogun", "shogun-data"),
        generators=("shogun",),
        hosts=("getshogun.com", "shogun-cdn"),
        classes=("shg-", "shogun-"),
    ),
    _sig(
        "GemPages",
        suffixes=("gempages", "gp-index"),
        namespaces=("gempages",),
        generators=("gempages",),
        hosts=("gempages.net", "gempages"),
        classes=("gf_", "gem-"),
    ),
    _sig(
        "Zipify Pages",
        suffixes=("zipify",),
        namespaces=("zipify",),
        generators=("zipify",),
        hosts=("zipify.com", "zipify-cdn"),
        classes=("zpa-",),
    ),
    _sig(
        "LayoutHub",
        suffixes=("layouthub",),
        namespaces=("layouthub",),
        generators=("layouthub",),
        hosts=("layouthub.com", "layouthub-cdn"),
        classes=("lh-",),
    ),
    _sig(
        "EComposer",
        suffixes=("ecomposer",),
        namespaces=("ecomposer",),
        generators=("ecomposer",),
        hosts=("ecomposer.io", "ecomposer"),
        classes=("ecom-",),
    ),
)


@dataclass(frozen=True)
class BuilderDetection:
    """The outcome of naming a builder. ``recognized`` is ``False`` for the fail-closed
    unrecognized case (marks present, no signature match)."""

    builder_name: str
    signals: tuple[str, ...]  # human-readable matched marks, for the refusal + the report
    recognized: bool


_GENERATOR_RE = re.compile(
    r'<meta[^>]*\bname\s*=\s*["\']?generator["\']?[^>]*\bcontent\s*=\s*["\']([^"\']+)["\']',
    re.IGNORECASE,
)


def _generator_value(html: str) -> str | None:
    match = _GENERATOR_RE.search(html)
    return match.group(1).strip() if match else None


def _all_classes(soup: BeautifulSoup) -> set[str]:
    classes: set[str] = set()
    for el in soup.find_all(True):
        if isinstance(el, Tag):
            value = el.get("class")
            if isinstance(value, list):
                classes.update(c.lower() for c in value)
            elif isinstance(value, str):
                classes.update(c.lower() for c in value.split())
    return classes


def _asset_urls(soup: BeautifulSoup) -> list[str]:
    urls: list[str] = []
    for el in soup.find_all(("script", "link", "img")):
        if isinstance(el, Tag):
            for attr in ("src", "href"):
                value = el.get(attr)
                if isinstance(value, str):
                    urls.append(value.lower())
    return urls


def _score_signature(
    sig: BuilderSignature,
    *,
    template_signal: str | None,
    namespaces: frozenset[str],
    generator: str | None,
    classes: set[str],
    asset_urls: list[str],
) -> list[str]:
    """Return the human-readable marks of ``sig`` present in the page/product, or ``[]``."""
    marks: list[str] = []
    if template_signal and template_signal.lower() in sig.template_suffixes:
        marks.append(f"template_suffix={template_signal}")
    matched_ns = namespaces & sig.metafield_namespaces
    marks.extend(f"metafield namespace {ns!r}" for ns in sorted(matched_ns))
    if generator and generator.lower() in sig.generator_names:
        marks.append(f"generator={generator}")
    for host in sorted(sig.asset_host_fragments):
        if any(host in url for url in asset_urls):
            marks.append(f"asset host {host!r}")
    for prefix in sorted(sig.class_prefixes):
        if any(cls.startswith(prefix) for cls in classes):
            marks.append(f"class prefix {prefix!r}")
    return marks


def detect_builder(
    *,
    page_html: str,
    template_signal: str | None = None,
    metafield_namespaces: tuple[str, ...] = (),
) -> BuilderDetection | None:
    """Name the page builder behind ``page_html``, if any is in evidence.

    Combines product-side signals (``template_signal``, ``metafield_namespaces`` — available at
    mapping time, before a page is even fetched) with page-side signals (generator tag, asset
    hosts, class prefixes). Returns the best-matching named builder; if builder marks exist but
    match no known signature, returns the fail-closed :data:`UNRECOGNIZED_BUILDER`. Returns
    ``None`` when nothing points to a builder.
    """
    soup = BeautifulSoup(page_html or "", "html.parser")
    namespaces = frozenset(ns.lower() for ns in metafield_namespaces)
    generator = _generator_value(page_html or "")
    classes = _all_classes(soup)
    asset_urls = _asset_urls(soup)

    best: BuilderDetection | None = None
    best_count = 0
    for sig in BUILDER_SIGNATURES:
        marks = _score_signature(
            sig,
            template_signal=template_signal,
            namespaces=namespaces,
            generator=generator,
            classes=classes,
            asset_urls=asset_urls,
        )
        if marks and len(marks) > best_count:
            best = BuilderDetection(builder_name=sig.name, signals=tuple(marks), recognized=True)
            best_count = len(marks)

    if best is not None:
        return best

    # No named signature matched — but a generic builder mark (a generator tag pdpd doesn't
    # know, or a non-default template suffix) still means a builder owns this page. Fail closed.
    generic: list[str] = []
    if generator:
        generic.append(f"generator={generator}")
    if template_signal and template_signal.lower() not in ("", "default"):
        generic.append(f"template_suffix={template_signal}")
    if generic:
        return BuilderDetection(
            builder_name=UNRECOGNIZED_BUILDER, signals=tuple(generic), recognized=False
        )
    return None
