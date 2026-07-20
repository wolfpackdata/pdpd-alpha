"""The containment primitive (spec 01 §7; spec 04 §2/§5; summary 01 R5).

One mechanism, three jobs — all resting on a single question:

    *Does the normalized mapped-field text appear in the normalized rendered public page?*

1. **Page-builder detection & refusal** (mapping time / pre-publish): containment fails while
   the page carries other body copy → the merchant's page is rendered by a builder (or a
   headless storefront), so a write pdpd makes to the mapped field would never show. Refuse to
   publish; name the builder if we can (:mod:`pdpd.judge.builders`); route to the free path.
2. **Free-tier paste verification** (§8) — the same containment check confirms a merchant's
   manual paste landed. (The primitive; the free-flow wiring is a later unit.)
3. **Silent-publish-failure detection** (paid read-back): after a field write, re-read the
   public page and re-run containment — the platform itself can drop or mangle what the API
   accepted (spec 04 §5). Not contained on read-back → the write silently failed.

The two refusals are kept **distinct and never conflated**: a *page builder* owns the body
(named, routed to the paste path); a *headless* storefront renders in the browser and simply
*cannot be verified* ("we can't verify this page") — different cause, different wording.

Thresholds are **normalized and fuzzy** and live in :class:`ContainmentConfig` so they are
tunable. The defaults here are placeholders: real-store tuning against the live test
storefronts is a go-live task, and the tuned values get frozen into regression fixtures
(spec 09 §3).

Pure module — HTML in, verdict out, no DB / model / network — so the matrix is unit-testable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from bs4 import BeautifulSoup, Comment, NavigableString

from pdpd.judge.builders import UNRECOGNIZED_BUILDER, BuilderDetection, detect_builder

__all__ = [
    "ContainmentConfig",
    "DEFAULT_CONFIG",
    "Phase",
    "Determination",
    "ContainmentResult",
    "ContainmentAssessment",
    "DeltaResult",
    "normalize_text",
    "visible_text",
    "text_containment",
    "tail_containment",
    "delta_containment",
    "is_headless",
    "assess_publish_containment",
]

_DROP_TAGS = ("script", "style", "noscript", "template", "head")
_WHITESPACE_RE = re.compile(r"\s+")
_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)

#: SPA root-mount ids: an empty element with one of these ids is the tell of a client-rendered
#: storefront (React ``root``/``__next``, Nuxt ``__nuxt``, Gatsby ``___gatsby``, Vue ``q-app``).
_SPA_ROOT_IDS = frozenset(
    {"root", "__next", "app", "__nuxt", "___gatsby", "q-app", "svelte", "__remix"}
)
_BUNDLE_RE = re.compile(r"(bundle|runtime|chunk|vendors?|app|main)[.\-\w]*\.js", re.IGNORECASE)


@dataclass(frozen=True)
class ContainmentConfig:
    """Tunable thresholds for the containment primitive.

    Defaults are placeholders — real-store tuning is a go-live task, then frozen into regression
    fixtures (spec 09 §3). ``match_threshold`` is the fraction of the needle's word-shingles that
    must be found in the page for it to count as contained.
    """

    shingle_size: int = 3
    match_threshold: float = 0.85
    #: A needle whose normalized form is shorter than this is matched by exact substring rather
    #: than by fuzzy shingles (too few tokens for a stable ratio).
    min_shingle_chars: int = 24
    #: Visible prose at/under this many chars, with an SPA/bundle tell, reads as headless.
    headless_min_prose_chars: int = 40
    #: At pre-publish, this much *other* visible prose (with our text absent) means someone else
    #: owns the body — a builder refusal even when no named signature matched.
    other_copy_floor: int = 80
    #: The share of a value's shingles :func:`tail_containment` measures on their own. A clipboard
    #: paste fails at the *end*, and a loss whole-value containment shrugs off is a large miss once
    #: only the tail is in view.
    tail_fraction: float = 0.25
    #: A value with fewer shingles than this has no meaningful tail — whole-value containment
    #: already covers it, so :func:`tail_containment` falls back rather than measure noise.
    min_tail_shingles: int = 8
    strip_punctuation: bool = True


DEFAULT_CONFIG = ContainmentConfig()


class Phase(StrEnum):
    """Which of the containment jobs is asking.

    The same not-contained signal means different things by phase: *before* a write it means a
    builder/headless page owns the body (refuse); *after* a write it means the platform dropped
    what we stored (silent publish failure).
    """

    PRE_PUBLISH = "pre_publish"  # mapping time / before write — builder detection
    READ_BACK = "read_back"  # after write — silent-publish-failure detection


class Determination(StrEnum):
    """The mutually exclusive outcomes of a containment assessment."""

    CONTAINED = "contained"  # mapped text verified on the live page
    HEADLESS_REFUSAL = "headless_refusal"  # client-rendered storefront — cannot verify
    BUILDER_REFUSAL = "builder_refusal"  # a page builder owns the body — route to free path
    NOT_CONTAINED = "not_contained"  # not found, no builder/headless cause (silent failure)


# --- normalization & fuzzy containment ----------------------------------------------------


def visible_text(html: str) -> str:
    """The rendered visible prose of an HTML fragment or page — script/style/head stripped."""
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(list(_DROP_TAGS)):
        tag.decompose()
    parts: list[str] = []
    for node in soup.descendants:
        if isinstance(node, NavigableString) and not isinstance(node, Comment):
            parts.append(str(node))
    return " ".join(parts)


def normalize_text(text: str, *, strip_punctuation: bool = True) -> str:
    """Casefold, optionally drop punctuation, collapse whitespace — the comparison currency."""
    text = text.casefold()
    if strip_punctuation:
        text = _PUNCT_RE.sub(" ", text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def _normalized_tokens(raw: str, config: ContainmentConfig) -> list[str]:
    """HTML-strip, normalize, and tokenize a value into comparison words."""
    normalized = normalize_text(visible_text(raw), strip_punctuation=config.strip_punctuation)
    return normalized.split()


def _shingles(tokens: list[str], size: int) -> list[str]:
    if not tokens:
        return []
    if len(tokens) < size:
        return [" ".join(tokens)]
    return [" ".join(tokens[i : i + size]) for i in range(len(tokens) - size + 1)]


@dataclass(frozen=True)
class ContainmentResult:
    """The raw containment measurement between a needle and a haystack."""

    contained: bool
    ratio: float  # fraction of the needle present in the haystack (0..1)
    needle_len: int  # normalized needle length in chars (0 → nothing to check)


def text_containment(
    needle: str, haystack: str, config: ContainmentConfig = DEFAULT_CONFIG
) -> ContainmentResult:
    """Fuzzy, normalized containment of ``needle`` (a mapped-field value) in ``haystack`` (a page).

    Both sides are HTML-stripped and normalized. A short needle is matched by exact normalized
    substring; a longer one by the fraction of its word-shingles present in the haystack, against
    :attr:`ContainmentConfig.match_threshold`. The fuzziness absorbs the platform's harmless
    reformatting (re-encoded entities, re-wrapped whitespace) without letting real text loss slip
    through.
    """
    needle_norm = normalize_text(visible_text(needle), strip_punctuation=config.strip_punctuation)
    if not needle_norm:
        # Nothing to verify — an empty mapped value is vacuously contained (the caller's blank
        # guards, not containment's, own "did the merchant leave it empty?").
        return ContainmentResult(contained=True, ratio=1.0, needle_len=0)

    haystack_norm = normalize_text(
        visible_text(haystack), strip_punctuation=config.strip_punctuation
    )

    def _substring_result() -> ContainmentResult:
        present = needle_norm in haystack_norm
        return ContainmentResult(
            contained=present, ratio=1.0 if present else 0.0, needle_len=len(needle_norm)
        )

    if len(needle_norm) < config.min_shingle_chars:
        return _substring_result()

    needle_shingles = _shingles(needle_norm.split(), config.shingle_size)
    haystack_shingles = set(_shingles(haystack_norm.split(), config.shingle_size))
    if not needle_shingles:
        return _substring_result()

    matched = sum(1 for shingle in needle_shingles if shingle in haystack_shingles)
    ratio = matched / len(needle_shingles)
    return ContainmentResult(
        contained=ratio >= config.match_threshold, ratio=ratio, needle_len=len(needle_norm)
    )


def tail_containment(
    candidate: str, haystack: str, config: ContainmentConfig = DEFAULT_CONFIG
) -> ContainmentResult:
    """Containment measured over the **end** of a value — the truncated-paste check.

    A clipboard paste fails at the end: the merchant selects, copies, and drops the tail. Whole-
    value containment barely notices — a paste missing its last 15% still scores 0.85 and passes
    — yet the tail of a product description is exactly where the review widget, the size-chart
    shortcode and the structured data normally sit, i.e. precisely the entities the safety check
    promised to preserve.

    Measuring only the final :attr:`ContainmentConfig.tail_fraction` of the value turns that 15%
    whole-value loss into a ~60% miss, which the *same* threshold then catches. Measuring a
    fraction rather than the last few shingles is deliberate: it stays robust to a handful of
    trailing tokens that legitimately do not survive rendering (a shortcode the platform expands).
    """
    tokens = _normalized_tokens(candidate or "", config)
    shingles = _shingles(tokens, config.shingle_size)
    if len(shingles) < config.min_tail_shingles:
        # No meaningful tail to isolate — whole-value containment is already the whole answer.
        return text_containment(candidate, haystack, config)

    keep = max(config.min_tail_shingles, int(len(shingles) * config.tail_fraction))
    tail = shingles[-keep:]
    page_shingles = set(_shingles(_normalized_tokens(haystack or "", config), config.shingle_size))
    matched = sum(1 for shingle in tail if shingle in page_shingles)
    ratio = matched / len(tail)
    return ContainmentResult(
        contained=ratio >= config.match_threshold,
        ratio=ratio,
        needle_len=len(" ".join(tokens[-keep:])),
    )


# --- delta containment: did the *edit* land? ------------------------------------------------


@dataclass(frozen=True)
class DeltaResult:
    """Whether one *edit* — not a whole body — is visible on a page.

    :func:`text_containment` answers *"is this text on the page"*. For the free path that is the
    wrong question, and asking it there is a category error with a false-success failure mode: a
    normal edit is a small delta on a large body, so a page **nobody has touched** already
    contains ~97% of the candidate's shingles and containment passes before the merchant pastes
    anything. The right question is whether *what changed* changed on the page — so this measures
    the delta directly: the shingles the edit **added** have to be present, and the ones it
    **removed** have to be gone.

    Both halves are load-bearing. ``added_found`` alone would miss a deletion-only edit (removing
    a paragraph adds no shingles); ``removed_present`` alone would miss a pure append.
    """

    landed: bool
    #: Fraction of the shingles this edit added that are present on the page (1.0 if it added none).
    added_found: float
    #: Fraction of the shingles this edit removed that are *still* on the page (0.0 if none).
    removed_present: float
    added_total: int
    removed_total: int

    @property
    def has_delta(self) -> bool:
        """Whether the edit changed any visible text at all.

        ``False`` for an edit that only rearranges markup or whitespace — a change no page read
        can prove either way, because it does not survive into the rendered prose. Callers that
        need a positive signal treat a delta-less edit as *unverifiable*, never as verified.
        """
        return bool(self.added_total or self.removed_total)


def delta_containment(
    previous: str,
    candidate: str,
    haystack: str,
    config: ContainmentConfig = DEFAULT_CONFIG,
) -> DeltaResult:
    """Measure whether the change from ``previous`` to ``candidate`` is visible in ``haystack``.

    All three sides are HTML-stripped and normalized on the same shingles
    :func:`text_containment` uses, so the two checks share a currency and a threshold:
    ``match_threshold`` of the added shingles must be found, and no more than
    ``1 - match_threshold`` of the removed ones may remain.
    """
    prev_shingles = set(_shingles(_normalized_tokens(previous or "", config), config.shingle_size))
    cand_shingles = set(_shingles(_normalized_tokens(candidate or "", config), config.shingle_size))
    page_shingles = set(_shingles(_normalized_tokens(haystack or "", config), config.shingle_size))

    added = cand_shingles - prev_shingles
    removed = prev_shingles - cand_shingles

    added_found = len(added & page_shingles) / len(added) if added else 1.0
    removed_present = len(removed & page_shingles) / len(removed) if removed else 0.0

    landed = (
        added_found >= config.match_threshold and removed_present <= 1.0 - config.match_threshold
    )
    return DeltaResult(
        landed=landed,
        added_found=added_found,
        removed_present=removed_present,
        added_total=len(added),
        removed_total=len(removed),
    )


# --- headless detection -------------------------------------------------------------------


def is_headless(html: str, config: ContainmentConfig = DEFAULT_CONFIG) -> bool:
    """Whether a page is a client-rendered (headless) storefront — negligible server prose plus
    an SPA root mount or a JS app bundle. Such a page cannot be verified by reading its HTML."""
    soup = BeautifulSoup(html or "", "html.parser")
    prose_len = len(normalize_text(visible_text(html), strip_punctuation=config.strip_punctuation))
    if prose_len > config.headless_min_prose_chars:
        return False

    for root_id in _SPA_ROOT_IDS:
        el = soup.find(id=root_id)
        if el is not None and not el.get_text(strip=True):
            return True

    for script in soup.find_all("script"):
        if script.get("type") == "module":
            return True
        src = script.get("src")
        if isinstance(src, str) and _BUNDLE_RE.search(src):
            return True
    return False


# --- the assessment -----------------------------------------------------------------------


@dataclass(frozen=True)
class ContainmentAssessment:
    """A containment verdict plus the merchant-facing consequence.

    ``routed_to_free_path`` is set only for a builder refusal — the merchant is sent to the free
    copy-to-clipboard path. ``builder`` names the culprit when one was identified. ``message`` is
    the refusal wording, deliberately different per determination so the two refusals never read
    the same.
    """

    determination: Determination
    ratio: float
    message: str
    builder: BuilderDetection | None = None
    routed_to_free_path: bool = False

    @property
    def verified(self) -> bool:
        return self.determination is Determination.CONTAINED

    @property
    def refused(self) -> bool:
        return self.determination in (
            Determination.HEADLESS_REFUSAL,
            Determination.BUILDER_REFUSAL,
            Determination.NOT_CONTAINED,
        )


_HEADLESS_MESSAGE = (
    "We can't verify this page. Its content is rendered in the browser — a headless or "
    "JavaScript-rendered storefront — so pdpd can't confirm what your customers actually see. "
    "Publishing through pdpd is blocked for this page until it can be verified."
)


def _builder_message(builder: BuilderDetection) -> str:
    if builder.recognized:
        name = builder.builder_name
        return (
            f"This page is built with {name}. {name} renders the product body from its own "
            f"layout, so a description pdpd writes to the mapped field won't appear on the live "
            f"page. Use the free copy-to-clipboard path to paste your changes into {name}."
        )
    return (
        "This page is built by a page builder pdpd doesn't recognize. The builder renders the "
        "product body from its own layout, so a description pdpd writes to the mapped field "
        "won't appear on the live page. Use the free copy-to-clipboard path to paste your "
        "changes into the builder."
    )


_SILENT_FAILURE_MESSAGE = (
    "pdpd could not confirm the mapped text on the live page. The platform may have dropped or "
    "altered what pdpd stored (a silent publish failure) — the change has not been verified."
)


def assess_publish_containment(
    *,
    mapped_text: str,
    page_html: str,
    status_code: int = 200,
    template_signal: str | None = None,
    metafield_namespaces: tuple[str, ...] = (),
    phase: Phase = Phase.PRE_PUBLISH,
    config: ContainmentConfig = DEFAULT_CONFIG,
) -> ContainmentAssessment:
    """The containment gate over one page — the single decision points 1 and 3 both call.

    Order of resolution (each rung fails closed):

    1. **Unreadable page** (non-200) → cannot verify → not contained.
    2. **Headless** → the headless refusal (distinct wording, never a builder refusal).
    3. **Contained** → verified.
    4. **Not contained**, and a builder owns the body → the builder refusal, named, routed to the
       free path. *Pre-publish*, "owns the body" means either a builder signature **or** just
       substantial other copy with our text absent. *Read-back*, only an explicit builder
       signature counts — otherwise a not-contained page is a silent publish failure, not a
       builder.
    5. **Not contained**, nothing to explain it → silent publish failure.
    """
    if status_code != 200:
        return ContainmentAssessment(
            determination=Determination.NOT_CONTAINED,
            ratio=0.0,
            message=_SILENT_FAILURE_MESSAGE,
        )

    if is_headless(page_html, config):
        return ContainmentAssessment(
            determination=Determination.HEADLESS_REFUSAL,
            ratio=0.0,
            message=_HEADLESS_MESSAGE,
        )

    result = text_containment(mapped_text, page_html, config)
    if result.contained:
        return ContainmentAssessment(
            determination=Determination.CONTAINED,
            ratio=result.ratio,
            message="Mapped text verified on the live page.",
        )

    builder = detect_builder(
        page_html=page_html,
        template_signal=template_signal,
        metafield_namespaces=metafield_namespaces,
    )

    if builder is None and phase is Phase.PRE_PUBLISH:
        # No signature, but at mapping time a page full of copy that isn't ours still means the
        # body is owned by something we can't write through — refuse (unrecognized builder).
        other_copy = len(
            normalize_text(visible_text(page_html), strip_punctuation=config.strip_punctuation)
        )
        if other_copy >= config.other_copy_floor:
            builder = BuilderDetection(
                builder_name=UNRECOGNIZED_BUILDER,
                signals=(f"{other_copy} chars of unattributed body copy",),
                recognized=False,
            )

    if builder is not None:
        return ContainmentAssessment(
            determination=Determination.BUILDER_REFUSAL,
            ratio=result.ratio,
            message=_builder_message(builder),
            builder=builder,
            routed_to_free_path=True,
        )

    return ContainmentAssessment(
        determination=Determination.NOT_CONTAINED,
        ratio=result.ratio,
        message=_SILENT_FAILURE_MESSAGE,
    )
