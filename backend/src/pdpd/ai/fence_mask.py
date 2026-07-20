"""Fence-and-mask primitives (decision D-012; judge research §1-2; spec 05 §3).

The highest-leverage safety decision in the whole product, and the cheapest to build: before
the editing agent ever sees a page fragment, every **load-bearing entity** is extracted and
replaced in place with an **opaque token**. The model receives only prose and tokens, with an
instruction to preserve tokens verbatim; the entities are re-injected afterward.

    *The model cannot delete what it never saw.*

This module is **pure** — no DB, no model, no I/O — so masking, re-injection, and verification
are unit-testable in isolation. The same extractors feed the M3 preservation judge (D-012's
reason to build them now), so the taxonomy here mirrors the judge research's classes.

## What gets masked (replaced with a token, restored verbatim)

Per the judge research's "load-bearing" taxonomy, ordered by blast radius:

* **Tier 0 — executable / embedded:** ``<script>`` (incl. inline and JSON-LD), ``<noscript>``
  (the classic tracking-pixel fallback), ``<iframe>``/``<object>``/``<embed>``/``<video>``/
  ``<audio>``/``<source>``, ``<style>`` blocks, and **tracking pixels dressed as content** — a
  bare ``<img>`` whose host is a known tracker or whose dimensions are 1×1.
* **Tier 1 — mount points and hooks:** **custom elements** (any tag containing a hyphen — a
  cheap, exact, high-signal rule), **vendor-namespaced** elements (``jdgm-*``, ``yotpo``,
  ``loox-*``, Okendo ``data-oke-*`` …), and **empty mount points** — an element carrying an
  ``id`` / ``data-*`` / ``aria`` hook but no prose (``document.getElementById`` targets).
* **Tier 2 — non-HTML payloads riding inside the HTML:** every **HTML comment** (Gutenberg
  block delimiters, ``<!-- BEGIN SIZE CHART -->`` theme delimiters — treated as load-bearing by
  default), **shortcodes** ``[foo attr="x"]``, and **template tokens** ``{{ … }}`` / ``%%…%%``.

Everything else — prose text and the prose tags that wrap it, plain links — is left for the
model to edit. The polarity is **DOMPurify inverted**: an entity the extractor cannot confidently
classify as prose is *protected*, not ignored (judge research §2's closing policy sentence).

## What is left in place but recorded (the manifest — grounding + the judge's obligations)

Not masked (so the model can edit around them), but recorded for the class-emission bound and
the M3 judge: element **ids**, **intra-document reference obligations** (``href="#…"``,
``for=``, ``aria-labelledby`` …), the **link set**, **JSON-LD ``@type`` sets**, and
**selector obligations** lifted from inline scripts (``getElementById('…')`` &c.).

## Verification (the property the whole thing rests on)

:func:`verify_reinjection` asserts the trivial-but-load-bearing invariant: **every token comes
back exactly once, and re-injection yields a valid tree** (html5lib parse, no structural errors,
no duplicate ids). A missing or duplicated token, or a malformed tree, fails the check — and the
caller fails the turn safely, leaving the WIP unchanged (spec 01 §4 failure mode).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import html5lib
from bs4 import BeautifulSoup, Comment, NavigableString, Tag

__all__ = [
    "TOKEN_RE",
    "FenceMaskError",
    "Manifest",
    "MaskResult",
    "VerificationResult",
    "EmissionCheck",
    "fence_and_mask",
    "reinject",
    "verify_reinjection",
    "extract_defined_classes",
    "extract_classes",
    "check_class_emission",
    # Public re-exports for the M3 preservation judge — the extractors' second consumer (this
    # module's docstring anticipates it). The judge classifies with the *same* predicates, so
    # its manifest and the mask's manifest can never disagree about what is load-bearing.
    "is_tracker_img",
    "vendor_signal",
    "visible_prose",
    "is_atomic",
    "jsonld_types",
    "TEXT_PAYLOAD_RE",
]

# A private container element the fragment is parsed inside, so a leading <script> (or any
# head-level element) stays in document order instead of being foster-parented into <head> —
# which is what a bare ``BeautifulSoup(fragment)`` document parse would do.
_WRAP = "pdpdmaskroot"

# The opaque token. Deliberately ASCII (portable across Windows consoles, JSON, Postgres) and
# distinctive enough that real PDP prose never contains it — :func:`fence_and_mask` refuses input
# that already does, so a token can never be confused with content.
_TOKEN = "@@PDPD:{n}@@"
TOKEN_RE = re.compile(r"@@PDPD:\d+@@")

# Tier 0 — executable / embedded elements. Masked wholesale, restored verbatim.
_ATOMIC_TAGS = frozenset(
    {
        "script",
        "noscript",
        "iframe",
        "object",
        "embed",
        "video",
        "audio",
        "source",
        "style",
        "svg",
        "math",
        "template",
        "canvas",
        "param",
        "track",
    }
)

# Hosts that mark a bare <img> as a tracking pixel dressed as content (judge research Tier 0).
_TRACKER_HOSTS = (
    "facebook.com/tr",
    "connect.facebook.net",
    "doubleclick",
    "google-analytics",
    "googletagmanager",
    "googleadservices",
    "klaviyo",
    "criteo",
    "hotjar",
    "segment.io",
    "bat.bing",
    "pinterest.com/ct",
    "snap.licdn",
    "analytics.tiktok",
)

# Vendor-namespaced class prefixes — review/widget apps whose element is a JS mount point, not
# prose (judge research Tier 1). Distinguished from prose classes the rewrite may churn.
_VENDOR_CLASS_PREFIXES = (
    "jdgm",
    "yotpo",
    "loox",
    "spr-",
    "stamped",
    "okendo",
    "oke-",
    "judgeme",
    "klaviyo",
    "rebuy",
    "rivyo",
    "growave",
    "junip",
    "fera-",
)

# Vendor-namespaced attribute prefixes — the *attribute's presence* is the hook (Okendo's
# documented widget is ``<div data-oke-widget …>``), independent of any text.
_VENDOR_ATTR_PREFIXES = (
    "data-oke",
    "data-yotpo",
    "data-loox",
    "data-jdgm",
    "data-judgeme",
    "data-stamped",
    "data-okendo",
    "data-rebuy",
    "data-elementor",
    "data-et-",
)

# Non-HTML payloads inside text nodes: WordPress/WooCommerce shortcodes, Liquid/merge template
# tokens. HTML comments (Gutenberg delimiters, theme delimiters) are handled as comment nodes.
_TEXT_PAYLOAD_RE = re.compile(
    r"\[[a-zA-Z][^\[\]]*\]"  # [shortcode attr="x"]
    r"|\{\{[^{}]+\}\}"  # {{ product.metafields.… }}
    r"|%%[^%]+%%"  # %%MERGE%%
)

# Selector literals lifted from inline scripts → obligations the rewritten tree must still satisfy.
_SELECTOR_LITERAL_RE = re.compile(
    r"""getElementById\(\s*['"]([^'"]+)['"]"""
    r"""|querySelector(?:All)?\(\s*['"]([^'"]+)['"]"""
    r"""|\$\(\s*['"](#[^'"]+)['"]"""
)

# Class token in a CSS selector: ``.foo``, ``.foo-bar``, ``.foo_bar`` (lexical, not a full parse).
_CSS_CLASS_RE = re.compile(r"\.(-?[A-Za-z_][-\w]*)")


class FenceMaskError(ValueError):
    """The fragment cannot be safely masked (e.g. it already contains a mask token)."""


@dataclass
class Manifest:
    """The load-bearing inventory extracted from a fragment (grounding + the judge's obligations).

    ``masked`` counts entities replaced with tokens; the rest are recorded in place (not masked)
    so the model can edit around them while the class-emission bound and the M3 judge can assert
    they survive.
    """

    masked_tokens: int = 0
    ids: set[str] = field(default_factory=set)
    reference_obligations: set[str] = field(default_factory=set)
    selector_obligations: set[str] = field(default_factory=set)
    jsonld_types: set[str] = field(default_factory=set)
    links: set[str] = field(default_factory=set)
    custom_elements: set[str] = field(default_factory=set)
    vendor_hits: set[str] = field(default_factory=set)
    comments: int = 0
    shortcodes: int = 0
    template_tokens: int = 0
    scripts: int = 0
    trackers: int = 0


@dataclass(frozen=True)
class MaskResult:
    """The masked fragment plus everything needed to restore and verify it.

    ``masked`` is the prose-and-tokens fragment the model sees; ``tokens`` maps each token to the
    verbatim markup it stands for; ``manifest`` is the extracted inventory; ``original_classes``
    is every class present in the source (the class-emission bound treats these as pre-existing).
    """

    masked: str
    tokens: dict[str, str]
    manifest: Manifest
    original_classes: frozenset[str]


@dataclass(frozen=True)
class VerificationResult:
    """The outcome of re-injection verification (the invariant the safety rests on)."""

    ok: bool
    reason: str | None = None
    reinjected: str | None = None


@dataclass(frozen=True)
class EmissionCheck:
    """The class-emission bound result (hard constraint #3's post-generation check)."""

    ok: bool
    violating_classes: frozenset[str] = frozenset()


# --- helpers ---------------------------------------------------------------------------------
def _classes(tag: Tag) -> list[str]:
    value = tag.get("class")
    if value is None:
        return []
    if isinstance(value, str):  # defensive — bs4 usually returns a list
        return value.split()
    return list(value)


def _is_tracker_img(tag: Tag) -> bool:
    if tag.name != "img":
        return False
    if str(tag.get("width")).strip() == "1" and str(tag.get("height")).strip() == "1":
        return True
    src = str(tag.get("src") or "")
    return any(host in src for host in _TRACKER_HOSTS)


def _vendor_signal(tag: Tag) -> str | None:
    """Return the vendor marker (class or attr) if this element is a vendor widget mount."""
    for cls in _classes(tag):
        if cls.startswith(_VENDOR_CLASS_PREFIXES):
            return cls
    for attr in tag.attrs:
        if attr.startswith(_VENDOR_ATTR_PREFIXES):
            return attr
    return None


def _visible_prose(tag: Tag) -> str:
    """Prose text under ``tag``, excluding script/style/template contents. Empty → a mount point."""
    parts: list[str] = []
    for descendant in tag.descendants:
        if isinstance(descendant, NavigableString) and not isinstance(descendant, Comment):
            if descendant.find_parent(("script", "style", "template")) is not None:
                continue
            parts.append(str(descendant))
    return "".join(parts).strip()


def _is_atomic(tag: Tag) -> bool:
    """Whether ``tag`` is a self-contained load-bearing element to mask wholesale."""
    if tag.name in _ATOMIC_TAGS:
        return True
    if "-" in tag.name:  # custom element — cheap, exact, high-signal
        return True
    if _is_tracker_img(tag):
        return True
    if _vendor_signal(tag) is not None:
        return True
    # An empty element carrying a JS hook but no prose is a mount point (fail closed).
    has_hook = (
        bool(tag.get("id"))
        or any(a.startswith("data-") for a in tag.attrs)
        or bool(tag.get("aria-label") or tag.get("aria-labelledby"))
    )
    return has_hook and _visible_prose(tag) == ""


def _record_reference_obligations(tag: Tag, manifest: Manifest) -> None:
    """Record an element's intra-document reference targets (things that must still resolve)."""
    for attr in ("href",):
        value = str(tag.get(attr) or "")
        if value.startswith("#") and len(value) > 1:
            manifest.reference_obligations.add(value[1:])
        elif value:
            manifest.links.add(value)
    for attr in ("for", "aria-labelledby", "aria-controls", "aria-describedby", "headers"):
        value = str(tag.get(attr) or "").strip()
        for ref in value.split():
            if ref:
                manifest.reference_obligations.add(ref)


def _record_atomic_manifest(tag: Tag, manifest: Manifest) -> None:
    """Record the manifest facts of a masked entity (JSON-LD types, script selectors, trackers)."""
    if tag.name == "script":
        manifest.scripts += 1
        script_type = str(tag.get("type") or "").lower()
        text = tag.string or tag.get_text()
        if "ld+json" in script_type and text:
            manifest.jsonld_types |= _jsonld_types(text)
        elif text:  # inline script → selector obligations
            for match in _SELECTOR_LITERAL_RE.finditer(text):
                selector = match.group(1) or match.group(2) or match.group(3)
                if selector:
                    manifest.selector_obligations.add(selector)
    if _is_tracker_img(tag) or tag.name == "noscript":
        manifest.trackers += 1
    if "-" in tag.name:
        manifest.custom_elements.add(tag.name)
    vendor = _vendor_signal(tag)
    if vendor is not None:
        manifest.vendor_hits.add(vendor)


def _jsonld_types(text: str) -> set[str]:
    """The ``@type`` set of a JSON-LD block (parsed, not string-compared — research Tier 3)."""
    import json

    types: set[str] = set()

    def walk(node: object) -> None:
        if isinstance(node, dict):
            value = node.get("@type")
            if isinstance(value, str):
                types.add(value)
            elif isinstance(value, list):
                types.update(v for v in value if isinstance(v, str))
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    try:
        walk(json.loads(text))
    except (ValueError, TypeError):
        # A JSON-LD block we cannot parse is still masked verbatim; we just cannot enumerate its
        # types. Fail-closed preservation does not depend on parsing succeeding.
        pass
    return types


# --- masking ---------------------------------------------------------------------------------
def fence_and_mask(fragment: str) -> MaskResult:
    """Extract load-bearing entities from ``fragment`` and replace each with an opaque token.

    Returns the masked prose-and-tokens fragment, the token→markup map for re-injection, the
    extracted :class:`Manifest`, and the source's class set. Raises :class:`FenceMaskError` if
    the fragment already contains a mask token (a token could then never be told from content).
    """
    if TOKEN_RE.search(fragment):
        raise FenceMaskError("fragment already contains a mask-token sentinel; cannot mask safely")

    soup = BeautifulSoup(f"<{_WRAP}>{fragment}</{_WRAP}>", "html5lib")
    root = soup.find(_WRAP)
    manifest = Manifest()
    original_classes = frozenset(_extract_classes_from_tree(root))
    tokens: dict[str, str] = {}

    def new_token(markup: str) -> str:
        token = _TOKEN.format(n=len(tokens))
        tokens[token] = markup
        return token

    def handle(node: object) -> None:
        if isinstance(node, Comment):
            # Every HTML comment is load-bearing by default (Gutenberg/theme delimiters).
            manifest.comments += 1
            node.replace_with(NavigableString(new_token(f"<!--{node}-->")))
            return
        if isinstance(node, NavigableString):
            _mask_text_payloads(node, new_token, manifest)
            return
        if isinstance(node, Tag):
            _record_reference_obligations(node, manifest)
            if node.get("id"):
                manifest.ids.add(str(node.get("id")))
            if _is_atomic(node):
                _record_atomic_manifest(node, manifest)
                node.replace_with(NavigableString(new_token(str(node))))
                return
            for child in list(node.children):
                handle(child)

    for child in list(root.children):
        handle(child)

    manifest.masked_tokens = len(tokens)
    return MaskResult(
        masked=root.decode_contents(),
        tokens=tokens,
        manifest=manifest,
        original_classes=original_classes,
    )


def _mask_text_payloads(node: NavigableString, new_token, manifest: Manifest) -> None:
    """Replace shortcodes / template tokens inside a text node with tokens (byte-exact restore)."""
    text = str(node)
    if not _TEXT_PAYLOAD_RE.search(text):
        return

    def repl(match: re.Match[str]) -> str:
        literal = match.group(0)
        if literal.startswith("["):
            manifest.shortcodes += 1
        else:
            manifest.template_tokens += 1
        return new_token(literal)

    node.replace_with(NavigableString(_TEXT_PAYLOAD_RE.sub(repl, text)))


# --- re-injection & verification -------------------------------------------------------------
def reinject(masked: str, tokens: dict[str, str]) -> str:
    """Restore every token in ``masked`` to the verbatim markup it stands for.

    Call :func:`verify_reinjection` first in any path that touches a live-bound WIP — this
    function trusts that every token is present exactly once.
    """
    result = masked
    for token, markup in tokens.items():
        result = result.replace(token, markup)
    return result


def verify_reinjection(masked: str, tokens: dict[str, str]) -> VerificationResult:
    """Assert the safety invariant: every token back **exactly once**, re-injection a valid tree.

    Fails (``ok=False``, with a reason) when a token is missing or duplicated, when any mask
    sentinel remains after re-injection, or when the re-injected fragment does not parse to a
    valid tree (structural html5lib errors, or duplicate ids). The caller fails the turn on a
    ``False`` result and leaves the WIP unchanged.
    """
    for token in tokens:
        count = masked.count(token)
        if count == 0:
            return VerificationResult(ok=False, reason=f"mask token {token} was lost")
        if count > 1:
            return VerificationResult(ok=False, reason=f"mask token {token} appears {count} times")

    # A stray sentinel the token map does not know about (the model invented one).
    for match in TOKEN_RE.finditer(masked):
        if match.group(0) not in tokens:
            return VerificationResult(
                ok=False, reason=f"unexpected mask sentinel {match.group(0)} in output"
            )

    reinjected = reinject(masked, tokens)

    leftover = TOKEN_RE.search(reinjected)
    if leftover is not None:
        return VerificationResult(
            ok=False, reason=f"mask sentinel {leftover.group(0)} survived re-injection"
        )

    tree_error = _tree_validity_error(reinjected)
    if tree_error is not None:
        return VerificationResult(ok=False, reason=tree_error)

    return VerificationResult(ok=True, reinjected=reinjected)


def _tree_validity_error(html: str) -> str | None:
    """Return a reason string if ``html`` is not a valid tree, else ``None`` (html5lib parse)."""
    parser = html5lib.HTMLParser(strict=False)
    tree = parser.parseFragment(html, container="div")
    if parser.errors:
        # html5lib records the first structural problem (unbalanced/misnested tags, stray closes).
        (position, code, _data) = parser.errors[0]
        return f"malformed tree: {code} at {position}"

    # Duplicate ids introduced by the rewrite → getElementById returns the wrong node.
    seen: set[str] = set()
    for element in tree.iter():
        element_id = element.get("id") if hasattr(element, "get") else None
        if element_id:
            if element_id in seen:
                return f"duplicate id {element_id!r} in re-injected tree"
            seen.add(element_id)
    return None


# --- the class-emission bound (hard constraint #3) -------------------------------------------
def extract_defined_classes(css: str) -> set[str]:
    """Every class name a stylesheet defines (lexical extraction of ``.class`` selectors).

    Feeds the class-emission bound: generated markup may only use classes the stylesheet already
    defines (or self-contained inline styles). Comments are stripped first so a commented-out
    selector does not count as defined.
    """
    without_comments = re.sub(r"/\*.*?\*/", " ", css, flags=re.DOTALL)
    return set(_CSS_CLASS_RE.findall(without_comments))


def _extract_classes_from_tree(root: Tag) -> set[str]:
    classes: set[str] = set()
    for tag in root.find_all(True):
        classes.update(_classes(tag))
    return classes


def extract_classes(html: str) -> set[str]:
    """Every class present on any element of an HTML fragment."""
    soup = BeautifulSoup(f"<{_WRAP}>{html}</{_WRAP}>", "html5lib")
    return _extract_classes_from_tree(soup.find(_WRAP))


def check_class_emission(
    candidate: str,
    *,
    allowed_classes: set[str],
    original_classes: frozenset[str] | set[str] = frozenset(),
) -> EmissionCheck:
    """Enforce hard constraint #3's emission bound on generated markup.

    Generated markup must style itself with classes the merchant's stylesheet **already defines**
    (``allowed_classes``) or with self-contained inline styles — needing a *new* CSS rule is a bug
    (spec 01 §4.5). A class in ``candidate`` that is neither defined in the stylesheet nor already
    present in the source (``original_classes`` — the model did not invent it) is a violation.
    Inline ``style=`` attributes involve no class, so they never violate.
    """
    candidate_classes = extract_classes(candidate)
    violating = candidate_classes - set(allowed_classes) - set(original_classes)
    return EmissionCheck(ok=not violating, violating_classes=frozenset(violating))


# --- public predicates for the M3 preservation judge -----------------------------------------
# Thin public wrappers over the classification primitives above, so the judge reuses the exact
# taxonomy (same tracker hosts, same vendor prefixes, same tree-validity parser) rather than
# re-deriving a second, drifting copy.
def is_tracker_img(tag: Tag) -> bool:
    """Whether ``tag`` is a tracking pixel dressed as content (known host, or 1×1)."""
    return _is_tracker_img(tag)


def vendor_signal(tag: Tag) -> str | None:
    """The vendor marker (class or attr) if ``tag`` is a vendor widget mount, else ``None``."""
    return _vendor_signal(tag)


def visible_prose(tag: Tag) -> str:
    """The prose text under ``tag`` (script/style/template contents excluded)."""
    return _visible_prose(tag)


def is_atomic(tag: Tag) -> bool:
    """Whether ``tag`` is a load-bearing element the mask replaces wholesale with a token.

    Public for the M3 judge, which must recurse *inside* a masked subtree with the same predicate
    the mask used to draw its boundary (issue #51) — otherwise the two disagree about what is
    load-bearing at exactly the depth where the disagreement is invisible.
    """
    return _is_atomic(tag)


def jsonld_types(text: str) -> set[str]:
    """The ``@type`` set of a JSON-LD block (parsed, never string-compared — research Tier 3)."""
    return _jsonld_types(text)


# The shortcode / template-token pattern, public so the judge can find these payloads nested
# inside a masked subtree (where the mask never walked, because it masked the wrapper whole).
TEXT_PAYLOAD_RE = _TEXT_PAYLOAD_RE
