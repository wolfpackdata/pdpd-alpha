"""The external-source ingest contract — one interface, machine-readable outcomes (ADR 0004).

M8 unit 1 (spec 01 §16.1–16.2, issue #96). Three source kinds — spreadsheet (preferred),
one attested product **URL**, and a **judged** PDF — ingest behind a *single* seam. This
module is that seam's vocabulary: the source kinds, the normalized record every parser emits,
and the **machine-readable outcome codes** the API returns.

**D-023 lives here.** Nothing in an ingest result is a server-authored sentence meant to reach a
merchant verbatim. A refusal or rejection carries a :class:`ReasonCode` and a tuple of
:class:`Workaround` codes; the *client* authors the copy those codes map to. The optional
``detail`` on an error is a developer/log string, never merchant copy — the router never promises
it to a UI. This is the same discipline the platform layer keeps: codes cross the boundary, prose
is authored at the edge.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class SourceKind(StrEnum):
    """The three source kinds pdpd ingests behind one interface (ADR 0004)."""

    SPREADSHEET = "spreadsheet"  # CSV / XLSX — preferred
    URL = "url"  # one attested exact product URL, fetched directly, once, never crawled
    PDF = "pdf"  # accepted but judged — a usability gate rejects an unparseable one up front


class IngestOutcome(StrEnum):
    """What became of an ingest attempt — the top-level result discriminator."""

    INGESTED = "ingested"  # a usable, normalized source record was written
    NEEDS_REVIEW = "needs_review"  # recorded but flagged: usability could not be established
    REJECTED = "rejected"  # the usability gate refused an unparseable source, up front
    REFUSED = "refused"  # a legal/no-crawl refusal *before* any fetch or parse


class ReasonCode(StrEnum):
    """The specific, machine-readable reason for a non-INGESTED outcome (D-023).

    The client maps each code to merchant copy; the server never spells the sentence. Grouped by
    the stage that raises it.
    """

    # --- pre-fetch legal / no-crawl refusals (no fetch, no parse happens) --------------------
    ATTESTATION_REQUIRED = "attestation_required"
    BLOCKLISTED_SOCIAL = "blocklisted_social"
    BLOCKLISTED_SEARCH = "blocklisted_search"
    BLOCKLISTED_MARKETPLACE = "blocklisted_marketplace"
    BROAD_URL_NO_CRAWL = "broad_url_no_crawl"
    MALFORMED_URL = "malformed_url"
    UNSUPPORTED_SOURCE_KIND = "unsupported_source_kind"
    EMPTY_SOURCE = "empty_source"

    # --- usability-gate rejections (the source was read but is not usable) -------------------
    PDF_NO_EXTRACTABLE_TEXT = "pdf_no_extractable_text"  # scanned/image PDF → priced OCR (go-live)
    SPREADSHEET_UNPARSEABLE = "spreadsheet_unparseable"
    SPREADSHEET_NO_ROWS = "spreadsheet_no_rows"
    WEB_NO_PRODUCT_DATA = "web_no_product_data"
    SOURCE_UNUSABLE = "source_unusable"  # the usability judge's model tier ruled it unusable

    # --- flag (recorded, but usability unestablished) ----------------------------------------
    USABILITY_UNCERTAIN = "usability_uncertain"


class Workaround(StrEnum):
    """Legal workaround codes attached to a refusal — the client renders the help-doc copy.

    ADR 0004 permits **only** these: never "try a different scraper", never "log in for me". A
    blocked or gated source is handled by becoming an authorized dealer, or by exporting/printing
    the material and uploading it; a broad URL is handled by supplying the exact product URL.
    """

    AUTHORIZED_DEALER_ACCESS = "authorized_dealer_access"
    EXPORT_OR_PRINT_AND_UPLOAD = "export_or_print_and_upload"
    PROVIDE_EXACT_PRODUCT_URL = "provide_exact_product_url"


#: The extractor path that produced a normalized source — provenance, not a merchant string.
class Extractor(StrEnum):
    CSV = "csv"
    XLSX = "xlsx"
    JSON_LD = "jsonld"  # Product JSON-LD embedded in the fetched page (preferred web path)
    PLATFORM_JSON = "platform_json"  # embedded platform product JSON (second web path)
    DOM = "dom"  # meta/heading DOM scrape (last web fallback)
    PDFPLUMBER = "pdfplumber"  # born-digital PDF text (local, license-clean)


@dataclass(frozen=True)
class NormalizedSource:
    """The one shape every parser emits — what an ingested source record stores.

    Deliberately platform- and kind-neutral: a spreadsheet, a fetched product page, and a PDF all
    reduce to *fields* (key/value manufacturer attributes), *rows* (a spreadsheet's tabular body),
    *identifiers* (normalized MPN/UPC/GTIN/SKU where detected — the seed ADR 0003's stage-0 match
    will later key on), and *text* (the raw extracted prose the model tiers read). ``content_hash``
    is content-addressed (ADR 0002 discipline) so a re-ingest of identical content dedups and,
    later, so the relevance cache can key on ``(source_hash, product_hash)``.
    """

    kind: SourceKind
    origin: str  # the filename or the exact attested URL — the human-facing provenance handle
    content_hash: str  # sha256 over the canonical raw content (content-addressed)
    extractor: Extractor
    fields: dict[str, str] = field(default_factory=dict)
    rows: tuple[dict[str, str], ...] = ()
    identifiers: dict[str, str] = field(default_factory=dict)
    text: str = ""
    #: Non-fatal notes as machine codes (never prose) — e.g. a header the parser could not name.
    warnings: tuple[str, ...] = ()

    @property
    def is_empty(self) -> bool:
        """Whether the parser extracted nothing usable at all (no fields, rows, ids, or text)."""
        return not (self.fields or self.rows or self.identifiers or self.text.strip())


@dataclass(frozen=True)
class IngestResult:
    """A machine-readable ingest outcome (D-023) — codes cross the boundary, not prose.

    ``source`` is set only on :attr:`IngestOutcome.INGESTED` / ``NEEDS_REVIEW``. ``reason`` and
    ``workarounds`` are set on every non-``INGESTED`` outcome. ``detail`` is a developer/log
    string — **never** merchant copy.
    """

    outcome: IngestOutcome
    source: NormalizedSource | None = None
    reason: ReasonCode | None = None
    workarounds: tuple[Workaround, ...] = ()
    detail: str | None = None

    @property
    def fetched(self) -> bool:
        """Whether this outcome could only have arisen *after* a network fetch.

        A pre-fetch refusal (attestation, blocklist, no-crawl, malformed) is decided with no
        outbound attempt; anything else for a URL source implies the one fetch happened. Tests use
        this together with the recording fetcher's log to assert "no fetch on a refusal".
        """
        return self.outcome is not IngestOutcome.REFUSED


class IngestError(Exception):
    """A source could not be ingested for a machine-stateable reason (carries a code)."""

    def __init__(
        self,
        outcome: IngestOutcome,
        reason: ReasonCode,
        *,
        workarounds: tuple[Workaround, ...] = (),
        detail: str | None = None,
    ) -> None:
        super().__init__(detail or reason.value)
        self.outcome = outcome
        self.reason = reason
        self.workarounds = workarounds
        self.detail = detail

    def as_result(self) -> IngestResult:
        """Render this error as the machine-readable :class:`IngestResult` the router returns."""
        return IngestResult(
            outcome=self.outcome,
            reason=self.reason,
            workarounds=self.workarounds,
            detail=self.detail,
        )


__all__ = [
    "SourceKind",
    "IngestOutcome",
    "ReasonCode",
    "Workaround",
    "Extractor",
    "NormalizedSource",
    "IngestResult",
    "IngestError",
]
