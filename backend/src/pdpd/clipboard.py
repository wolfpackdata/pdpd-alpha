"""The free path's clipboard package (spec 01 §8b; design 04 §B5).

On the free tier **the user is the publish mechanism**. pdpd does not write to the store, so it
cannot refuse a publish it isn't performing — it hands the merchant the finished description and
tells them exactly where to put it.

That hand-off has one hard requirement, and it is the reason this module exists: the package must
be **the format the connected platform's editor accepts, never rich-text-only**. A rich-text copy
(what a browser puts on the clipboard when you select rendered prose) carries the *words* and
drops everything else — the review widget's script, the size-chart shortcode, the anchor targets,
the structured data. Those are exactly the entities the safety check promises to preserve, so a
rich-text hand-off would quietly break the merchant's page while pdpd told them it was fine.

So the package is the **HTML source**, handed over as plain text, with instructions that put the
merchant's editor into its HTML view before they paste. :func:`package_losses` is the proof
obligation: it re-extracts the manifest from the package content and reports anything the original
carried that the package does not. A package with losses is never handed over as clean.

Pure module — strings in, package out. No DB, no adapter, no network.
"""

from __future__ import annotations

from dataclasses import dataclass

from pdpd.judge.containment import visible_text
from pdpd.judge.manifest import extract_manifest

__all__ = [
    "HTML_SOURCE",
    "ClipboardPackage",
    "PLATFORM_EDITORS",
    "build_clipboard_package",
    "package_losses",
    "rich_text_only",
    "GREYED_HEADLINE",
    "KEEP_WORKING_LABEL",
    "CHECK_LABEL",
]

#: The one format v1.0.0 hands over: the description's HTML source, pasted into the platform
#: editor's HTML view. Named so a future platform whose editor takes Markdown can add its own
#: without the free path having to learn a second shape.
HTML_SOURCE = "html_source"


@dataclass(frozen=True)
class PlatformEditor:
    """How one platform's product editor takes a description, in the merchant's own words."""

    platform: str
    #: Where the description lives, named the way the platform's admin names it.
    field_label: str
    #: The control that switches the editor out of rich text and into HTML.
    html_view_hint: str
    steps: tuple[str, ...]


_SHOPIFY = PlatformEditor(
    platform="shopify",
    field_label="Description",
    html_view_hint='the "< >" button above the Description box',
    steps=(
        "Open this product in your Shopify admin (Products → this product).",
        'Above the Description box, click the "< >" button to switch it to HTML.',
        "Select everything already in the box and paste over it.",
        "Click Save.",
    ),
)

#: Every platform pdpd can hand a description to, keyed by the adapter's platform name.
PLATFORM_EDITORS: dict[str, PlatformEditor] = {"shopify": _SHOPIFY}

_GENERIC = PlatformEditor(
    platform="generic",
    field_label="Description",
    html_view_hint="your editor's HTML or source view",
    steps=(
        "Open this product in your store's admin.",
        "Switch the description editor to its HTML (source) view.",
        "Select everything already in the box and paste over it.",
        "Save the product.",
    ),
)

#: The greyed-preview copy, ruled verbatim in spec 01 §8b.
GREYED_HEADLINE = (
    "Description copied to clipboard, ready to paste into your admin. "
    "Upgrade to a paid subscription to enable publishing from pdpd."
)
#: The two buttons under it (design 04 §B5) — the exact labels the spec rules.
KEEP_WORKING_LABEL = "Keep working on this option"
CHECK_LABEL = "I pasted and launched, now check"


@dataclass(frozen=True)
class ClipboardPackage:
    """What pdpd puts on the clipboard, plus the instructions that make it land correctly.

    ``mime`` is ``text/plain`` on purpose: the content is HTML *source*, and the merchant pastes
    it into an HTML view. Writing it to the clipboard as ``text/html`` would invite the browser
    (and the editor) to re-render it as rich text — the exact lossy path this package exists to
    avoid. ``carries`` is the inventory the package is proven to carry; ``losses`` is empty for
    any package pdpd is willing to hand over.
    """

    format: str
    mime: str
    content: str
    field_label: str
    html_view_hint: str
    instructions: tuple[str, ...]
    carries: tuple[str, ...] = ()
    losses: tuple[str, ...] = ()

    @property
    def lossless(self) -> bool:
        """Whether the package carries every load-bearing entity the description had."""
        return not self.losses


def editor_for(platform: str | None) -> PlatformEditor:
    """The editor profile for a platform name, falling back to generic source-view wording."""
    return PLATFORM_EDITORS.get((platform or "").lower(), _GENERIC)


def rich_text_only(body_html: str) -> str:
    """What a *rich-text* clipboard copy would carry: the visible prose, and nothing else.

    Never handed to a merchant. It exists so the free path's central claim is testable rather
    than asserted: run :func:`package_losses` over this and over the real package, and the
    difference is every entity the safety check promised to preserve.
    """
    return visible_text(body_html)


def package_losses(body_html: str, content: str) -> tuple[str, ...]:
    """Entity keys the description carries that ``content`` does not — the proof obligation.

    Compares the manifests of the original body and the package content on the same identity
    keys the subset assertion uses (:mod:`pdpd.judge.manifest`), so "the package carries
    everything the safety check protects" is checked by the same machinery that decides what
    protection means.
    """
    original = extract_manifest(body_html or "")
    carried = extract_manifest(content or "")
    lost = set(original.entities) - set(carried.entities)
    lost |= {f"link:{h}" for h in original.hyperlinks - carried.hyperlinks}
    lost |= {f"media:{m}" for m in original.media_links - carried.media_links}
    lost |= {f"jsonld:{t}" for t in original.jsonld_types - carried.jsonld_types}
    lost |= {f"#{i}" for i in original.ids - carried.ids}
    return tuple(sorted(lost))


def build_clipboard_package(*, platform: str | None, body_html: str) -> ClipboardPackage:
    """Build the platform-correct clipboard package for one finished description.

    The content is the description's HTML source verbatim — that is what makes it lossless, and
    :func:`package_losses` proves it rather than trusting it.
    """
    editor = editor_for(platform)
    content = body_html or ""
    manifest = extract_manifest(content)
    carries = tuple(
        sorted(
            set(manifest.entities)
            | {f"link:{h}" for h in manifest.hyperlinks}
            | {f"media:{m}" for m in manifest.media_links}
            | {f"jsonld:{t}" for t in manifest.jsonld_types}
        )
    )
    instructions = (
        *editor.steps,
        f'Come back here and choose "{CHECK_LABEL}" — pdpd will read your live page and '
        "confirm the change is really there.",
    )
    return ClipboardPackage(
        format=HTML_SOURCE,
        mime="text/plain",
        content=content,
        field_label=editor.field_label,
        html_view_hint=editor.html_view_hint,
        instructions=instructions,
        carries=carries,
        # Empty by construction *because* the format is HTML source — computed against the source
        # description, not assumed, so a future format that transforms the content still proves it.
        losses=package_losses(body_html, content),
    )
