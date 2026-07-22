"""Publish endpoints — write consent + the paid publish pipeline (spec 01 §8a, spec 04 §5).

Store-scoped (``require_membership``), CSRF-protected, desktop-only (publish is not a mobile
surface — the mobile view's only live-touching action is revert, spec 01 §18).

* ``POST /stores/{store_id}/publish/consent`` — the second, explicit write authorization
  (D-013): ``connect_write`` against the platform, same store-email identity, write surfaces
  only (never theme-write), a ``store_connection`` (``scope='write'``) row.
* ``POST /stores/{store_id}/publish/pdps/{pdp_id}`` — the paid publish sequence over the
  approved WIP PDP. Returns the outcome (``published`` / ``your_page_changed`` / ``judge_blocked``
  / ``auto_reverted`` / ``push_failed`` / builder/headless refusal); the sequence's own outcomes
  are re-presented (a 409), never a 500.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.normalized import WRITABLE_FIELDS
from pdpd.adapters.registry import UnsupportedPlatformError, build_adapter
from pdpd.app.schemas import ReportOut, report_out
from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    desktop_only,
    get_db,
    require_capability,
    require_csrf,
    require_membership,
)
from pdpd.db.models.identity import Store, StoreUser
from pdpd.entitlements import catalog as entitlements
from pdpd.seams import Seams
from pdpd.stores import mapping as mapping_service
from pdpd.stores import publish as publish_service
from pdpd.stores import publish_consent as consent_service

router = APIRouter(prefix="/stores", tags=["publish"])

# HTTP status for each re-presented publish outcome (none is a server error).
_OUTCOME_STATUS = {
    publish_service.PUBLISHED: status.HTTP_200_OK,
    publish_service.YOUR_PAGE_CHANGED: status.HTTP_409_CONFLICT,
    publish_service.JUDGE_BLOCKED: status.HTTP_409_CONFLICT,
    publish_service.REFUSED_BUILDER: status.HTTP_409_CONFLICT,
    publish_service.REFUSED_HEADLESS: status.HTTP_409_CONFLICT,
    publish_service.AUTO_REVERTED: status.HTTP_409_CONFLICT,
    publish_service.PUSH_FAILED: status.HTTP_409_CONFLICT,
}


def get_seams(request: Request) -> Seams:
    return request.app.state.seams


def _store(db: DbSession, store_id: uuid.UUID) -> Store:
    store = db.get(Store, store_id)
    if store is None:  # pragma: no cover - require_membership already proved the store exists
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="store not found")
    return store


def _adapter_for(platform: str):
    try:
        return build_adapter(platform)
    except UnsupportedPlatformError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


# --- schemas ---------------------------------------------------------------------------------
class ConsentRequest(BaseModel):
    # The platform identity the write-scope OAuth authenticated as (the identity-check subject).
    consenting_email: EmailStr
    granted_scopes: list[str] = []


class ConsentOut(BaseModel):
    connection_id: str
    scope: str
    platform_identity_email: str
    created: bool


class OverrideIn(BaseModel):
    """A "publish anyway" over a judge hard fail — defense in depth over the service's own check.

    ``min_length`` rejects the empty form at the edge; :meth:`PublishOverride.validate` in the
    service is the real gate (it also requires the exact typed phrase, and it protects callers
    that never come through HTTP).
    """

    reason: str = Field(min_length=1)
    typed_confirmation: str = Field(min_length=1)


class PublishRequest(BaseModel):
    override: OverrideIn | None = None


class PublishOut(BaseModel):
    status: str
    message: str
    snapshot_ref: str | None = None
    version_id: str | None = None
    diff_ref: str | None = None
    judge_outcome: str | None = None
    reverted: bool = False
    media_published: int = 0
    conflict_reason: str | None = None
    #: The Preservation Report — present whenever the safety check produced a verdict, so the
    #: block surface and the success surface render the same findings from the same shape.
    report: ReportOut | None = None


class PreflightOut(BaseModel):
    """What the publish button must know *before* it is safe to offer (spec 01 §8 precondition).

    The §8 precondition is explicit mapping of every write target: pdpd detects and offers the
    store's fields but never assumes a default, so an unmapped target is a **block with a route
    to the mapping screen**, not a silent skip. ``write_consent_granted`` is the D-013 gate; when
    it is false the first publish attempt opens the write-authorization prompt rather than
    failing.
    """

    can_publish: bool
    #: pdpd fields mapped to a platform address (``pdp_field -> address``).
    mapped: dict[str, str]
    #: Writable pdpd fields with no mapping — every one of these is untouchable until mapped.
    unmapped_writable: list[str]
    description_mapped: bool
    write_consent_granted: bool
    #: Where the block sends the user to fix it.
    mapping_path: str
    blocked_reason: str | None = None


# --- endpoints -------------------------------------------------------------------------------
@router.get("/{store_id}/publish/preflight", response_model=PreflightOut)
def preflight(
    store_id: uuid.UUID,
    _ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    db: DbSession = Depends(get_db),
) -> PreflightOut:
    """The mapping + write-consent precondition, surfaced before the publish button is offered."""
    mapped = mapping_service.effective_mappings(db, store_id)
    unmapped = sorted(f.value for f in WRITABLE_FIELDS if f.value not in mapped)
    description_mapped = "description" in mapped
    consent = consent_service.get_write_connection(db, store_id) is not None
    reason = None
    if not description_mapped:
        reason = (
            "Publishing needs to know which field on your store holds the product description. "
            "Choose it on the field-mapping screen — pdpd never guesses."
        )
    return PreflightOut(
        can_publish=description_mapped,
        mapped=mapped,
        unmapped_writable=unmapped,
        description_mapped=description_mapped,
        write_consent_granted=consent,
        mapping_path=f"/stores/{store_id}/field-mappings",
        blocked_reason=reason,
    )


@router.post(
    "/{store_id}/publish/consent",
    response_model=ConsentOut,
    status_code=status.HTTP_201_CREATED,
)
def grant_consent(
    store_id: uuid.UUID,
    payload: ConsentRequest,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _entitled: str = Depends(require_capability(entitlements.PLATFORM_PUBLISH)),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
) -> ConsentOut:
    """Grant the write connection (D-013). A refusal is **403** and stores nothing (spec 08 §1)."""
    store = _store(db, store_id)
    adapter = _adapter_for(store.platform)
    try:
        result = consent_service.grant_write_connection(
            db,
            seams.secrets,
            store_id=store_id,
            user=ctx.user,
            adapter=adapter,
            consenting_email=str(payload.consenting_email),
            granted_scopes=tuple(payload.granted_scopes),
        )
    except consent_service.WriteConsentRefused as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=exc.reason) from exc
    return ConsentOut(
        connection_id=str(result.connection.id),
        scope=result.connection.scope,
        platform_identity_email=result.connection.platform_identity_email,
        created=result.created,
    )


class RevokeOut(BaseModel):
    """The write-authorization state after a revoke — machine-readable, no merchant prose."""

    #: Whether an active write authorization now exists (always ``False`` after a revoke).
    write_consent_granted: bool
    #: Whether this call flipped an in-force authorization (vs a no-op on an already-withdrawn one).
    revoked: bool


@router.delete("/{store_id}/publish/consent", response_model=RevokeOut)
def revoke_consent(
    store_id: uuid.UUID,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
) -> RevokeOut:
    """Withdraw the store's write authorization (issue #88).

    Deliberately **not** gated on :data:`PLATFORM_PUBLISH`: taking back write access is a security
    action a merchant must be able to perform even after a downgrade removed the publish
    capability — you can always revoke what you granted. Idempotent: revoking a store with no
    active write connection is a no-op. After this, the next publish refuses with the honest
    *revoked* reason and the live page is untouched.
    """
    _store(db, store_id)
    before = consent_service.get_write_connection(db, store_id) is not None
    consent_service.revoke_write_connection(db, store_id=store_id, user_id=ctx.user.id)
    return RevokeOut(write_consent_granted=False, revoked=before)


@router.post("/{store_id}/publish/pdps/{pdp_id}", response_model=PublishOut)
def publish(
    store_id: uuid.UUID,
    pdp_id: uuid.UUID,
    payload: PublishRequest | None = None,
    ctx: AuthContext = Depends(current_session),
    _membership: StoreUser = Depends(require_membership),
    _entitled: str = Depends(require_capability(entitlements.PLATFORM_PUBLISH)),
    _csrf: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
) -> PublishOut | Response:
    """Run the paid publish sequence over the approved WIP PDP (spec 01 §8a).

    A ``published`` outcome is **200** with the structured body. Every other outcome
    (``your_page_changed``, ``judge_blocked``, ``auto_reverted``, ``push_failed``, a builder /
    headless refusal) is re-presented as **409** carrying the same structured body — the
    sequence's outcomes are the user's next decision, never a server error. The non-200 case is
    *returned* (not raised) so the durable record it left — the pre-read snapshot, the greyed
    media, the auto-revert audit — **commits** rather than rolling back with the request.
    """
    store = _store(db, store_id)
    adapter = _adapter_for(store.platform)
    override = None
    if payload is not None and payload.override is not None:
        override = publish_service.PublishOverride(
            reason=payload.override.reason,
            typed_confirmation=payload.override.typed_confirmation,
        )

    try:
        outcome = publish_service.publish_pdp(
            db,
            store_id=store_id,
            pdp_id=pdp_id,
            user_id=ctx.user.id,
            adapter=adapter,
            blobs=seams.blobs,
            gateway=seams.model,
            override=override,
        )
    except consent_service.WriteConnectionRequired as exc:
        # The write-authorization moment — surfaced as a distinct, actionable 402 (not an error).
        # ``reason_code`` distinguishes "never authorized" from "authorization revoked/expired"
        # (issue #88); the client authors the merchant sentence from the code (D-023).
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail={"reason": exc.reason_code, "message": str(exc)},
        ) from exc
    except publish_service.PdpNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except publish_service.InvalidOverrideError as exc:
        # A malformed "publish anyway" is refused, never silently downgraded to no override —
        # the hard fail stands and the user is told exactly what to type.
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except publish_service.NothingToPublishError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    out = PublishOut(
        status=outcome.status,
        message=outcome.message,
        snapshot_ref=outcome.snapshot_ref,
        version_id=str(outcome.version.id) if outcome.version is not None else None,
        diff_ref=outcome.diff_ref,
        judge_outcome=outcome.verdict.outcome if outcome.verdict is not None else None,
        reverted=outcome.reverted,
        media_published=outcome.media_published,
        conflict_reason=outcome.conflict_reason,
        report=report_out(outcome.report) if outcome.report is not None else None,
    )
    http_status = _OUTCOME_STATUS.get(outcome.status, status.HTTP_200_OK)
    if http_status != status.HTTP_200_OK:
        # Re-present a non-published outcome with its status while keeping the structured body,
        # and let the request commit (a raised exception would roll back the durable record).
        return JSONResponse(status_code=http_status, content=out.model_dump())
    return out
