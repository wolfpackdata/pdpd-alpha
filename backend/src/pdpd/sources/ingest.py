"""The one ingest entry point — attestation first, then route, judge, and persist (ADR 0004).

This is the seam the issue names: *three source kinds behind one ingest interface*. Everything above
(the router) calls :func:`ingest_source` and never touches a parser directly; everything below (the
spreadsheet/web/PDF parsers, the usability judge, the fetch seam) is plumbed here in a fixed order
that encodes ADR 0004's posture:

1. **Attestation gate** — :func:`~pdpd.sources.attestation.require_attestation`. No accepted Terms
   attestation → refuse, **before any fetch or parse**. This is why ingest is impossible without it.
2. **For a URL only, the pre-fetch legal checks** — the **blocklist** (social/search/marketplace)
   then the **no-crawl gate** (homepage/broad/discovery). Either refuses **with no outbound fetch**.
3. **Parse behind the one interface** — spreadsheet / one-fetch web / born-digital PDF. A URL is
   fetched **exactly once** through the fetch seam; a spreadsheet/PDF is parsed from the bytes.
4. **Usability judge** — heuristics-first, model tier (stub) only for the ambiguous middle. Usable
   → persist; uncertain → persist **flagged**; unusable → reject (nothing stored).
5. **Persist** the normalized, content-addressed record with its attestation provenance, dedup'd on
   ``(store_id, content_hash)``.

Every non-ingested outcome is a machine-readable :class:`~pdpd.sources.interface.IngestResult`
(codes + workarounds, never prose — D-023). The caller owns the transaction.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.db.models.sources import ExternalSource
from pdpd.seams.model_gateway import ModelGateway
from pdpd.sources.attestation import Attestation, require_attestation
from pdpd.sources.blocklist import blocklist_outcome
from pdpd.sources.config import DEFAULT_USABILITY_THRESHOLDS, UsabilityThresholds
from pdpd.sources.fetcher import SourceFetcher
from pdpd.sources.interface import (
    IngestError,
    IngestOutcome,
    IngestResult,
    NormalizedSource,
    ReasonCode,
    SourceKind,
)
from pdpd.sources.pdf import parse_pdf
from pdpd.sources.spreadsheet import parse_spreadsheet
from pdpd.sources.urls import classify_web_url
from pdpd.sources.usability import Verdict, judge_usability
from pdpd.sources.web import parse_web_source


@dataclass(frozen=True)
class PersistedIngest:
    """An ingest outcome plus the id of the row it wrote (``None`` unless ingested/flagged)."""

    result: IngestResult
    source_id: uuid.UUID | None = None


def normalized_to_payload(source: NormalizedSource) -> dict:
    """Serialize a :class:`NormalizedSource`'s extract to the JSONB ``payload`` shape."""
    return {
        "fields": dict(source.fields),
        "rows": [dict(r) for r in source.rows],
        "identifiers": dict(source.identifiers),
        "text": source.text,
        "warnings": list(source.warnings),
    }


def _parse(
    kind: SourceKind,
    *,
    url: str | None,
    raw: bytes | None,
    filename: str | None,
    fetcher: SourceFetcher,
) -> NormalizedSource:
    """Route to the parser behind the one interface, having passed the pre-fetch gates."""
    if kind is SourceKind.SPREADSHEET:
        if raw is None:
            raise IngestError(
                IngestOutcome.REFUSED,
                ReasonCode.EMPTY_SOURCE,
                detail="no spreadsheet bytes provided",
            )
        return parse_spreadsheet(raw, origin=filename or "upload", filename=filename)
    if kind is SourceKind.PDF:
        if raw is None:
            raise IngestError(
                IngestOutcome.REFUSED,
                ReasonCode.EMPTY_SOURCE,
                detail="no PDF bytes provided",
            )
        return parse_pdf(raw, origin=filename or "upload.pdf", filename=filename)
    if kind is SourceKind.URL:
        if not url:
            raise IngestError(
                IngestOutcome.REFUSED,
                ReasonCode.MALFORMED_URL,
                detail="no URL provided",
            )
        return parse_web_source(url, fetcher)
    raise IngestError(
        IngestOutcome.REFUSED,
        ReasonCode.UNSUPPORTED_SOURCE_KIND,
        detail=f"unsupported source kind {kind!r}",
    )


def pre_fetch_url_refusal(url: str) -> IngestResult | None:
    """The blocklist then the no-crawl gate — either refuses a URL *before* any fetch.

    Public because the **watch** path (issue #98) re-reads an already-ingested URL on a schedule and
    must clear the same gates every time: a domain added to the blocklist after the first ingest has
    to stop the next tick, and it can only do that if there is one gate, not two.
    """
    blocked = blocklist_outcome(url)
    if blocked is not None:
        outcome, reason, workarounds = blocked
        return IngestResult(outcome=outcome, reason=reason, workarounds=workarounds)
    broad = classify_web_url(url)
    if broad is not None:
        outcome, reason, workarounds = broad
        return IngestResult(outcome=outcome, reason=reason, workarounds=workarounds)
    return None


def _persist(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    user_id: uuid.UUID,
    source: NormalizedSource,
    status: IngestOutcome,
    attestation: Attestation,
) -> ExternalSource:
    """Insert or refresh the content-addressed source row (dedup on store_id + content_hash)."""
    row = db.scalar(
        select(ExternalSource).where(
            ExternalSource.store_id == store_id,
            ExternalSource.content_hash == source.content_hash,
        )
    )
    payload = normalized_to_payload(source)
    now = dt.datetime.now(dt.UTC)
    if row is None:
        row = ExternalSource(
            store_id=store_id,
            kind=source.kind.value,
            origin=source.origin,
            content_hash=source.content_hash,
            extractor=source.extractor.value,
            status=status.value,
            payload=payload,
            attestation_version=attestation.version,
            attested_by=user_id,
            attested_at=now,
        )
        db.add(row)
    else:
        # A re-ingest of identical content refreshes the extract, status, and attestation.
        row.kind = source.kind.value
        row.origin = source.origin
        row.extractor = source.extractor.value
        row.status = status.value
        row.payload = payload
        row.attestation_version = attestation.version
        row.attested_by = user_id
        row.attested_at = now
    db.flush()
    return row


def ingest_source(
    db: DbSession,
    *,
    store_id: uuid.UUID,
    user_id: uuid.UUID,
    kind: SourceKind,
    attestation: Attestation | None,
    gateway: ModelGateway,
    fetcher: SourceFetcher,
    url: str | None = None,
    raw: bytes | None = None,
    filename: str | None = None,
    thresholds: UsabilityThresholds = DEFAULT_USABILITY_THRESHOLDS,
) -> PersistedIngest:
    """Ingest one external source end to end (ADR 0004). Returns a machine-readable outcome.

    The order is load-bearing (see the module docstring): attestation → pre-fetch legal checks (URL
    only) → parse (one fetch for a URL) → usability judge → persist. A refusal or rejection stores
    nothing. The caller owns the transaction.

    ``thresholds`` is the judge's calibration seam (issue #97). The app passes the instance's own
    thresholds — read from ``<data-dir>/config/source-usability.json`` by
    :func:`~pdpd.sources.config.load_usability_thresholds` — so retuning the floors is a config
    change on that instance, not a code change.
    """
    try:
        checked = require_attestation(attestation)

        # For a URL, the blocklist and no-crawl gate run *before* any fetch. A refusal here means
        # the fetcher is never called — the acceptance's "no outbound attempt" property.
        if kind is SourceKind.URL and url is not None:
            refusal = pre_fetch_url_refusal(url)
            if refusal is not None:
                return PersistedIngest(result=refusal)

        source = _parse(kind, url=url, raw=raw, filename=filename, fetcher=fetcher)
    except IngestError as exc:
        return PersistedIngest(result=exc.as_result())

    verdict = judge_usability(source, gateway, thresholds)

    if verdict.verdict is Verdict.UNUSABLE:
        return PersistedIngest(
            result=IngestResult(
                outcome=IngestOutcome.REJECTED,
                reason=verdict.reason or ReasonCode.SOURCE_UNUSABLE,
                detail=f"usability judge ({verdict.tier.value}) ruled the source unusable",
            )
        )

    status = verdict.to_outcome()  # INGESTED or NEEDS_REVIEW
    row = _persist(
        db,
        store_id=store_id,
        user_id=user_id,
        source=source,
        status=status,
        attestation=checked,
    )
    return PersistedIngest(
        result=IngestResult(outcome=status, source=source),
        source_id=row.id,
    )


__all__ = [
    "PersistedIngest",
    "ingest_source",
    "normalized_to_payload",
    "pre_fetch_url_refusal",
]
