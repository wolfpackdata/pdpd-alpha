"""The judge's manifest — the identity-keyed inventory the subset assertion runs over.

The preservation judge is not a diff (a diff of an intentional rewrite is all noise). It is an
**inventory**: extract from the original an explicit manifest of load-bearing entities, extract
it again from the candidate, and assert ``manifest(original) ⊆ manifest(candidate)`` — *is
anything that mattered gone?* (judge research §1). Prose churn is invisible to this check
because prose is not in the manifest.

This module produces that manifest. It **reuses the M2 fence-and-mask extractors** — the same
:func:`~pdpd.ai.fence_mask.fence_and_mask` that shields the editing agent — so the judge and the
mask can never disagree about what is load-bearing. What masking records only as *counts*
(scripts, iframes, comments…), the judge needs as *identities* (keyed on ``src`` / a hash of the
normalized source / the byte-exact literal), so each masked entity's markup is re-classified into
a stable **key**. Everything the mask leaves in place (hyperlinks, media links, ids, obligations,
JSON-LD types) is read from the mask's own :class:`~pdpd.ai.fence_mask.Manifest`, plus one light
parse for what masking does not touch: media links, the heading outline, tables, visible-text
length, and the injection scan (``javascript:`` / ``on*``) that catches what the rewrite *gained*.

Masking draws its boundary at a *wrapper*: a mount point or vendor widget is masked together with
its whole subtree, as one atomic token. The judge therefore **recurses inside every token** —
nested scripts, iframes, vendor widgets, comments and shortcodes are first-class manifest members
keyed exactly as they would be at top level, and every attribute *value* inside a masked entity is
manifested too (issue #51). Without that, dropping a script nested in a mount wrapper, or emptying
a mount's own attribute, left the subset assertion satisfied and returned ``pass`` on a page that
would ship broken. The recursion is a property of the manifest, not of the fenced path, so it
holds for candidates that never went through fence-and-mask (M4 judges stored versions on revert).

The polarity is fail-closed: an entity the extractor cannot classify is *protected*, not ignored.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

import html5lib
from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from pdpd.ai import fence_mask
from pdpd.ai.fence_mask import (
    TEXT_PAYLOAD_RE,
    TOKEN_RE,
    FenceMaskError,
    fence_and_mask,
    is_atomic,
    is_tracker_img,
    jsonld_types,
    vendor_signal,
    visible_prose,
)

__all__ = [
    "Entity",
    "JudgeManifest",
    "ManifestError",
    "extract_manifest",
    "candidate_tree_error",
    "introduced_executable",
    "is_affiliate_link",
    "HARD",
    "SOFT",
]

# html5lib parse-error codes that are benign tokenizer noise, not structural breakage: an
# unescaped ``&`` in a URL (``expected-named-entity``), stray codepoints, attribute-level quirks.
# Browsers recover from these without moving anything — they are NOT the site-breakers the
# malformed-tree check exists to catch (a dropped ``</div>`` that swallows the page, foster-
# parented nesting, a stray end tag). Everything *not* in this set is treated as structural.
_BENIGN_PARSE_CODES = frozenset(
    {
        "expected-named-entity",
        "named-entity-without-semicolon",
        "numeric-entity-without-semicolon",
        "invalid-codepoint",
        "invalid-numeric-entity",
        "illegal-codepoint-for-numeric-entity",
        "invalid-codepoint-in-attribute",
        "duplicate-attribute",
        "invalid-character-in-attribute-name",
        "attributes-in-end-tag",
        "self-closing-flag-on-end-tag",
        "unexpected-character-after-solidus-in-tag",
        "expected-doctype-but-got-chars",
        "expected-doctype-but-got-start-tag",
        "expected-doctype-but-got-eof",
    }
)

# When an entity is lost, is that a hard fail (blocks) or a soft fail (warns)? Set at extraction
# so original and candidate agree on the stakes of every key.
HARD = "hard"
SOFT = "soft"

# The wrapper element fragments are parsed inside, mirroring fence_mask so a leading <script> or
# other head-level element keeps document order instead of being foster-parented into <head>.
_WRAP = "pdpdjudgeroot"

# An attribute value longer than this is keyed by hash rather than verbatim (inline JSON in a
# ``data-*``, svg path data), so the manifest keys and the Preservation Report stay readable.
_ATTR_VALUE_HASH_OVER = 120

# Key stand-in for a hook attribute with no value (``<div data-reviews>``). Angle brackets keep it
# unforgeable by a real attribute value, which HTML parsing would never yield here.
_PRESENT = "<present>"

# Media elements whose source URLs are the "media links" of the ruled remit (image/media links).
# iframe/video/audio/object/embed are Tier-0 *entities* (masked, hard) — handled there, not here.
_MEDIA_TAGS = ("img", "source", "picture")
_MEDIA_URL_ATTRS = ("src", "srcset", "data-src", "poster")

# Non-``data-*`` attributes that act as a JS mount hook on an element the mask leaves in place
# (issue #53). ``aria-labelledby`` names another element and is a real wiring attribute;
# ``aria-label`` is deliberately **excluded** — it is a human-readable label that an ordinary
# prose rewrite legitimately rephrases, so keying it would fail clean rewrites. ``id`` is
# excluded for the reason given in :func:`_hook_entities`.
_HOOK_ATTRS = ("aria-labelledby", "aria-controls")

# Inline event-handler attributes and the javascript: scheme — executable surface the rewrite must
# never *introduce* (the BigCommerce unescaped-description threat; risk research §3, §BigCommerce).
_ON_HANDLER_RE = re.compile(r"^on[a-z]+$", re.IGNORECASE)
_JS_SCHEME_RE = re.compile(r"^\s*javascript:", re.IGNORECASE)

# A hyperlink that carries tracking or affiliate value — dropping it is directly lost revenue, so
# its loss is a hard fail (unlike a plain outbound link, whose loss merely warns). Deliberately
# specific tokens; over-matching a plain link into "affiliate" only over-protects (the safe way).
_AFFILIATE_MARKERS = (
    "utm_",
    "?tag=",
    "&tag=",
    "affiliate",
    "clickid",
    "irclickid",
    "cjevent",
    "shareasale.com",
    "awin1.com",
    "go.skimresources",
    "amzn.to",
    "rstyle.me",
    "sovrn",
    "?ref=",
    "&ref=",
)


class ManifestError(ValueError):
    """The fragment cannot be analysed for a manifest (e.g. it carries a raw mask sentinel)."""


@dataclass(frozen=True)
class Entity:
    """One load-bearing entity, keyed by a stable identity for the subset assertion.

    ``key`` is what the subset compares on (identical key in original and candidate = survived).
    ``kind`` is the taxonomy class (for the report's grouping and the golden set's assertions);
    ``severity`` is :data:`HARD` / :data:`SOFT` when this entity is *lost*; ``detail`` is the
    human-facing identity (a ``src``, a vendor marker, the shortcode literal).
    """

    key: str
    kind: str
    severity: str
    detail: str
    executable: bool = False


@dataclass
class JudgeManifest:
    """The identity-keyed inventory of one PDP body (original or candidate)."""

    entities: dict[str, Entity] = field(default_factory=dict)
    #: How many times each key occurs. The subset assertion is **multiplicity-aware** (issue #51):
    #: two mounts sharing one ``data-app`` value share one key, so a plain set subset called
    #: emptying *one* of them a pass. ``counts`` makes "two of these existed, one came back" a
    #: detectable loss. Keys sourced from the mask's own sets (JSON-LD types, links, media) are
    #: inherently set-valued and always count 1, so their behaviour is unchanged.
    counts: dict[str, int] = field(default_factory=dict)
    ids: frozenset[str] = frozenset()
    classes: frozenset[str] = frozenset()
    reference_obligations: frozenset[str] = frozenset()
    selector_obligations: frozenset[str] = frozenset()
    jsonld_types: frozenset[str] = frozenset()
    hyperlinks: frozenset[str] = frozenset()
    media_links: frozenset[str] = frozenset()
    heading_outline: tuple[str, ...] = ()
    table_count: int = 0
    visible_text_len: int = 0
    has_new_executable_scan: bool = True

    def resolvable_targets(self) -> set[str]:
        """The set an intra-document reference can resolve against: ids and (``.class``) classes."""
        targets: set[str] = set(self.ids)
        targets |= {f".{c}" for c in self.classes}
        targets |= {f"#{i}" for i in self.ids}
        return targets


def _sha(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]


def _first_tag(markup: str) -> Tag | None:
    soup = BeautifulSoup(f"<{_WRAP}>{markup}</{_WRAP}>", "html5lib")
    root = soup.find(_WRAP)
    return root.find(True) if root is not None else None


def _vendor_name(marker: str) -> str:
    """A merchant-recognisable brand name for a vendor marker (for the business consequence)."""
    m = marker.lower()
    table = {
        "jdgm": "Judge.me",
        "judgeme": "Judge.me",
        "yotpo": "Yotpo",
        "loox": "Loox",
        "okendo": "Okendo",
        "oke": "Okendo",
        "stamped": "Stamped",
        "spr-": "Shopify Product Reviews",
        "klaviyo": "Klaviyo",
        "rebuy": "Rebuy",
        "rivyo": "Rivyo",
        "growave": "Growave",
        "junip": "Junip",
        "fera": "Fera",
        "elementor": "Elementor",
    }
    for prefix, name in table.items():
        if m.startswith(prefix) or prefix in m:
            return name
    return marker


def _tracker_name(src: str) -> str:
    s = src.lower()
    if "facebook" in s or "/tr?" in s or "fbevents" in s:
        return "Meta (Facebook) tracking pixel"
    if "google-analytics" in s or "googletagmanager" in s or "googleadservices" in s:
        return "Google Analytics / Ads tag"
    if "klaviyo" in s:
        return "Klaviyo pixel"
    if "criteo" in s:
        return "Criteo tag"
    if "hotjar" in s:
        return "Hotjar tag"
    if "tiktok" in s:
        return "TikTok pixel"
    if "pinterest" in s:
        return "Pinterest tag"
    if "bing" in s:
        return "Microsoft (Bing) tag"
    return "tracking pixel"


def _classify_element(tag: Tag, markup: str) -> Entity | None:
    """Key one load-bearing *element* into a subset-comparable :class:`Entity`.

    Returns ``None`` for a JSON-LD script — its ``@type`` set is asserted per type instead (see
    :func:`_jsonld_entities`), so the block is not double-counted on its serialized bytes.
    """
    name = tag.name

    if name == "script":
        script_type = str(tag.get("type") or "").lower()
        if "ld+json" in script_type:
            return None  # JSON-LD is asserted per @type from the mask manifest, not here.
        src = str(tag.get("src") or "").strip()
        if src:
            return Entity(
                key=f"script:src:{src}",
                kind="script",
                severity=HARD,
                detail=src,
                executable=True,
            )
        body = tag.string or tag.get_text() or ""
        return Entity(
            key=f"script:inline:{_sha(body)}",
            kind="script",
            severity=HARD,
            detail="inline script",
            executable=True,
        )

    if name == "noscript":
        return Entity(
            key=f"noscript:{_sha(markup)}",
            kind="noscript",
            severity=HARD,
            detail="tracking-pixel fallback",
            executable=True,
        )

    if is_tracker_img(tag):
        src = str(tag.get("src") or "").strip()
        key = f"tracker:{src}" if src else f"tracker:{_sha(markup)}"
        return Entity(
            key=key, kind="tracker_pixel", severity=HARD, detail=_tracker_name(src), executable=True
        )

    if name in ("iframe", "object", "embed", "video", "audio", "source"):
        loc = str(tag.get("src") or tag.get("data") or "").strip()
        key = f"{name}:{loc}" if loc else f"{name}:{_sha(markup)}"
        return Entity(
            key=key, kind=name, severity=HARD, detail=(loc or f"{name} embed"), executable=True
        )

    if name == "style":
        return Entity(
            key=f"style:{_sha(markup)}", kind="style", severity=HARD, detail="scoped <style> block"
        )

    marker = vendor_signal(tag)
    if marker is not None:
        return Entity(
            key=f"vendor:{marker}",
            kind="vendor_hook",
            severity=HARD,
            detail=_vendor_name(marker),
        )

    if "-" in name:  # custom element — cheap, exact, high-signal
        return Entity(key=f"custom:{name}", kind="custom_element", severity=HARD, detail=name)

    # An empty mount point carrying a JS hook (id / data-* / aria) but no prose.
    hook = str(tag.get("id") or "")
    if not hook:
        for attr in tag.attrs:
            if attr.startswith("data-") or attr.startswith("aria"):
                hook = attr
                break
    detail = f"#{hook}" if tag.get("id") else hook
    return Entity(
        key=f"mount:{hook or _sha(markup)}",
        kind="mount_point",
        severity=HARD,
        detail=detail or "app mount point",
    )


def _jsonld_entities(tag: Tag) -> list[Entity]:
    """One hard entity per ``@type`` of a JSON-LD script (top-level *or* nested in a mount)."""
    if tag.name != "script" or "ld+json" not in str(tag.get("type") or "").lower():
        return []
    text = tag.string or tag.get_text() or ""
    return [
        Entity(key=f"jsonld:{jtype}", kind="jsonld_type", severity=HARD, detail=jtype)
        for jtype in jsonld_types(text)
    ]


def _text_payload_entities(text: str) -> list[Entity]:
    """Shortcode / template-token entities found in a text node's literal content."""
    entities: list[Entity] = []
    for match in TEXT_PAYLOAD_RE.finditer(text):
        literal = match.group(0)
        if literal.startswith("["):
            entities.append(
                Entity(key=f"shortcode:{literal}", kind="shortcode", severity=HARD, detail=literal)
            )
        else:
            entities.append(
                Entity(
                    key=f"template:{literal}",
                    kind="template_token",
                    severity=HARD,
                    detail=literal,
                )
            )
    return entities


def _subtree_path(node: Tag, root: Tag) -> str:
    """``node``'s tag-name path relative to the masked ``root`` (e.g. ``svg>circle``)."""
    parts = [node.name]
    parent = node.parent
    while parent is not None and parent is not root:
        parts.append(parent.name)
        parent = parent.parent
    return ">".join(reversed(parts))


def _nested_entities(root: Tag) -> list[Entity]:
    """Every load-bearing entity nested *inside* a masked entity's subtree (issue #51).

    ``fence_and_mask`` masks a wrapper and its **whole subtree** as one atomic token, and the
    judge used to key that token on the wrapper alone (a ``mount_point`` on its hook, a
    ``vendor_hook`` on its marker). Anything nested inside — a script, an iframe, a second vendor
    widget, a theme delimiter — was therefore invisible to ``manifest(original) ⊆ manifest(new)``,
    so dropping it returned **pass** on a page that would ship broken.

    This walk makes those nested entities **first-class manifest members**, keyed exactly as they
    would be at top level, so the subset assertion catches their loss at any depth — and it does
    so whether or not the candidate ever went through fence-and-mask (M4 judges stored versions).
    """
    entities: list[Entity] = []
    for node in root.descendants:
        if isinstance(node, Comment):
            inner = str(node).strip()
            entities.append(
                Entity(key=f"comment:{inner}", kind="comment", severity=HARD, detail=inner)
            )
        elif isinstance(node, NavigableString):
            # ``script``/``style`` bodies are keyed by their own hash already, and a ``{{`` inside
            # minified JS is not a template token — manifesting it would only add noise.
            #
            # ``<template>`` is deliberately **not** in that skip list. It is in the mask's own
            # ``_ATOMIC_TAGS``, and it is exactly where a theme's Liquid/Handlebars row templates
            # live, so its body is the *most* template-token-dense place on a PDP. Skipping it made
            # emptying a ``<template>`` body — nested in a mount or at top level — return ``pass``
            # with an empty finding list.
            if node.find_parent(("script", "style")) is None:
                entities.extend(_text_payload_entities(str(node)))
        elif isinstance(node, Tag):
            entities.extend(_jsonld_entities(node))
            # The mask's own boundary predicate, applied at depth — so the judge and the mask
            # cannot disagree about what is load-bearing inside a wrapper.
            if is_atomic(node):
                entity = _classify_element(node, str(node))
                if entity is not None:
                    entities.append(entity)
            # Structural floor. A wrapper that carries a hook is keyed ``mount:<hook>``, which is
            # blind to its subtree, and the rules above only see nodes that are atomic, JSON-LD or
            # a text payload. A child that is none of those — ``<circle/>`` in an inline ``<svg>``,
            # a bare ``<tr>`` in a row template — could be deleted with every manifest key intact.
            # One entity per descendant element, keyed on its tag-name path, closes that floor:
            # a *dropped* subtree element loses its key, while an *added* one only adds a key (the
            # subset stays satisfied), so enrichment inside a widget is still a pass.
            path = _subtree_path(node, root)
            entities.append(
                Entity(
                    key=f"nested:{path}",
                    kind="nested_element",
                    severity=HARD,
                    detail=path,
                )
            )
    return entities


def _attr_value_entities(root: Tag) -> list[Entity]:
    """One hard entity per non-empty attribute *value* inside a masked entity (issue #51).

    Keying a mount on its hook alone made ``data-config="prod-123"`` → ``data-config=""`` a
    **pass**: the hook survived, so the subset held, while the app it configures broke. Everything
    inside a masked token is markup the mask guarantees comes back verbatim, so asserting its
    attribute values is the narrowest rule that makes an emptied/rewritten value a detectable
    loss. The rule is deliberately scoped to masked entities — attributes on ordinary prose
    elements churn legitimately in a rewrite and are **not** manifested here.
    """
    entities: list[Entity] = []
    tags = [root, *(d for d in root.descendants if isinstance(d, Tag))]
    for tag in tags:
        for name, raw in tag.attrs.items():
            value = " ".join(raw) if isinstance(raw, list) else str(raw)
            value = value.strip()
            if not value:
                continue
            # A payload-length value (inline JSON in a data-*, an svg path) is keyed by hash so
            # the manifest and the Preservation Report stay readable.
            keyed = value if len(value) <= _ATTR_VALUE_HASH_OVER else f"sha256:{_sha(value)}"
            entities.append(
                Entity(
                    key=f"attrval:{name}={keyed}",
                    kind="attr_value",
                    severity=HARD,
                    detail=f'{name}="{keyed}"',
                )
            )
    return entities


def _token_parts(markup: str) -> tuple[Entity | None, Tag | None]:
    """A masked token's own :class:`Entity` and its parsed root tag (``None`` for text payloads).

    ``fence_and_mask`` masks a comment, a shortcode/template literal, or a tag; this keys the
    token itself. The tag comes back so the caller can recurse into the subtree without a second
    html5lib parse.
    """
    stripped = markup.strip()

    # Tier 2 — non-HTML payloads that must survive byte-exact. No subtree to recurse into.
    if stripped.startswith("<!--"):
        inner = (stripped[4:-3] if stripped.endswith("-->") else stripped[4:]).strip()
        return Entity(key=f"comment:{inner}", kind="comment", severity=HARD, detail=inner), None
    if stripped.startswith("["):
        entity = Entity(
            key=f"shortcode:{stripped}", kind="shortcode", severity=HARD, detail=stripped
        )
        return entity, None
    if stripped.startswith("{{") or stripped.startswith("%%"):
        entity = Entity(
            key=f"template:{stripped}", kind="template_token", severity=HARD, detail=stripped
        )
        return entity, None

    tag = _first_tag(markup)
    if tag is None:
        # Unclassifiable masked content → fail closed: protect it as an opaque hard entity.
        opaque = Entity(key=f"opaque:{_sha(stripped)}", kind="unknown", severity=HARD, detail="")
        return opaque, None

    return _classify_element(tag, markup), tag


def _classify_atomic_token(markup: str) -> Entity | None:
    """The single :class:`Entity` a masked token is keyed on (the wrapper, not its contents).

    Kept as the tier-2 triage entry point, which fingerprints one token's markup at a time. The
    subset assertion uses :func:`_entities_for_token` instead — it must also see what is *inside*.
    """
    return _token_parts(markup)[0]


def _owner_scoped(owner_key: str, entities: list[Entity]) -> list[Entity]:
    """Owner-scoped duplicates of ``entities``, keyed by their owning wrapper's identity (#54).

    Entity *mis-attachment*: a config block or nested script that is **moved or swapped between
    owners** — two vendor widgets exchanging their config blocks, a config re-parented to a
    different mount — is not detected by the plain subset, because nothing is *lost*: every entity
    is still present on the page, just under a different owner, so its plain key still appears in
    the candidate. Keying each inside-a-wrapper entity *additionally* by its owner's identity closes
    the gap: a re-parented entity now reads as **(loss at old owner, addition at new owner)** — the
    old ``owned:<old>::<entity>`` key vanishes (a detectable loss) while the new one only adds
    (the subset stays satisfied for it).

    This is strictly **additive**: the plain keys are emitted unchanged alongside these, so the
    existing subset assertion is never weakened — owner-scoping only *adds* detection. It is defense
    in depth: on the fenced path the model cannot re-parent a masked entity (its markup is restored
    by verbatim token replacement), so this guards future non-fenced surfaces and hand-built
    candidates (M4 stored versions) that never went through fence-and-mask.
    """
    scoped: list[Entity] = []
    for entity in entities:
        scoped.append(
            Entity(
                key=f"owned:{owner_key}::{entity.key}",
                kind=entity.kind,
                severity=entity.severity,
                detail=f"{entity.detail} (under {owner_key})",
                executable=entity.executable,
            )
        )
    return scoped


def _entities_for_token(markup: str) -> list[Entity]:
    """Every manifest entity a single masked token stands for — the wrapper *and* its contents.

    ``fence_and_mask`` hands back one token per load-bearing entity; this expands that token into
    the full set of entities the subset assertion must see: the entity itself, its JSON-LD types,
    every load-bearing thing nested inside its subtree, and every attribute value it carries — plus,
    for the things *inside* the wrapper, an owner-scoped key so a re-parented entity is detected
    (issue #54).
    """
    root_entity, tag = _token_parts(markup)
    entities: list[Entity] = [] if root_entity is None else [root_entity]
    if tag is not None:
        inside = _jsonld_entities(tag) + _nested_entities(tag) + _attr_value_entities(tag)
        entities.extend(inside)
        # Owner-scoped keys for everything nested inside this wrapper (additive; issue #54). Keyed
        # off the wrapper's own stable identity — which for a masked entity comes back verbatim, so
        # the owner key is stable under an honest rewrite and only a genuine re-parenting moves it.
        if root_entity is not None:
            entities.extend(_owner_scoped(root_entity.key, inside))
    return entities


def is_affiliate_link(url: str) -> bool:
    """Whether a hyperlink carries tracking/affiliate value (its loss is a hard fail)."""
    low = url.lower()
    return any(marker in low for marker in _AFFILIATE_MARKERS)


def _is_inside_atomic(tag: Tag, root: Tag) -> bool:
    """Whether ``tag`` sits inside a subtree the mask takes wholesale (already keyed elsewhere)."""
    parent = tag.parent
    while parent is not None and parent is not root:
        if isinstance(parent, Tag) and is_atomic(parent):
            return True
        parent = parent.parent
    return False


def _hook_entities(tag: Tag) -> list[Entity]:
    """One hard entity per JS-hook attribute on an *unmasked* element (issue #53).

    ``fence_and_mask`` only masks a hooked element when it carries **no visible prose** — a
    wrapper that holds both a hook and prose is prose, and its contents are the rewriter's to
    edit. That is the right masking boundary, but it left the element itself keyed on *nothing*:
    it produced zero mask tokens, so the subset assertion never saw it, and stripping
    ``data-widget="reviews"`` off a visible "Customer reviews load here." block — or deleting the
    block outright — returned ``pass`` on a page whose app would no longer mount.

    Unlike everything in :func:`_nested_entities`, this element is **editable**, so the rule is
    deliberately the narrowest one that closes the hole: key the *hooks*, never the contents. A
    rewrite may rephrase every word inside the wrapper and still hold the key; only dropping or
    emptying the hook itself is a loss. ``id`` is excluded — an unreferenced id is not a mount
    hook, ids that matter are already asserted through ``reference_obligations`` and
    ``selector_obligations``, and heading ids churn legitimately in an ordinary rewrite.
    """
    entities: list[Entity] = []
    for name, raw in tag.attrs.items():
        if not (name.startswith("data-") or name in _HOOK_ATTRS):
            continue
        value = " ".join(raw) if isinstance(raw, list) else str(raw)
        value = value.strip()
        # A *valueless* hook is still a hook. ``[data-reviews]`` presence selectors and boolean
        # theme attributes (``<details data-collapsible data-section-id>``) mount apps on the
        # attribute's presence alone, so skipping empty values keyed them on nothing and left the
        # exact hole #53 closes — stripping the hook, or deleting the whole wrapper, passed
        # silently whenever the wrapper carried prose. ``_PRESENT`` keys presence itself, so
        # ``data-x`` → (gone) is a loss while ``data-x`` → ``data-x="1"`` is not (the key changes,
        # which fails closed — the safe direction).
        keyed = (
            _PRESENT
            if not value
            else (value if len(value) <= _ATTR_VALUE_HASH_OVER else f"sha256:{_sha(value)}")
        )
        entities.append(
            Entity(
                key=f"hook:{name}={keyed}",
                kind="hooked_wrapper",
                severity=HARD,
                detail=f'{name}="{keyed}"',
            )
        )
    return entities


def _parse_light(
    fragment: str,
) -> tuple[frozenset[str], tuple[str, ...], int, int, bool, list[Entity]]:
    """One extra parse for what masking does not record: media links, headings, tables, text len,
    whether the candidate introduced executable surface (a ``javascript:`` url or ``on*``), and
    the JS hooks carried by elements the mask leaves in place (issue #53)."""
    soup = BeautifulSoup(f"<{_WRAP}>{fragment}</{_WRAP}>", "html5lib")
    root = soup.find(_WRAP)

    media: set[str] = set()
    headings: list[str] = []
    tables = 0
    introduced_executable = False
    hooks: list[Entity] = []

    for tag in root.find_all(True):
        name = tag.name
        # Hooks on unmasked elements. Atomic elements and everything inside an atomic subtree are
        # already keyed by the token walk (``mount:`` / ``attrval:`` / ``nested:``), so this is
        # the exact complement of that walk — no key is emitted twice.
        if not is_atomic(tag) and not _is_inside_atomic(tag, root):
            hooks.extend(_hook_entities(tag))
        # Media links — image/media source urls, excluding tracker pixels (Tier-0 entities).
        if name in _MEDIA_TAGS and not is_tracker_img(tag):
            for attr in _MEDIA_URL_ATTRS:
                value = str(tag.get(attr) or "").strip()
                if value:
                    # srcset carries several comma-separated candidates.
                    for part in value.split(","):
                        url = part.strip().split(" ")[0]
                        if url:
                            media.add(url)
        if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            text = " ".join(tag.get_text().split())
            if text:
                headings.append(f"{name}:{text}")
        if name == "table":
            tables += 1
        # Injection surface the rewrite must never gain (both-directions check).
        for attr in tag.attrs:
            if _ON_HANDLER_RE.match(attr):
                introduced_executable = True
            if attr in ("href", "src", "action", "formaction"):
                if _JS_SCHEME_RE.match(str(tag.get(attr) or "")):
                    introduced_executable = True

    visible_len = len(visible_prose(root))
    return frozenset(media), tuple(headings), tables, visible_len, introduced_executable, hooks


def extract_manifest(fragment: str) -> JudgeManifest:
    """Extract the identity-keyed load-bearing inventory of a PDP body.

    Runs the M2 :func:`~pdpd.ai.fence_mask.fence_and_mask` extractor (so the taxonomy is shared),
    keys every masked entity by identity, folds in the ids/obligations/JSON-LD/hyperlinks the mask
    records in place, and does one light parse for media links, the heading outline, tables,
    visible-text length, and the injection scan. Raises :class:`ManifestError` if the fragment
    cannot be masked (e.g. it already carries a mask sentinel — itself a red flag, failed closed
    by the caller).
    """
    if TOKEN_RE.search(fragment):
        raise ManifestError("fragment carries a raw mask sentinel; cannot analyse safely")

    try:
        mask = fence_and_mask(fragment)
    except FenceMaskError as exc:  # pragma: no cover - guarded by the check above
        raise ManifestError(str(exc)) from exc

    entities: dict[str, Entity] = {}
    counts: dict[str, int] = {}
    for markup in mask.tokens.values():
        # One token can stand for many entities: the masked wrapper plus everything nested inside
        # its subtree and every attribute value it carries (issue #51).
        for entity in _entities_for_token(markup):
            entities[entity.key] = entity
            counts[entity.key] = counts.get(entity.key, 0) + 1

    # JSON-LD — asserted per @type (parsed, never string-compared; research Tier 3). Losing a
    # Product/Offer/AggregateRating type is a silent SERP regression, so each type is a hard entity.
    for jtype in mask.manifest.jsonld_types:
        entities[f"jsonld:{jtype}"] = Entity(
            key=f"jsonld:{jtype}", kind="jsonld_type", severity=HARD, detail=jtype
        )

    # Hyperlinks — the mask records a-hrefs (non-anchor) as links. Affiliate/tracking links are
    # hard on loss (lost revenue); plain outbound links are soft.
    hyperlinks = frozenset(mask.manifest.links)
    for href in hyperlinks:
        if is_affiliate_link(href):
            entities[f"link:{href}"] = Entity(
                key=f"link:{href}",
                kind="affiliate_link",
                severity=HARD,
                detail=href,
            )
        else:
            entities[f"link:{href}"] = Entity(
                key=f"link:{href}", kind="hyperlink", severity=SOFT, detail=href
            )

    media_links, heading_outline, table_count, visible_len, _introduced, hooks = _parse_light(
        fragment
    )

    # Issue #53 — JS hooks on elements the mask leaves in place (a wrapper carrying both a hook
    # and visible prose). Counted like the token-sourced entities, so two wrappers sharing one
    # hook value are two obligations and dropping one of them is a loss.
    for entity in hooks:
        entities[entity.key] = entity
        counts[entity.key] = counts.get(entity.key, 0) + 1

    for url in media_links:
        entities[f"media:{url}"] = Entity(
            key=f"media:{url}", kind="media_link", severity=SOFT, detail=url
        )

    # Set-sourced keys (JSON-LD types, links, media) are inherently single-valued: they arrive from
    # the mask as sets, so their count is 1 and the multiplicity check degrades to the old subset.
    for key in entities:
        counts.setdefault(key, 1)

    return JudgeManifest(
        entities=entities,
        counts=counts,
        ids=frozenset(mask.manifest.ids),
        classes=frozenset(mask.original_classes),
        reference_obligations=frozenset(mask.manifest.reference_obligations),
        selector_obligations=frozenset(mask.manifest.selector_obligations),
        jsonld_types=frozenset(mask.manifest.jsonld_types),
        hyperlinks=hyperlinks,
        media_links=media_links,
        heading_outline=heading_outline,
        table_count=table_count,
        visible_text_len=visible_len,
    )


def introduced_executable(fragment: str) -> bool:
    """Whether ``fragment`` carries a ``javascript:`` url or an ``on*`` handler (injection scan)."""
    _media, _headings, _tables, _len, executable, _hooks = _parse_light(fragment)
    return executable


def candidate_tree_error(html: str) -> str | None:
    """A reason string if ``html`` is *structurally* broken, else ``None``.

    The site-breakers of research §3: unbalanced tags (a dropped ``</div>`` that swallows the rest
    of the theme's page), invalid nesting that the parser foster-parents elsewhere, a stray end
    tag, and duplicate ids (so ``getElementById`` returns the wrong node). Benign tokenizer noise
    — an unescaped ``&`` in a URL, odd codepoints — is **not** malformed: browsers recover from it
    without moving anything, so flagging it would hard-fail nearly every real store spuriously.
    """
    parser = html5lib.HTMLParser(strict=False)
    tree = parser.parseFragment(html, container="div")
    for position, code, _data in parser.errors:
        if code not in _BENIGN_PARSE_CODES:
            return f"malformed tree: {code} at {position}"

    seen: set[str] = set()
    for element in tree.iter():
        element_id = element.get("id") if hasattr(element, "get") else None
        if element_id:
            if element_id in seen:
                return f"duplicate id {element_id!r} in candidate tree"
            seen.add(element_id)
    return None


# Kept importable for callers that want the raw fence-mask module (the judge's shared extractor).
_fence_mask = fence_mask
