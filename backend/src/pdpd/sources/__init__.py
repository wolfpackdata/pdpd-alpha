"""External-source ingest (spec 01 §16.1–16.2, ADR 0004, issue #96).

M8 unit 1: get a manufacturer source into pdpd *legally and honestly*, or reject it up front.
Three source kinds behind **one** ingest interface (:func:`~pdpd.sources.ingest.ingest_source`):

* **spreadsheet** (CSV/XLSX — preferred): :mod:`pdpd.sources.spreadsheet`
* **one attested product URL** (JSON-LD → platform JSON → DOM, fetched once, never crawled):
  :mod:`pdpd.sources.web` over the :mod:`pdpd.sources.fetcher` seam
* **PDF** (born-digital via pdfplumber; the priced OCR escalation is a stubbed go-live seam):
  :mod:`pdpd.sources.pdf`

The legal posture is load-bearing: a Terms **attestation** (:mod:`pdpd.sources.attestation`) is
required before any ingest; a source **blocklist** (:mod:`pdpd.sources.blocklist`) and the
**no-crawl gate** (:mod:`pdpd.sources.urls`) refuse without fetching. Usable content is graded by
the heuristics-first **usability judge** (:mod:`pdpd.sources.usability`). Every outcome is a
machine-readable code (:mod:`pdpd.sources.interface`), never a merchant sentence (D-023).
"""

from __future__ import annotations

from pdpd.sources.attestation import (
    ATTESTATION_IS_PLACEHOLDER,
    ATTESTATION_VERSION,
    Attestation,
    presented_attestation,
)
from pdpd.sources.fetcher import (
    RecordingMockFetcher,
    SingleFlightRateLimiter,
    SourceFetcher,
)
from pdpd.sources.ingest import PersistedIngest, ingest_source
from pdpd.sources.interface import (
    IngestOutcome,
    IngestResult,
    NormalizedSource,
    ReasonCode,
    SourceKind,
    Workaround,
)

__all__ = [
    "ATTESTATION_VERSION",
    "ATTESTATION_IS_PLACEHOLDER",
    "Attestation",
    "presented_attestation",
    "SourceFetcher",
    "RecordingMockFetcher",
    "SingleFlightRateLimiter",
    "ingest_source",
    "PersistedIngest",
    "IngestOutcome",
    "IngestResult",
    "NormalizedSource",
    "ReasonCode",
    "SourceKind",
    "Workaround",
]
