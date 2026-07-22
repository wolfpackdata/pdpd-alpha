"""Store-connect wizard endpoints (spec 01 §1, spec 06 §2).

The front door: the blocking connect wizard that drives the platform's read-scope OAuth, runs
the **store-email identity check** (the plagiarism gate), and on success creates the store as a
tenant, seats the connecting user as admin, enqueues ingestion, and returns the **connection
proof**. Connect is **desktop-only** (no connect route exists on the mobile surface, spec 06
§1) and mutating routes are CSRF-protected.

The connection's platform identity is separate from app auth (spec 06 §1): the caller is an
authenticated pdpd user; the OAuth grant carries the platform identity the identity check
verifies. In this build the mock adapter *is* the platform (no real credentials until
go-live), so the grant carries the consenting email the mock verifies against the fixture
store account.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.normalized import ConnectionScope, Money, OAuthGrant
from pdpd.adapters.registry import UnsupportedPlatformError, build_adapter
from pdpd.auth.dependencies import (
    AuthContext,
    current_session,
    desktop_only,
    entitlement_error,
    get_db,
    require_csrf,
)
from pdpd.db.models.identity import Store
from pdpd.entitlements import authority as entitlement_authority
from pdpd.entitlements.authority import EntitlementDenied
from pdpd.seams import Seams
from pdpd.stores import connect as connect_service
from pdpd.stores.proof import ConnectionProof, connection_proof

router = APIRouter(prefix="/connect", tags=["connect"])


# --- seam access -----------------------------------------------------------------------------
def get_seams(request: Request) -> Seams:
    return request.app.state.seams


# --- schemas ---------------------------------------------------------------------------------
class StartRequest(BaseModel):
    platform: str
    shop_domain: str | None = None


class DeniedRequest(BaseModel):
    platform: str
    shop_domain: str | None = None
    reason: str = "The store owner did not authorize the connection."


class ReadConnectRequest(BaseModel):
    platform: str
    # The platform identity the completed OAuth authenticated as — the identity-check subject.
    # (In this build the mock verifies it against the fixture store account; a real adapter
    # derives it from the OAuth token, never from client input.)
    consenting_email: EmailStr
    granted_scopes: list[str] = []
    shop_domain: str | None = None
    store_name: str | None = None
    public_base_url: str | None = None


class WizardState(BaseModel):
    platform: str | None
    status: str
    shop_domain: str | None
    reason: str | None
    store_id: str | None


class MoneyOut(BaseModel):
    amount: str
    currency_code: str


class ProofOut(BaseModel):
    kind: str
    available: bool
    window: str | None
    sku: str | None
    product_id: str | None
    product_title: str | None
    product_url: str | None
    revenue: MoneyOut | None
    units: int | None
    catalog_count: int | None


class ConnectionOut(BaseModel):
    store_id: str
    connection_id: str
    platform_identity_email: str
    ingest_job_id: str
    proof: ProofOut
    wizard: WizardState


# --- serializers -----------------------------------------------------------------------------
def _money_out(money: Money | None) -> MoneyOut | None:
    return (
        None if money is None else MoneyOut(amount=money.amount, currency_code=money.currency_code)
    )


def _proof_out(proof: ConnectionProof) -> ProofOut:
    return ProofOut(
        kind=proof.kind.value,
        available=proof.available,
        window=proof.window.value if proof.window is not None else None,
        sku=proof.sku,
        product_id=proof.product_id,
        product_title=proof.product_title,
        product_url=proof.product_url,
        revenue=_money_out(proof.revenue),
        units=proof.units,
        catalog_count=proof.catalog_count,
    )


def _wizard_state(row) -> WizardState:
    if row is None:
        return WizardState(
            platform=None, status="none", shop_domain=None, reason=None, store_id=None
        )
    return WizardState(
        platform=row.platform,
        status=row.status,
        shop_domain=row.shop_domain,
        reason=row.reason,
        store_id=str(row.store_id) if row.store_id is not None else None,
    )


def _adapter_for(platform: str):
    try:
        return build_adapter(platform)
    except UnsupportedPlatformError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


# --- endpoints -------------------------------------------------------------------------------
@router.get("/session", response_model=WizardState)
def get_wizard(
    ctx: AuthContext = Depends(current_session),
    db: DbSession = Depends(get_db),
) -> WizardState:
    """The caller's current connect wizard — the resumable state (spec 01 §1)."""
    return _wizard_state(connect_service.get_session(db, ctx.user.id))


@router.get("/session/proof", response_model=ProofOut)
def get_wizard_proof(
    ctx: AuthContext = Depends(current_session),
    db: DbSession = Depends(get_db),
) -> ProofOut:
    """Re-fetch the connection proof for a wizard that has reached ``connected`` (spec 01 §1)."""
    row = connect_service.get_session(db, ctx.user.id)
    if row is None or row.status != "connected" or row.store_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="no connected store to prove"
        )
    store = db.get(Store, row.store_id)
    if store is None:  # pragma: no cover - defensive; a connected wizard has a store
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="store not found")
    return _proof_out(connection_proof(_adapter_for(store.platform)))


@router.post("/start", response_model=WizardState, status_code=status.HTTP_201_CREATED)
def start(
    payload: StartRequest,
    ctx: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
) -> WizardState:
    """Begin (or restart) the connect wizard — platform chosen, awaiting the OAuth return."""
    _adapter_for(payload.platform)  # reject an unsupported platform up front
    row = connect_service.start_session(db, ctx.user.id, payload.platform, payload.shop_domain)
    return _wizard_state(row)


@router.post("/denied", response_model=WizardState)
def denied(
    payload: DeniedRequest,
    ctx: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
) -> WizardState:
    """OAuth was denied → the wizard remains open with the reason shown (spec 01 §1)."""
    row = connect_service.record_oauth_denied(
        db, ctx.user.id, payload.platform, payload.shop_domain, payload.reason
    )
    return _wizard_state(row)


@router.post("/read", response_model=ConnectionOut, status_code=status.HTTP_201_CREATED)
def connect_read(
    payload: ReadConnectRequest,
    ctx: AuthContext = Depends(require_csrf),
    _desktop: None = Depends(desktop_only),
    db: DbSession = Depends(get_db),
    seams: Seams = Depends(get_seams),
) -> ConnectionOut | Response:
    """Complete the read-scope OAuth: identity check → tenant + admin seat + ingest + proof.

    A refused identity check (or a forbidden scope) returns **403** with the reason and stores
    nothing (spec 08 §1). The refusal is *returned*, not raised — the wizard's resumable
    ``identity_failed`` state must **commit** (a raised exception would roll the request back),
    while no ``store_connection`` row or token is ever written on this path.
    """
    adapter = _adapter_for(payload.platform)
    try:
        # The account's store allowance (spec 01 §19: free is 1 store). The refusal is the
        # authority's, carried as codes — the client authors what the merchant reads (D-023).
        entitlement_authority.assert_store_allowed(db, account_id=ctx.user.account_id)
    except EntitlementDenied as exc:
        raise entitlement_error(exc) from exc
    oauth = OAuthGrant(
        scope=ConnectionScope.READ,
        consenting_email=str(payload.consenting_email),
        granted_scopes=tuple(payload.granted_scopes),
    )
    try:
        result = connect_service.complete_read_connection(
            db,
            seams.secrets,
            user=ctx.user,
            adapter=adapter,
            platform=payload.platform,
            oauth=oauth,
            shop_domain=payload.shop_domain,
            store_name=payload.store_name,
            public_base_url=payload.public_base_url,
        )
    except connect_service.ConnectionRefused as exc:
        wizard = _wizard_state(connect_service.get_session(db, ctx.user.id))
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"detail": exc.reason, "wizard": wizard.model_dump()},
        )

    row = connect_service.get_session(db, ctx.user.id)
    return ConnectionOut(
        store_id=str(result.store.id),
        connection_id=str(result.connection.id),
        platform_identity_email=result.connection.platform_identity_email,
        ingest_job_id=str(result.ingest_job.id),
        proof=_proof_out(result.proof),
        wizard=_wizard_state(row),
    )
