"""External-source ingest endpoints (spec 01 §16.1–16.2, ADR 0004, issue #96).

The store-scoped ingest surface — the one API in front of the single ingest interface
(:func:`pdpd.sources.ingest.ingest_source`). Store-scoped (``require_membership``); the ingest
route is CSRF-protected.

* ``GET  /stores/{store_id}/sources/attestation`` — the Terms attestation to present (copy, version,
  **placeholder flag**). The copy is a placeholder pending counsel (#8); the flag says so, and the
  client authors the merchant-facing wording (D-023).
* ``POST /stores/{store_id}/sources`` — ingest one source (spreadsheet bytes / attested URL / PDF
  bytes). Requires an accepted attestation; a spreadsheet/PDF arrives base64-encoded, a URL as a
  string. The response is a **machine-readable outcome** — ``ingested``/``needs_review`` (200/201
  with the stored source) or a refusal/rejection (**422** carrying ``reason`` + ``workarounds``),
  never a server-authored sentence.

No adapter is imported anywhere on this path: external-source ingest never touches the merchant's
live store. The one outbound fetch a URL source makes goes through the fetch seam on ``app.state``
(the recording mock in this build — no real network egress).
"""

from __future__ import annotations

import base64
import binascii
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    get_db,
    require_csrf,
    require_membership,
)
from pdpd.db.models.identity import StoreUser
from pdpd.seams import Seams
from pdpd.sources.attestation import Attestation, presented_attestation
from pdpd.sources.config import DEFAULT_USABILITY_THRESHOLDS, UsabilityThresholds
from pdpd.sources.fetcher import SourceFetcher
from pdpd.sources.ingest import ingest_source
from pdpd.sources.interface import IngestOutcome, IngestResult, SourceKind

router = APIRouter(prefix="/stores", tags=["external-sources"])


# --- seam / fetcher access -------------------------------------------------------------------
def get_seams(request: Request) -> Seams:
    return request.app.state.seams


def get_fetcher(request: Request) -> SourceFetcher:
    """The source-fetch seam wired for this instance (the recording mock — no egress here)."""
    return request.app.state.source_fetcher


def get_usability_thresholds(request: Request) -> UsabilityThresholds:
    """This instance's usability calibration (issue #97) — the config seam, reaching the app.

    Resolved once at startup from ``<data-dir>/config/source-usability.json``; falls back to the
    lenient defaults if the app was built without the state (a bare test app).
    """
    return getattr(request.app.state, "usability_thresholds", DEFAULT_USABILITY_THRESHOLDS)


# --- schemas ---------------------------------------------------------------------------------
class AttestationIn(BaseModel):
    accepted: bool
    version: str


class IngestIn(BaseModel):
    kind: SourceKind
    attestation: AttestationIn | None = None
    #: For ``kind == url`` — the single attested exact product URL.
    url: str | None = None
    #: For ``kind == spreadsheet`` / ``pdf`` — the file bytes, base64-encoded.
    content_base64: str | None = None
    filename: str | None = None


class AttestationOut(BaseModel):
    version: str
    is_placeholder: bool
    text: str


class SourceOut(BaseModel):
    outcome: str
    source_id: str
    kind: str
    origin: str
    extractor: str
    content_hash: str
    fields: dict[str, str]
    row_count: int
    identifiers: dict[str, str]


def _decode(content_base64: str) -> bytes:
    try:
        return base64.b64decode(content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"reason": "malformed_base64", "detail": str(exc)},
        ) from exc


def _refusal_body(result: IngestResult) -> dict:
    return {
        "outcome": result.outcome.value,
        "reason": result.reason.value if result.reason else None,
        "workarounds": [w.value for w in result.workarounds],
        "detail": result.detail,
    }


# --- attestation ------------------------------------------------------------------------------
@router.get("/{store_id}/sources/attestation", response_model=AttestationOut)
def get_attestation(
    store_id: uuid.UUID,
    _membership: StoreUser = Depends(require_membership),
) -> AttestationOut:
    """The Terms attestation to present before ingest — placeholder copy + version + flag (#8)."""
    return AttestationOut(**presented_attestation())


# --- ingest -----------------------------------------------------------------------------------
@router.post("/{store_id}/sources", response_model=SourceOut)
def create_source(
    store_id: uuid.UUID,
    payload: IngestIn,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
    fetcher: SourceFetcher = Depends(get_fetcher),
    thresholds: UsabilityThresholds = Depends(get_usability_thresholds),
) -> SourceOut:
    """Ingest one external source. Attestation-gated; refusals/rejections are 422 with codes."""
    attestation = (
        Attestation(accepted=payload.attestation.accepted, version=payload.attestation.version)
        if payload.attestation is not None
        else None
    )
    raw = _decode(payload.content_base64) if payload.content_base64 is not None else None

    persisted = ingest_source(
        db,
        store_id=store_id,
        user_id=ctx.user.id,
        kind=payload.kind,
        attestation=attestation,
        gateway=seams.model,
        fetcher=fetcher,
        url=payload.url,
        raw=raw,
        filename=payload.filename,
        thresholds=thresholds,
    )
    result = persisted.result

    if result.outcome in (IngestOutcome.REFUSED, IngestOutcome.REJECTED):
        # An expected, machine-stateable non-ingest — carry the codes, never a merchant sentence.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=_refusal_body(result),
        )

    source = result.source
    assert source is not None and persisted.source_id is not None  # ingested/needs_review invariant
    return SourceOut(
        outcome=result.outcome.value,
        source_id=str(persisted.source_id),
        kind=source.kind.value,
        origin=source.origin,
        extractor=source.extractor.value,
        content_hash=source.content_hash,
        fields=source.fields,
        row_count=len(source.rows),
        identifiers=source.identifiers,
    )


__all__ = ["router"]
